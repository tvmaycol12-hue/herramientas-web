"""Evaluación de manos: totales duros/blandos, blackjack, parejas."""
from __future__ import annotations

from dataclasses import dataclass, field

from .cards import card_value


def hand_total(ranks: list[int] | tuple[int, ...]) -> tuple[int, bool]:
    """Devuelve (mejor total, es_blanda). Un As cuenta 11 si no se pasa."""
    total = 0
    aces = 0
    for r in ranks:
        v = card_value(r)
        total += v
        if v == 1:
            aces += 1
    if aces and total + 10 <= 21:
        return total + 10, True
    return total, False


def is_blackjack(ranks: list[int] | tuple[int, ...]) -> bool:
    return len(ranks) == 2 and hand_total(ranks)[0] == 21


@dataclass
class Hand:
    cards: list[int] = field(default_factory=list)   # rangos 1..13
    bet: float = 1.0
    is_split_hand: bool = False
    split_from_aces: bool = False
    doubled: bool = False
    surrendered: bool = False
    finished: bool = False
    split_depth: int = 0

    @property
    def total(self) -> int:
        return hand_total(self.cards)[0]

    @property
    def soft(self) -> bool:
        return hand_total(self.cards)[1]

    @property
    def busted(self) -> bool:
        return self.total > 21

    @property
    def is_natural(self) -> bool:
        """Blackjack natural: 2 cartas que suman 21 y NO procede de una división."""
        return not self.is_split_hand and is_blackjack(self.cards)

    def is_pair(self, by_value: bool = True) -> bool:
        if len(self.cards) != 2:
            return False
        a, b = self.cards
        return card_value(a) == card_value(b) if by_value else a == b

    def to_dict(self) -> dict:
        return {"cards": list(self.cards), "total": self.total, "soft": self.soft,
                "bet": self.bet, "doubled": self.doubled, "surrendered": self.surrendered,
                "busted": self.busted, "finished": self.finished,
                "is_split_hand": self.is_split_hand, "blackjack": self.is_natural}
