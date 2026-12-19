import math

import pytest

from blackjack_ai.engine.cards import full_deck_counts
from blackjack_ai.engine.rules import Rules
from blackjack_ai.strategy.basic import generate, get_strategy
from blackjack_ai.strategy.decision import decide, legal_actions_for
from blackjack_ai.strategy.deviations import find_deviation, take_insurance
from blackjack_ai.strategy.ev import EVCalculator, make_calculator, remove_cards

S17 = Rules(num_decks=6, dealer_hits_soft_17=False, double_after_split=True, surrender="late")


def code(table, kind, key, up):
    return table.to_grid()[kind][key][table.to_grid()["upcards"].index(up)]


# Celdas de la estrategia básica publicada para 6 barajas S17 DAS LS.
PUBLISHED_6D_S17 = [
    ("hard", "16", "10", "Rh"), ("hard", "16", "9", "Rh"), ("hard", "16", "A", "Rh"),
    ("hard", "15", "10", "Rh"), ("hard", "16", "7", "H"), ("hard", "13", "2", "S"),
    ("hard", "12", "2", "H"), ("hard", "12", "3", "H"), ("hard", "12", "4", "S"),
    ("hard", "12", "6", "S"), ("hard", "12", "7", "H"), ("hard", "11", "10", "Dh"),
    ("hard", "11", "A", "H"), ("hard", "10", "9", "Dh"), ("hard", "10", "10", "H"),
    ("hard", "9", "2", "H"), ("hard", "9", "3", "Dh"), ("hard", "9", "7", "H"),
    ("hard", "17", "A", "S"), ("hard", "8", "6", "H"),
    ("soft", "A,7", "2", "S"), ("soft", "A,7", "3", "Ds"), ("soft", "A,7", "9", "H"),
    ("soft", "A,7", "7", "S"), ("soft", "A,6", "3", "Dh"), ("soft", "A,2", "4", "H"),
    ("soft", "A,2", "5", "Dh"), ("soft", "A,4", "4", "Dh"), ("soft", "A,8", "6", "S"),
    ("pairs", "8,8", "10", "P"), ("pairs", "8,8", "A", "P"), ("pairs", "A,A", "10", "P"),
    ("pairs", "9,9", "7", "S"), ("pairs", "9,9", "8", "P"), ("pairs", "9,9", "10", "S"),
    ("pairs", "10,10", "6", "S"), ("pairs", "5,5", "9", "Dh"), ("pairs", "4,4", "5", "P"),
    ("pairs", "4,4", "4", "H"), ("pairs", "2,2", "2", "P"), ("pairs", "6,6", "2", "P"),
    ("pairs", "7,7", "8", "H"),
]


@pytest.mark.parametrize("kind,key,up,expected", PUBLISHED_6D_S17)
def test_generated_basic_strategy_matches_published(kind, key, up, expected):
    assert code(get_strategy(S17), kind, key, up) == expected


def test_h17_changes():
    h17 = get_strategy(Rules(num_decks=6, dealer_hits_soft_17=True, surrender="late"))
    assert code(h17, "hard", "11", "A") == "Dh"     # con H17 se dobla 11 vs A
    assert code(h17, "soft", "A,7", "2") == "Ds"    # y A,7 vs 2
    assert code(h17, "hard", "15", "A") == "Rh"     # rendición 15 vs A en H17


def test_house_edge_values():
    he = get_strategy(S17).house_edge
    assert 0.0025 < he < 0.0040            # publicado ~0,28%–0,35% según resplit
    h17 = get_strategy(Rules(num_decks=6, dealer_hits_soft_17=True)).house_edge
    assert 0.0015 < h17 - he < 0.0030      # H17 cuesta ~0,2%
    six5 = get_strategy(Rules(num_decks=6, blackjack_payout=1.2)).house_edge
    assert 0.012 < six5 - he < 0.015       # 6:5 cuesta ~1,36%
    one = get_strategy(Rules(num_decks=1, surrender="late")).house_edge
    assert one < he                         # menos barajas -> menos ventaja de la casa


