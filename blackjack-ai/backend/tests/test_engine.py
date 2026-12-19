import pytest

from blackjack_ai.engine.cards import Card, parse_rank
from blackjack_ai.engine.game import IllegalAction, Round
from blackjack_ai.engine.hand import Hand, hand_total, is_blackjack
from blackjack_ai.engine.rules import Rules


# ------------------------------------------------------------------ manos y ases
@pytest.mark.parametrize("cards,expected", [
    ([1, 6], (17, True)),
    ([1, 6, 10], (17, False)),
    ([1, 1], (12, True)),
    ([1, 1, 9], (21, True)),
    ([10, 10, 5], (25, False)),
    ([13, 12], (20, False)),
    ([1, 1, 1, 1], (14, True)),
    ([1, 5, 5], (21, True)),
])
def test_hand_total(cards, expected):
    assert hand_total(cards) == expected


def test_blackjack_detection():
    assert is_blackjack([1, 13])
    assert is_blackjack([10, 1])
    assert not is_blackjack([1, 5, 5])
    h = Hand(cards=[1, 12], is_split_hand=True)
    assert not h.is_natural  # 21 tras dividir no es blackjack


def test_card_parsing():
    assert parse_rank("A") == 1 and parse_rank("k") == 13 and parse_rank("10") == 10 and parse_rank("T") == 10
    c = Card.parse("10H")
    assert c.rank == 10 and c.suit == "H" and c.value == 10
    assert Card.parse("Q♣").suit == "C"
    with pytest.raises(ValueError):
        parse_rank("Z")


def test_rules_validation():
    with pytest.raises(ValueError):
        Rules(num_decks=3)
    with pytest.raises(ValueError):
        Rules(surrender="sometimes")
    r = Rules(double_on="10-11")
    assert r.can_double_total(10) and not r.can_double_total(9)


# ------------------------------------------------------------------ crupier
def test_dealer_stands_soft_17(rigged):
    # jugador 10,8 ; crupier A + 6 (soft 17)
    shoe, rules = rigged([10, 1, 8, 6], dealer_hits_soft_17=False, insurance_allowed=False)
    r = Round(shoe, rules).deal()
    r.act("stand")
    assert r.done and r.result.dealer_total == 17 and len(r.dealer) == 2
    assert r.result.net == 1


def test_dealer_hits_soft_17(rigged):
    shoe, rules = rigged([10, 1, 8, 6, 3], dealer_hits_soft_17=True, insurance_allowed=False)
    r = Round(shoe, rules).deal()
    r.act("stand")
    assert len(r.dealer) == 3 and r.result.dealer_total == 20
    assert r.result.net == -1


def test_dealer_draws_to_17_and_busts(rigged):
    shoe, rules = rigged([10, 10, 8, 6, 10])
    r = Round(shoe, rules).deal()
    r.act("stand")
    assert r.result.dealer_total == 26 and r.result.net == 1


# ------------------------------------------------------------------ blackjack / empate
def test_player_blackjack_pays_3_2(rigged):
    shoe, rules = rigged([1, 9, 13, 8])
    r = Round(shoe, rules).deal()
    assert r.done and r.result.net == 1.5 and r.result.player_blackjack


def test_player_blackjack_pays_6_5(rigged):
    shoe, rules = rigged([1, 9, 13, 8], blackjack_payout=1.2)
    r = Round(shoe, rules).deal()
    assert r.result.net == pytest.approx(1.2)


def test_blackjack_vs_blackjack_push(rigged):
    shoe, rules = rigged([1, 10, 13, 1], insurance_allowed=False)
    r = Round(shoe, rules).deal()
    assert r.done and r.result.net == 0


def test_push_equal_totals(rigged):
    shoe, rules = rigged([10, 10, 8, 8])
    r = Round(shoe, rules).deal()
    r.act("stand")
    assert r.result.net == 0 and r.result.outcome == "push"


def test_dealer_peek_blackjack_loses_only_original_bet(rigged):
    shoe, rules = rigged([5, 1, 6, 10])
    r = Round(shoe, rules).deal()
    assert r.phase == "insurance"
    r.take_insurance(True)
    assert r.done and r.result.dealer_blackjack
    # pierde 1, el seguro (0.5) paga 2:1 -> +1 ; neto 0
    assert r.result.net == pytest.approx(0.0)
    assert r.result.insurance_net == pytest.approx(1.0)


def test_insurance_loses_without_dealer_bj(rigged):
    shoe, rules = rigged([10, 1, 9, 5, 3])
    r = Round(shoe, rules).deal()
    r.take_insurance(True)
    r.act("stand")
    # crupier A,5 = soft 16 -> roba 3 = soft 19 ; jugador 19 -> empate; seguro -0.5
    assert r.result.insurance_net == -0.5 and r.result.net == -0.5


def test_enhc_dealer_blackjack_takes_double(rigged):
    # ENHC: jugador 6,5 dobla y recibe 10 ; el crupier (A) recibe luego un K = BJ
    shoe, rules = rigged([6, 1, 5, 10, 13], dealer_peeks=False, insurance_allowed=False)
    r = Round(shoe, rules).deal()
    r.act("double")
    assert r.result.dealer_blackjack and r.result.net == -2


