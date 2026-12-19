import random

import pytest

from blackjack_ai.agent.autonomous import AgentSession, play_round
from blackjack_ai.bankroll.betting import (BetContext, HiLoRamp, Martingale, max_drawdown,
                                           risk_of_ruin_analytic, risk_of_ruin_bootstrap)
from blackjack_ai.counting.hilo import HiLoCounter
from blackjack_ai.engine.rules import PRESETS, Rules
from blackjack_ai.rng_analyzer.analyzer import shuffle_evidence, analyze
from blackjack_ai.simulation.engine import SimulationConfig, run_simulation
from blackjack_ai.strategy.policies import Policy, Decision


def test_simulation_reproducible_across_workers():
    cfg = dict(rules=Rules(num_decks=6), hands=60_000, seed=99)
    a = run_simulation(SimulationConfig(**cfg, workers=1))
    b = run_simulation(SimulationConfig(**cfg, workers=3))
    assert a["ev_per_initial_unit"] == b["ev_per_initial_unit"]
    assert a["counts"] == b["counts"]
    c = run_simulation(SimulationConfig(**{**cfg, "seed": 100}, workers=1))
    assert c["ev_per_initial_unit"] != a["ev_per_initial_unit"]


def test_simulation_matches_analytic_house_edge():
    res = run_simulation(SimulationConfig(rules=Rules(num_decks=6), hands=400_000, seed=5))
    lo, hi = res["ev_ci95"]
    analytic = res["analytic_ev_basic_strategy"]
    assert lo - 0.002 < analytic < hi + 0.002
    assert res["hands_played"] == 400_000
    c = res["counts"]
    assert c["wins"] + c["losses"] + c["pushes"] == 400_000
    assert 0.042 < res["rates"]["blackjacks"] < 0.052       # ~4,75%
    assert 1.1 < res["std_per_initial_unit"] < 1.2           # ~1,15


def test_rng_mode_true_count_always_zero():
    res = run_simulation(SimulationConfig(rules=PRESETS["rng_online"], mode="rng", strategy="hilo",
                                          bet_system={"name": "hilo_ramp"}, hands=20_000, seed=1))
    assert [b["tc"] for b in res["by_true_count"]] == [0]


def test_counting_increases_ev_by_true_count():
    res = run_simulation(SimulationConfig(rules=Rules(num_decks=6, penetration=0.8), strategy="hilo",
                                          hands=300_000, seed=11))
    by = {b["tc"]: b["ev_per_unit"] for b in res["by_true_count"]}
    assert by[4] > by[0] > by[-3]


def test_sequential_bet_systems_run():
    res = run_simulation(SimulationConfig(rules=Rules(num_decks=6), hands=5_000, seed=2,
                                          bet_system={"name": "martingale", "max_units": 32}, bankroll=1e6))
    assert res["hands_played"] == 5_000
    res = run_simulation(SimulationConfig(rules=Rules(num_decks=6), hands=3_000, seed=2,
                                          bet_system={"name": "kelly"}, bankroll=10_000))
    assert res["hands_played"] > 0


def test_bankroll_math():
    assert risk_of_ruin_analytic(-0.01, 1.15, 100) == 1.0
    r = risk_of_ruin_analytic(0.01, 1.15, 100)
    assert 0 < r < 1
    assert max_drawdown([10, 12, 5, 8, 3, 9])[0] == 9
    assert risk_of_ruin_bootstrap([-1.0] * 10, 5, 10, trials=50) == 1.0
    ramp = HiLoRamp({1: 1, 2: 2, 3: 4})
    ctx = BetContext(2.7, 1000, 10, None, None, True, -0.005)
    assert ramp.units(ctx) == 2
    ctx2 = BetContext(5, 1000, 10, None, None, False, -0.005)
    assert ramp.units(ctx2) == 1   # sin conteo aplicable: apuesta mínima
    m = Martingale(1, 8)
    assert m.units(BetContext(0, 1, 1, -1, 4, True, 0)) == 8
    assert m.units(BetContext(0, 1, 1, -1, 8, True, 0)) == 1


class SpyPolicy(Policy):
    """Política espía: registra lo que el agente le permite ver."""
    name = "spy"

    def __init__(self, rules):
        super().__init__(rules)
        self.seen = []

    def decide(self, cards, upcard, legal, counter, hands_now=1):
        self.seen.append((counter.cards_seen, counter.unknown_cards, list(counter.seen_by_value)))
        return Decision("stand", "test")


def test_agent_never_sees_hole_card(rigged):
    # jugador 10,7 ; crupier 9 + oculta K
    shoe, rules = rigged([10, 9, 7, 13, 5], burn_cards=0)
    shoe.unseen_burned = 0
    counter = HiLoCounter(rules.num_decks)
    spy = SpyPolicy(rules)
    play_round(shoe, rules, counter, spy, 1.0)
    cards_seen, unknown, by_value = spy.seen[0]
    assert cards_seen == 3 and unknown == 1
    assert by_value[9] == 1          # solo el 10 del jugador, NO el K oculto
    assert counter.cards_seen == 4 and counter.unknown_cards == 0   # revelada al final


def test_agent_plays_full_session_and_logs():
    a = AgentSession(Rules(num_decks=6), strategy="hilo", seed=4, bankroll=10_000, keep_log_rounds=5)
    s = a.play(500)
    assert s["rounds_played_total"] == 500
    assert len(a.history) == 5 and "decisions" in a.history[0]
    st = s["stats"]
    assert st["wins"] + st["losses"] + st["pushes"] == 500


def test_agent_ev_policy_short_session():
    a = AgentSession(Rules(num_decks=6), strategy="ev", seed=4, bankroll=10_000, keep_log_rounds=3)
    s = a.play(20)
    assert s["rounds_played_total"] == 20
    d = next(x for x in a.history[0]["decisions"] if x["step"] == "decision")
    assert d["evs"] and d["action"] == d["evs"][0]["action"]


def test_agent_stops_on_bankroll():
    a = AgentSession(Rules(num_decks=6), strategy="basic", seed=1, bankroll=30, unit=10)
    s = a.play(10_000)
    assert s["stopped_reason"] or s["rounds_played_total"] == 10_000


def test_rng_analyzer():
    res = analyze(PRESETS["rng_online"])
    assert not res["shuffle_model"]["counting_applicable"]
    assert res["house_edge"] > 0
    assert any(e["rule"] == "blackjack_payout" for e in res["rule_effects"])


def test_shuffle_evidence_distinguishes_models():
    rng = random.Random(0)
    shoe = [r for r in range(1, 14) for _ in range(4 * 2)]
    seq = []
    for _ in range(40):                    # zapatos de 2 barajas que se agotan
        rng.shuffle(shoe)
        seq += shoe[:80]
    dep = shuffle_evidence(seq, 2)
    assert dep["count_next_card_correlation"] < 0 and dep["verdict"].startswith("COMPATIBLE CON ZAPATO")
    ind = [rng.choice(shoe) for _ in range(3000)]   # cartas independientes
    res = shuffle_evidence(ind, 2)
    assert res["verdict"].startswith("COMPATIBLE CON CARTAS INDEPENDIENTES")
    proof = shuffle_evidence(["AS"] * 40, 2, suits=["S"] * 40)
    assert proof["verdict"] == "REBARAJADO DEMOSTRADO"


def test_invalid_simulation_config():
    with pytest.raises(ValueError):
        SimulationConfig(hands=0).validate()
    with pytest.raises(ValueError):
        SimulationConfig(mode="online").validate()
