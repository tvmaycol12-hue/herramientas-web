"""Desviaciones de la estrategia básica según el True Count Hi-Lo.

Índices de la literatura ("Illustrious 18" y "Fab 4" de rendición, D.
Schlesinger, *Blackjack Attack*, 3ª ed.), válidos para zapatos de varias
barajas con S17. No son inventados ni ajustados aquí; el simulador permite
medir su efecto real con cada conjunto de reglas y el ``DecisionEngine``
puede verificarlos con EV dependiente de la composición.

Semántica: si TC >= índice se toma ``action_at_or_above``; si no,
``action_below``. Solo se aplica si la acción resultante es legal.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..engine.cards import card_value
from ..engine.hand import hand_total


@dataclass(frozen=True)
class IndexPlay:
    name: str
    kind: str            # hard | pair
    total: int           # total duro o valor de la pareja
    upcard: int          # 1 = As
    index: float
    above: str
    below: str


ILLUSTRIOUS_18 = [
    IndexPlay("16 vs 10", "hard", 16, 10, 0, "stand", "hit"),
    IndexPlay("15 vs 10", "hard", 15, 10, 4, "stand", "hit"),
    IndexPlay("10,10 vs 5", "pair", 10, 5, 5, "split", "stand"),
    IndexPlay("10,10 vs 6", "pair", 10, 6, 4, "split", "stand"),
    IndexPlay("10 vs 10", "hard", 10, 10, 4, "double", "hit"),
    IndexPlay("12 vs 3", "hard", 12, 3, 2, "stand", "hit"),
    IndexPlay("12 vs 2", "hard", 12, 2, 3, "stand", "hit"),
    IndexPlay("11 vs A", "hard", 11, 1, 1, "double", "hit"),
    IndexPlay("9 vs 2", "hard", 9, 2, 1, "double", "hit"),
    IndexPlay("10 vs A", "hard", 10, 1, 4, "double", "hit"),
    IndexPlay("9 vs 7", "hard", 9, 7, 3, "double", "hit"),
    IndexPlay("16 vs 9", "hard", 16, 9, 5, "stand", "hit"),
    IndexPlay("13 vs 2", "hard", 13, 2, -1, "stand", "hit"),
    IndexPlay("12 vs 4", "hard", 12, 4, 0, "stand", "hit"),
    IndexPlay("12 vs 5", "hard", 12, 5, -2, "stand", "hit"),
    IndexPlay("12 vs 6", "hard", 12, 6, -1, "stand", "hit"),
    IndexPlay("13 vs 3", "hard", 13, 3, -2, "stand", "hit"),
]
INSURANCE_INDEX = 3.0   # el 18º índice: asegurar con TC >= +3

FAB_4 = [
    IndexPlay("14 vs 10 (rendición)", "hard", 14, 10, 3, "surrender", ""),
    IndexPlay("15 vs 10 (rendición)", "hard", 15, 10, 0, "surrender", ""),
    IndexPlay("15 vs 9 (rendición)", "hard", 15, 9, 2, "surrender", ""),
    IndexPlay("15 vs A (rendición)", "hard", 15, 1, 1, "surrender", ""),
]


def find_deviation(cards: list[int], upcard: int, tc: float, legal: list[str]) -> tuple[str, IndexPlay] | None:
    """Devuelve (acción, índice) si una desviación aplica y es legal."""
    up = card_value(upcard)
    vals = [card_value(c) for c in cards]
    total, soft = hand_total(cards)
    is_pair = len(vals) == 2 and vals[0] == vals[1]
    # Rendición primero (Fab 4): solo si se puede rendir.
    if "surrender" in legal and not soft:
        for ip in FAB_4:
            if ip.total == total and ip.upcard == up and tc >= ip.index:
                return "surrender", ip
    for ip in ILLUSTRIOUS_18:
        if ip.upcard != up:
            continue
        if ip.kind == "pair":
            if not (is_pair and vals[0] == ip.total):
                continue
        elif soft or ip.total != total:
            continue
        act = ip.above if tc >= ip.index else ip.below
        if act in legal:
            return act, ip
        if act == "double" and "hit" in legal:
            return "hit", ip
    return None


def take_insurance(tc: float) -> bool:
    return tc >= INSURANCE_INDEX