# ------------------------------------------------------------------ dobles
def test_double_one_card_double_bet(rigged):
    shoe, rules = rigged([6, 6, 5, 10, 10, 10])
    r = Round(shoe, rules).deal()
    r.act("double")
    h = r.hands[0]
    assert h.doubled and h.bet == 2 and len(h.cards) == 3
    # jugador 21, crupier 6,10 = 16 -> roba 10 -> se pasa
    assert r.result.net == 2


def test_double_restriction_10_11(rigged):
    shoe, rules = rigged([5, 6, 4, 10], double_on="10-11")
    r = Round(shoe, rules).deal()
    assert "double" not in r.legal_actions()   # total 9


def test_no_double_after_hit(rigged):
    shoe, rules = rigged([5, 6, 4, 10, 2])
    r = Round(shoe, rules).deal()
    r.act("hit")
    assert "double" not in r.legal_actions()


# ------------------------------------------------------------------ división
def test_split_creates_two_hands(rigged):
    shoe, rules = rigged([8, 6, 8, 10, 3, 10, 10])
    r = Round(shoe, rules).deal()
    assert "split" in r.legal_actions()
    r.act("split")
    assert len(r.hands) == 2 and r.hands[0].cards == [8, 3]
    r.act("stand")
    assert r.hands[1].cards == [8, 10]
    r.act("stand")
    assert r.done and len(r.result.hand_results) == 2


def test_split_aces_one_card_and_21_is_not_blackjack(rigged):
    shoe, rules = rigged([1, 9, 1, 8, 13, 12], hit_split_aces=False)
    r = Round(shoe, rules).deal()
    r.act("split")
    assert r.done
    assert all(len(h.cards) == 2 for h in r.hands)
    # dos 21 tras dividir ases pagan 1:1 (no 3:2) contra 17
    assert r.result.hand_results == [1, 1]


def test_double_after_split_rule(rigged):
    shoe, rules = rigged([8, 6, 8, 10, 3], double_after_split=False)
    r = Round(shoe, rules).deal()
    r.act("split")
    assert "double" not in r.legal_actions()
    shoe, rules = rigged([8, 6, 8, 10, 3], double_after_split=True)
    r = Round(shoe, rules).deal()
    r.act("split")
    assert "double" in r.legal_actions()


def test_max_split_hands(rigged):
    shoe, rules = rigged([8, 6, 8, 10, 8, 8, 8], max_split_hands=2)
    r = Round(shoe, rules).deal()
    r.act("split")
    assert "split" not in r.legal_actions()


def test_split_by_value_rule(rigged):
    shoe, rules = rigged([11, 6, 13, 10], split_by_value=False)
    r = Round(shoe, rules).deal()
    assert "split" not in r.legal_actions()
    shoe, rules = rigged([11, 6, 13, 10], split_by_value=True)
    r = Round(shoe, rules).deal()
    assert "split" in r.legal_actions()


# ------------------------------------------------------------------ rendición
def test_late_surrender(rigged):
    shoe, rules = rigged([10, 10, 6, 7], surrender="late")
    r = Round(shoe, rules).deal()
    r.act("surrender")
    assert r.result.net == -0.5


def test_no_surrender_after_hit(rigged):
    shoe, rules = rigged([10, 10, 2, 7, 3], surrender="late")
    r = Round(shoe, rules).deal()
    r.act("hit")
    assert "surrender" not in r.legal_actions()


def test_surrender_disabled(rigged):
    shoe, rules = rigged([10, 10, 6, 7], surrender="none")
    r = Round(shoe, rules).deal()
    assert "surrender" not in r.legal_actions()


def test_early_surrender_against_blackjack(rigged):
    # Rendición temprana: decidida antes del peek; el crupier tenía BJ y aun así se pierde solo la mitad.
    shoe, rules = rigged([10, 10, 6, 1], surrender="early")
    r = Round(shoe, rules).deal()
    assert "surrender" in r.legal_actions()
    r.act("surrender")
    assert r.result.net == -0.5


def test_late_surrender_not_possible_against_blackjack(rigged):
    shoe, rules = rigged([10, 10, 6, 1], surrender="late")
    r = Round(shoe, rules).deal()
    assert r.done and r.result.net == -1


def test_illegal_action_raises(rigged):
    shoe, rules = rigged([10, 10, 7, 7])
    r = Round(shoe, rules).deal()
    with pytest.raises(IllegalAction):
        r.act("split")


# ------------------------------------------------------------------ cartas ocultas
def test_hole_card_not_visible_to_player(rigged):
    shoe, rules = rigged([10, 9, 6, 12, 4])
    r = Round(shoe, rules).deal()
    v = r.player_view()
    assert v["dealer_visible"] == [9]
    assert v["hole_card_hidden"]
    assert 12 not in v["revealed_cards"]
    r.act("stand")
    v = r.player_view()
    assert 12 in v["dealer_visible"] and not v["hole_card_hidden"]


def test_shoe_penetration_and_reshuffle():
    from blackjack_ai.engine.shoe import Shoe
    rules = Rules(num_decks=1, penetration=0.5)
    shoe = Shoe(rules, seed=3)
    assert shoe.cards_remaining == 51  # 1 carta quemada
    first_id = shoe.shoe_id
    while not shoe.needs_shuffle():
        shoe.deal()
    assert shoe.prepare_round() and shoe.shoe_id == first_id + 1
    rng_rules = Rules(shuffle_method="rng_per_round")
    s2 = Shoe(rng_rules, seed=1)
    s2.deal()
    assert s2.prepare_round() and s2.cards_remaining == s2.total_cards
