"""Cartas, palos y valores.

Representación interna: un rango entero 1..13 (A=1, J=11, Q=12, K=13).
El valor de juego es ``min(rango, 10)``; el As vale 1 y se promociona a 11
cuando no provoca pasarse (ver ``engine.hand``).

Para los cálculos matemáticos se usan "rangos de valor" 1..10 (el 10 agrupa
10, J, Q y K), indexados 0..9 en los vectores de composición.
"""
from __future__ import annotations

from dataclasses import dataclass

RANK_LABELS = {1: "A", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8",
               9: "9", 10: "10", 11: "J", 12: "Q", 13: "K"}
LABEL_TO_RANK = {v: k for k, v in RANK_LABELS.items()}
LABEL_TO_RANK.update({"T": 10, "1": 1, "a": 1, "j": 11, "q": 12, "k": 13, "t": 10})

SUITS = ("S", "H", "D", "C")  # picas, corazones, diamantes, tréboles
SUIT_SYMBOLS = {"S": "♠", "H": "♥", "D": "♦", "C": "♣"}
SYMBOL_TO_SUIT = {v: k for k, v in SUIT_SYMBOLS.items()}

CARDS_PER_DECK = 52


def card_value(rank: int) -> int:
    """Valor de juego de un rango 1..13 (As = 1)."""
    return 10 if rank >= 10 else rank


def parse_rank(text: str | int) -> int:
    """Convierte 'A', 'K', '10', 'T', 7... en rango 1..13."""
    if isinstance(text, int):
        if 1 <= text <= 13:
            return text
        raise ValueError(f"Rango fuera de 1..13: {text}")
    t = str(text).strip().upper()
    if t in LABEL_TO_RANK:
        return LABEL_TO_RANK[t]
    raise ValueError(f"Carta no reconocida: {text!r}")


@dataclass(frozen=True, slots=True)
class Card:
    """Carta física (con palo). Usada por el analizador en vivo y la visión."""

    rank: int
    suit: str = "S"

    def __post_init__(self) -> None:
        if not 1 <= self.rank <= 13:
            raise ValueError(f"Rango inválido: {self.rank}")
        if self.suit not in SUITS:
            raise ValueError(f"Palo inválido: {self.suit}")

    @property
    def value(self) -> int:
        return card_value(self.rank)

    @property
    def label(self) -> str:
        return RANK_LABELS[self.rank]

    def __str__(self) -> str:  # pragma: no cover - cosmético
        return f"{self.label}{SUIT_SYMBOLS[self.suit]}"

    @classmethod
    def parse(cls, text: str) -> "Card":
        """'AS', '10H', 'Kd', 'Q♣', '7' (sin palo -> picas)."""
        t = text.strip()
        if not t:
            raise ValueError("Carta vacía")
        last = t[-1]
        suit = None
        if last in SYMBOL_TO_SUIT:
            suit = SYMBOL_TO_SUIT[last]
        elif last.upper() in SUITS and len(t) > 1:
            suit = last.upper()
        if suit is not None:
            return cls(parse_rank(t[:-1]), suit)
        return cls(parse_rank(t), "S")

    def to_dict(self) -> dict:
        return {"rank": self.rank, "label": self.label, "suit": self.suit, "value": self.value}


def full_deck_counts(num_decks: int) -> list[int]:
    """Composición por rango de valor (índices 0..9 = A,2..9,10) de un zapato completo."""
    return [4 * num_decks] * 9 + [16 * num_decks]
