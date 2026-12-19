import pytest

from blackjack_ai.engine.rules import Rules
from blackjack_ai.engine.shoe import Shoe


class RiggedShoe(Shoe):
    """Zapato con orden de cartas fijado (para pruebas deterministas).

    Orden de reparto: jugador, crupier visible, jugador, carta oculta (si hay peek), luego robos."""

    def __init__(self, rules: Rules, order: list[int]):
        super().__init__(rules, seed=0)
        filler = [r for r in range(1, 14) for _ in range(4 * rules.num_decks)]
        self.cards = list(order) + filler
        self.pos = 0


@pytest.fixture
def rigged():
    def make(order, **rule_kw):
        rules = Rules(**rule_kw)
        return RiggedShoe(rules, order), rules
    return make
