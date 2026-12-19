import pytest

from blackjack_ai.counting.hilo import HiLoCounter, hilo_tag
from blackjack_ai.engine.rules import Rules
from blackjack_ai.live_analyzer.session import LiveSession
from blackjack_ai.opportunity_detector.detector import classify, streak_check
from blackjack_ai.engine.cards import full_deck_counts


def test_hilo_tags():
    assert [hilo_tag(r) for r in (2, 3, 4, 5, 6)] == [1] * 5
    assert [hilo_tag(r) for r in (7, 8, 9)] == [0] * 3
    assert [hilo_tag(r) for r in (10, 11, 12, 13, 1)] == [-1] * 5


def test_running_and_true_count():
    c = HiLoCounter(6)
    for r in (2, 3, 4, 5, 6, 10, 7):
        c.add_card(r)
    assert c.running_count == 4
    assert c.decks_remaining == pytest.approx((312 - 7) / 52)
    assert c.true_count == pytest.approx(4 / ((312 - 7) / 52))


def test_unknown_cards_reduce_decks_but_not_count():
    c = HiLoCounter(2)
    c.add_unknown(1)          # carta quemada boca abajo
    assert c.running_count == 0 and c.cards_remaining == 103
    c.add_unknown(1)          # carta oculta del crupier
    c.resolve_unknown(10)     # se revela
    assert c.running_count == -1 and c.unknown_cards == 1 and c.cards_seen == 1


def test_reset_new_shoe():
    c = HiLoCounter(6)
    for r in (2, 3, 4):
        c.add_card(r)
    sid = c.shoe_id
    c.reset()
    assert c.running_count == 0 and c.cards_seen == 0 and c.shoe_id == sid + 1


def test_impossible_card_rejected():
    c = HiLoCounter(1)
    for _ in range(4):
        c.add_card(1)
    with pytest.raises(ValueError):
        c.add_card(1)


def test_live_session_hidden_card_flow():
    s = LiveSession(Rules(num_decks=6))
    s.start_round()
    s.register("10H", "player")
    s.register("9S", "dealer_up")
    s.register("6D", "player")
    s.register(None, "hole_hidden")
    snap = s.counter.snapshot()
    assert snap["running_count"] == 0 and snap["unknown_cards"] == 1 and snap["cards_seen"] == 3
    rec = s.recommend()
    # la composición usada NO contiene información de la carta oculta
    assert sum(rec["composition"].values()) == 312 - 3
    s.register("KH", "hole_revealed")
    assert s.counter.running_count == -1 and s.counter.unknown_cards == 0
    s.end_round(-1)
    s.new_shoe()
    assert s.counter.running_count == 0 and s.counter.cards_seen == 0


def test_live_undo():
    s = LiveSession(Rules(num_decks=6))
    s.register("5H", "player")
    s.register("6S", "player")
    assert s.counter.running_count == 2
    s.undo_last()
    assert s.counter.running_count == 1 and len(s.current.player_hands[0]) == 1


def test_live_split_and_recommend():
    s = LiveSession(Rules(num_decks=6))
    s.register("8H", "player")
    s.register("6S", "dealer_up")
    s.register("8D", "player")
    assert s.recommend()["recommended"] == "split"
    s.split_hand(0)
    s.register("3C", "player", 0)
    rec = s.recommend(0)
    assert rec["legal_actions"] and "surrender" not in rec["legal_actions"]


def test_live_advantage_uses_visible_composition():
    s = LiveSession(Rules(num_decks=1, surrender="late"))
    for c in ["2S", "3S", "4S", "5S", "6S", "2H", "3H", "4H", "5H", "6H"]:
        s.register(c, "other")
    adv = s.advantage()
    assert adv["composition_ev"] > adv["base_ev"] + 0.01


def test_opportunity_classes():
    rules = Rules(num_decks=6)
    rng = classify(Rules(num_decks=8, shuffle_method="rng_per_round", surrender="none"), mode="rng")
    assert rng["classification"] == "DESFAVORABLE"
    assert classify(rules, tracked_from_start=False)["classification"] == "INFORMACIÓN INSUFICIENTE"
    assert classify(rules, rules_verified=False)["classification"] == "INFORMACIÓN INSUFICIENTE"
    rich = full_deck_counts(6)
    for v in range(2, 7):
        rich[v - 1] -= 10
    fav = classify(rules, composition=rich, true_count=8.0, cards_seen=50)
    assert fav["classification"] == "FAVORABLE" and fav["reasons"]
    neutral = classify(Rules(num_decks=1, surrender="late", dealer_hits_soft_17=False), margin=0.002)
    assert neutral["classification"] in ("NEUTRAL", "FAVORABLE", "DESFAVORABLE")


def test_streak_is_not_edge():
    st = streak_check(hands=30, net_units=12, expected_edge=-0.005)
    assert st["compatible_with_model"]