def test_ev_probabilities_consistent():
    counts = remove_cards(full_deck_counts(6), [10, 6, 10])
    for prec in ("exact", "fast", "first_order"):
        calc = make_calculator(S17, counts, 10, prec)
        for a in calc.analyze([10, 6]):
            if a.action != "surrender":
                assert a.p_win + a.p_push + a.p_loss == pytest.approx(1.0, abs=1e-9)
        d = calc.dealer_distribution()
        assert sum(d) == pytest.approx(1.0)


def test_known_ev_values():
    counts = remove_cards(full_deck_counts(6), [10, 6, 10])
    calc = EVCalculator(S17, counts, 10, full_removal=True)
    res = {a.action: a.ev for a in calc.analyze([10, 6])}
    assert res["stand"] == pytest.approx(-0.541, abs=0.003)
    assert res["hit"] == pytest.approx(-0.535, abs=0.003)
    assert res["surrender"] == -0.5


def test_precision_modes_agree():
    counts = remove_cards(full_deck_counts(6), [9, 2, 5])
    ex = {a.action: a.ev for a in make_calculator(S17, counts, 5, "exact").analyze([9, 2])}
    fa = {a.action: a.ev for a in make_calculator(S17, counts, 5, "fast").analyze([9, 2])}
    for k in ex:
        assert ex[k] == pytest.approx(fa[k], abs=0.003)


def test_insurance_ev_full_shoe_negative():
    counts = remove_cards(full_deck_counts(6), [10, 9, 1])
    calc = EVCalculator(S17, counts, 1)
    p10 = counts[9] / sum(counts)
    assert calc.insurance_ev() == pytest.approx(3 * p10 - 1)
    assert calc.insurance_ev() < 0


def test_decision_engine_picks_max_ev_among_legal():
    res = decide(S17, [10, 6], 10)
    evs = {a["action"]: a["ev"] for a in res["actions"]}
    assert res["recommended"] == max(evs, key=evs.get)
    assert res["recommended"] == "surrender"
    res2 = decide(S17, [10, 6], 10, legal=["hit", "stand"])
    assert res2["recommended"] == "hit"
    assert res["justification"] and res["confidence"] in ("alta", "media", "baja")


def test_decision_composition_dependent():
    # zapato muy rico en dieces: 12 vs 4 debe plantarse claramente; pobre en dieces: pedir
    rich = full_deck_counts(6)
    for v in range(2, 7):
        rich[v - 1] -= 12
    rich = remove_cards(rich, [10, 2, 4])
    r = decide(S17, [10, 2], 4, composition=rich)
    assert r["recommended"] == "stand"
    poor = full_deck_counts(6)
    poor[9] -= 50
    poor = remove_cards(poor, [10, 2, 4])
    r = decide(S17, [10, 2], 4, composition=poor)
    assert r["recommended"] == "hit"


def test_legal_actions_for():
    assert "split" in legal_actions_for(S17, [8, 8])
    assert "surrender" not in legal_actions_for(S17, [8, 8], hands_now=2, is_split_hand=True)
    assert legal_actions_for(S17, [1, 13]) == ["stand"]
    assert legal_actions_for(S17, [1, 5], hands_now=2, is_split_hand=True, split_from_aces=True) == ["stand"]


def test_deviations():
    assert find_deviation([10, 6], 10, 1.0, ["hit", "stand"])[0] == "stand"
    assert find_deviation([10, 6], 10, -1.0, ["hit", "stand"])[0] == "hit"
    assert find_deviation([10, 2], 2, 3.5, ["hit", "stand"])[0] == "stand"
    assert find_deviation([10, 5], 10, 0.5, ["hit", "stand", "surrender"])[0] == "surrender"
    assert take_insurance(3.0) and not take_insurance(2.9)


def test_round_ev_rises_with_count():
    from blackjack_ai.strategy.basic import round_ev
    base = round_ev(S17, full_deck_counts(6))
    rich = full_deck_counts(6)
    for v in range(2, 7):
        rich[v - 1] -= 6
    assert round_ev(S17, rich) > base + 0.01
    assert math.isclose(base, -get_strategy(S17).house_edge, rel_tol=1e-9)
