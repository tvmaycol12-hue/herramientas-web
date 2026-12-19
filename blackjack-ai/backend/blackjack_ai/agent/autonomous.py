"""Agente autónomo que juega rondas completas dentro del simulador propio.

Ciclo por ronda:
 1. recibe el estado (solo información visible: ``Round.player_view``),
 2. actualiza el conteo con las cartas nuevas visibles,
 3. obtiene las acciones legales,
 4. calcula alternativas con su política (estrategia básica, Hi-Lo o EV exacto),
 5. elige y ejecuta la acción,
 6. repite hasta terminar la ronda, registra el resultado y continúa.

La carta oculta del crupier se cuenta como "desconocida" hasta que se revela.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..bankroll.betting import BetContext, BetSystem, FlatBet
from ..counting.hilo import HiLoCounter
from ..engine.cards import RANK_LABELS
from ..engine.game import Round, RoundResult
from ..engine.rules import Rules
from ..engine.shoe import Shoe
from ..strategy.basic import get_strategy
from ..strategy.policies import Policy, make_policy


class _Sync:
    """Sincroniza el contador con las cartas reveladas de una ronda."""

    def __init__(self, rnd: Round, counter: HiLoCounter):
        self.rnd = rnd
        self.counter = counter
        self.idx = 0
        self.hole_pending = False
        self.shoe_id = rnd.shoe.shoe_id
        if rnd.rules.dealer_peeks:
            counter.add_unknown(1)          # la carta oculta existe, pero no se ve
            self.hole_pending = True

    def __call__(self) -> None:
        rev = self.rnd.revealed
        if self.rnd.shoe.shoe_id != self.shoe_id:
            # Zapato agotado a mitad de ronda: zapato nuevo, el conteo se reinicia
            # y las cartas de esta ronda ya no se cuentan (no mezclar zapatos).
            self.counter.reset()
            self.shoe_id = self.rnd.shoe.shoe_id
            self.idx = len(rev)
            self.hole_pending = False
            return
        while self.idx < len(rev):
            if self.hole_pending and self.rnd.hole_reveal_pos == self.idx:
                self.counter.resolve_unknown(rev[self.idx])
                self.hole_pending = False
            else:
                self.counter.add_card(rev[self.idx])
            self.idx += 1


def play_round(shoe: Shoe, rules: Rules, counter: HiLoCounter, policy: Policy, bet: float,
               log: list | None = None) -> RoundResult:
    rnd = Round(shoe, rules, bet)
    # Al repartir, la carta oculta se reparte después de la 2ª del jugador; el
    # contador la registra como desconocida.
    rnd.deal()
    sync = _Sync(rnd, counter)
    sync()
    if rnd.phase == "insurance":
        take = policy.insurance(counter, rnd.hands[0].cards)
        if log is not None:
            log.append({"step": "insurance", "take": take, "true_count": round(counter.true_count, 2)})
        rnd.take_insurance(take)
        sync()
    while rnd.phase == "player":
        h = rnd.hand
        legal = rnd.legal_actions()
        d = policy.decide(h.cards, rnd.upcard, legal, counter, hands_now=len(rnd.hands))
        if log is not None:
            log.append({"step": "decision", "hand_index": rnd.active,
                        "cards": [RANK_LABELS[c] for c in h.cards], "total": h.total, "soft": h.soft,
                        "upcard": RANK_LABELS[rnd.upcard], "legal": legal, "action": d.action,
                        "source": d.source, "reason": d.reason, "evs": d.evs,
                        "running_count": counter.running_count,
                        "true_count": round(counter.true_count, 2)})
        rnd.act(d.action)
        sync()
    sync()
    assert rnd.result is not None
    return rnd.result


@dataclass
class AgentSession:
    rules: Rules
    strategy: str = "basic"
    bet_system: BetSystem = field(default_factory=FlatBet)
    seed: int | None = None
    bankroll: float = 1000.0
    unit: float = 10.0
    stop_loss: float | None = None
    keep_log_rounds: int = 200

    def __post_init__(self) -> None:
        self.shoe = Shoe(self.rules, seed=self.seed)
        self.counter = HiLoCounter(self.rules.num_decks)
        self.counter.add_unknown(self.shoe.unseen_burned)
        self.policy = make_policy(self.strategy, self.rules)
        self.base_edge = -get_strategy(self.rules).house_edge
        self.rounds_played = 0
        self.history: list[dict] = []
        self.net_units = 0.0
        self.last_net: float | None = None
        self.last_bet: float | None = None
        self.stats = {"wins": 0, "losses": 0, "pushes": 0, "blackjacks": 0, "shuffles": 0}
        self.start_bankroll = self.bankroll

    def play(self, rounds: int, time_budget_s: float = 60.0) -> dict:
        t0 = time.time()
        played = 0
        stopped = ""
        for _ in range(rounds):
            if self.shoe.prepare_round():
                self.counter.reset()
                self.counter.add_unknown(self.shoe.unseen_burned)
                self.stats["shuffles"] += 1
            ctx = BetContext(self.counter.true_count, self.bankroll, self.unit, self.last_net,
                             self.last_bet, self.rules.counting_applicable, self.base_edge)
            units = self.bet_system.units(ctx)
            if units * self.unit > self.bankroll:
                stopped = "bankroll insuficiente para la siguiente apuesta"
                break
            if self.stop_loss is not None and self.start_bankroll - self.bankroll >= self.stop_loss:
                stopped = "límite de pérdida alcanzado"
                break
            tc_before = self.counter.true_count
            rc_before = self.counter.running_count
            log: list | None = [] if len(self.history) < self.keep_log_rounds else None
            res = play_round(self.shoe, self.rules, self.counter, self.policy, units, log)
            self.rounds_played += 1
            played += 1
            self.bankroll += res.net * self.unit
            self.net_units += res.net
            self.last_net, self.last_bet = res.net, units
            self.stats["wins" if res.net > 0 else ("losses" if res.net < 0 else "pushes")] += 1
            self.stats["blackjacks"] += int(res.player_blackjack)
            entry = {"round": self.rounds_played, "bet_units": units, "net_units": res.net,
                     "bankroll": round(self.bankroll, 2), "true_count_before": round(tc_before, 2),
                     "running_count_before": rc_before, "dealer": [RANK_LABELS[c] for c in res.dealer_cards],
                     "dealer_total": res.dealer_total,
                     "hands": [{"cards": [RANK_LABELS[c] for c in h["cards"]], "total": h["total"],
                                "result": r} for h, r in zip(res.hands, res.hand_results)],
                     "insurance_net": res.insurance_net}
            if log is not None:
                entry["decisions"] = log
                self.history.append(entry)
            if time.time() - t0 > time_budget_s:
                stopped = "presupuesto de tiempo agotado"
                break
        return self.summary(played, stopped)

    def summary(self, played: int = 0, stopped: str = "") -> dict:
        n = max(self.rounds_played, 1)
        return {
            "strategy": self.strategy, "policy_description": self.policy.description,
            "bet_system": self.bet_system.to_dict(),
            "rounds_played_total": self.rounds_played, "rounds_played_now": played,
            "stopped_reason": stopped, "bankroll": round(self.bankroll, 2),
            "net_units": round(self.net_units, 3), "ev_per_round_observed": self.net_units / n,
            "stats": self.stats, "counter": self.counter.snapshot(),
            "note": "Resultado observado de una muestra finita: no equivale a ventaja matemática.",
        }
