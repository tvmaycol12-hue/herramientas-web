"""Estrategia básica GENERADA por cálculo (no copiada de tablas).

Para cada carta visible del crupier y cada mano inicial de dos cartas se
calcula el EV de cada acción con ``EVCalculator`` (modo primer orden: se
eliminan las tres cartas iniciales del zapato completo). Los EV se agregan
por total (duro/blando) ponderando por la probabilidad de cada combinación;
el resultado es una tabla dependiente del total, que es la definición
estándar de estrategia básica.

Cada celda guarda un ORDEN de preferencia de acciones (por EV). La política
elige la primera acción legal, lo que resuelve automáticamente los casos
"doblar si se puede, si no pedir", "rendirse si se puede, si no ...", etc.

También calcula la ventaja de la casa analítica (CA de primer orden).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..engine.cards import card_value, full_deck_counts
from ..engine.hand import hand_total
from ..engine.rules import Rules
from .ev import EVCalculator

ACTION_CODES = {"hit": "H", "stand": "S", "double": "D", "split": "P", "surrender": "R"}
UPCARDS = list(range(2, 11)) + [1]   # orden de presentación: 2..10, A


def _combo_weight(counts: list[int], i: int, j: int) -> float:
    """Probabilidad (sin normalizar) de recibir el par de valores {i, j}."""
    if i == j:
        return counts[i - 1] * (counts[i - 1] - 1) / 2
    return counts[i - 1] * counts[j - 1]


@dataclass
class StrategyTable:
    rules: Rules
    hard: dict = field(default_factory=dict)    # (total, up) -> [acciones por EV]
    soft: dict = field(default_factory=dict)
    pairs: dict = field(default_factory=dict)   # (valor, up) -> [acciones por EV]
    evs: dict = field(default_factory=dict)     # para informes: clave str -> {acción: ev}
    house_edge: float | None = None

    # ------------------------------------------------------------------
    def ranking(self, cards: list[int], upcard: int) -> list[str]:
        up = card_value(upcard)
        vals = [card_value(c) for c in cards]
        total, soft = hand_total(cards)
        if len(vals) == 2 and vals[0] == vals[1] and (vals[0], up) in self.pairs:
            return self.pairs[(vals[0], up)]
        if total >= 21:
            return ["stand"]
        if soft:
            return self.soft.get((total, up)) or self.soft.get((max(total, 13), up), ["hit", "stand"])
        return self.hard.get((total, up)) or self.hard.get((max(total, 5), up),
                                                          ["stand"] if total >= 17 else ["hit", "stand"])

    def action(self, cards: list[int], upcard: int, legal: list[str]) -> str:
        for a in self.ranking(cards, upcard):
            if a in legal:
                return a
        # pareja que no se puede dividir: usar tabla de totales
        vals = [card_value(c) for c in cards]
        if len(vals) == 2 and vals[0] == vals[1]:
            total, soft = hand_total(cards)
            table = self.soft if soft else self.hard
            key = (total, card_value(upcard))
            for a in table.get(key, []):
                if a in legal:
                    return a
        return "stand" if "stand" in legal else legal[0]

    def code(self, ranking: list[str]) -> str:
        """Código compacto: primera acción + alternativa entre hit/stand. Ej: 'Dh', 'Rs', 'P'."""
        first = ranking[0]
        if first in ("hit", "stand"):
            return ACTION_CODES[first]
        if first == "split":
            alt = next(a for a in ranking if a != "split")
            return "P" if alt not in ("double", "surrender") else "P"
        fallback = next(a for a in ranking if a in ("hit", "stand"))
        return ACTION_CODES[first] + ACTION_CODES[fallback].lower()

    def to_grid(self) -> dict:
        ups = [("A" if u == 1 else str(u)) for u in UPCARDS]
        grid = {"upcards": ups, "hard": {}, "soft": {}, "pairs": {}}
        for t in range(5, 21):
            grid["hard"][str(t)] = [self.code(self.hard[(t, u)]) for u in UPCARDS]
        for t in range(13, 21):
            grid["soft"][f"A,{t - 11}"] = [self.code(self.soft[(t, u)]) for u in UPCARDS]
        for v in list(range(2, 11)) + [1]:
            lab = "A,A" if v == 1 else f"{v},{v}"
            grid["pairs"][lab] = [self.code(self.pairs[(v, u)]) for u in UPCARDS]
        return grid

    def to_dict(self) -> dict:
        return {"rules": self.rules.to_dict(), "grid": self.to_grid(), "house_edge": self.house_edge}


def _actions_for(rules: Rules, i: int, j: int) -> list[str]:
    total = hand_total([i, j])[0]
    acts = ["stand", "hit"]
    if rules.can_double_total(total):
        acts.append("double")
    if i == j:
        acts.append("split")
    if rules.surrender != "none":
        acts.append("surrender")
    return acts


def _combo_analysis(rules: Rules, i: int, j: int, up: int, base: list[int]) -> tuple[dict, float]:
    """EV de cada acción para la mano {i,j} vs up, condicionado a no-BJ si hay peek.
    ``base`` ya excluye la carta visible. Devuelve (evs_por_accion, prob_bj_crupier)."""
    counts = list(base)
    for v in (i, j):
        counts[v - 1] -= 1
    calc = EVCalculator(rules, counts, up, full_removal=False)
    res = calc.analyze([i, j], _actions_for(rules, i, j))
    return {a.action: a.ev for a in res}, calc.prob_dealer_blackjack()


def _hand_ev(rules: Rules, evs: dict, p_bj: float, allowed: set[str]) -> float:
    """EV completo de una mano (no natural) jugada con la mejor acción de ``allowed``,
    incluyendo el efecto del blackjack del crupier."""
    if rules.dealer_peeks:
        non_sur = max(ev for a, ev in evs.items() if a in allowed and a != "surrender")
        base = p_bj * -1 + (1 - p_bj) * non_sur
        if "surrender" in allowed:
            if rules.surrender == "early":
                return max(base, -0.5)
            return p_bj * -1 + (1 - p_bj) * max(non_sur, -0.5)
        return base
    # ENHC: los EV ya incluyen el BJ del crupier en la distribución.
    return max(ev for a, ev in evs.items() if a in allowed)


def generate(rules: Rules, composition: list[int] | None = None) -> StrategyTable:
    """Genera la tabla y el EV de la ronda para ``composition`` (por defecto, zapato completo).

    Con una composición parcial (cartas ya vistas eliminadas) el ``house_edge``
    resultante es la ventaja estimada de la PRÓXIMA ronda dada la información
    visible (análisis de primer orden)."""
    table = StrategyTable(rules=rules)
    full = list(composition) if composition is not None else full_deck_counts(rules.num_decks)
    if len(full) != 10 or sum(full) < 20:
        raise ValueError("Composición insuficiente para analizar una ronda")
    n = sum(full)
    agg_hard: dict = {}
    agg_soft: dict = {}
    house = 0.0
    for up in range(1, 11):
        if full[up - 1] <= 0:
            continue
        p_up = full[up - 1] / n
        counts = list(full)
        counts[up - 1] -= 1
        tot_w = sum(_combo_weight(counts, i, j) for i in range(1, 11) for j in range(i, 11))
        for i in range(1, 11):
            for j in range(i, 11):
                w = _combo_weight(counts, i, j)
                if w <= 0:
                    continue
                pw = w / tot_w
                total, soft = hand_total([i, j])
                if total == 21:   # blackjack natural
                    c2 = list(counts)
                    c2[i - 1] -= 1
                    c2[j - 1] -= 1
                    m = sum(c2)
                    p_bj = (c2[9] / m if up == 1 else (c2[0] / m if up == 10 else 0.0))
                    house += p_up * pw * (1 - p_bj) * rules.blackjack_payout
                    continue
                evs, p_bj = _combo_analysis(rules, i, j, up, counts)
                table.evs[f"{i},{j}|{up}"] = {a: round(e, 5) for a, e in evs.items()}
                house += p_up * pw * _hand_ev(rules, evs, p_bj, set(evs))
                ranked = sorted(evs, key=evs.get, reverse=True)
                if i == j:
                    table.pairs[(i, up)] = ranked
                    # para el total sin dividir, se excluye la división
                    evs = {a: e for a, e in evs.items() if a != "split"}
                    if i == 1:
                        table.soft[(12, up)] = sorted(evs, key=evs.get, reverse=True)
                        continue
                target = agg_soft if soft else agg_hard
                acc = target.setdefault((total, up), {})
                for a, e in evs.items():
                    s = acc.setdefault(a, [0.0, 0.0])
                    s[0] += e * w
                    s[1] += w
    for src, dst in ((agg_hard, table.hard), (agg_soft, table.soft)):
        for key, acc in src.items():
            # solo acciones disponibles en todas las combinaciones del total
            maxw = max(v[1] for v in acc.values())
            avg = {a: v[0] / v[1] for a, v in acc.items() if abs(v[1] - maxw) < 1e-9}
            dst[key] = sorted(avg, key=avg.get, reverse=True)
    # totales duros que solo aparecen con 3+ cartas no existen en 5..20; hard 4 -> como 5
    table.house_edge = -house
    return table


def round_ev(rules: Rules, composition: list[int]) -> float:
    """EV esperado (por unidad) de la próxima ronda con estrategia óptima por total
    para la composición dada. Positivo = ventaja del jugador."""
    return -generate(rules, composition).house_edge


@lru_cache(maxsize=64)
def _cached(rules_json: str) -> StrategyTable:
    return generate(Rules.from_dict(json.loads(rules_json)))


def get_strategy(rules: Rules) -> StrategyTable:
    d = rules.to_dict()
    d.pop("name", None)
    return _cached(json.dumps(d, sort_keys=True))


def save_strategy(table: StrategyTable, path: str | Path) -> None:
    Path(path).write_text(json.dumps(table.to_dict(), indent=2, ensure_ascii=False))
