"""Políticas de juego (qué acción tomar) intercambiables por el simulador y el agente.

Todas reciben únicamente información visible: cartas del jugador, carta
visible del crupier, acciones legales y el contador Hi-Lo (que solo contiene
cartas vistas). Ninguna política tiene acceso a la carta oculta ni al zapato.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..counting.hilo import HiLoCounter
from ..engine.cards import card_value
from ..engine.hand import hand_total
from ..engine.rules import Rules
from .basic import StrategyTable, get_strategy
from .deviations import FAB_4, find_deviation, take_insurance
from .ev import make_calculator


@dataclass
class Decision:
    action: str
    source: str                       # basic | deviation | ev | heuristic
    reason: str = ""
    evs: list = field(default_factory=list)


class Policy:
    name = "base"
    description = ""

    def __init__(self, rules: Rules):
        self.rules = rules

    def decide(self, cards: list[int], upcard: int, legal: list[str], counter: HiLoCounter,
               hands_now: int = 1) -> Decision:
        raise NotImplementedError

    def insurance(self, counter: HiLoCounter, cards: list[int]) -> bool:
        return False


class BasicStrategyPolicy(Policy):
    name = "basic"
    description = "Estrategia básica generada por análisis combinatorio para las reglas de la mesa."

    def __init__(self, rules: Rules, table: StrategyTable | None = None):
        super().__init__(rules)
        self.table = table or get_strategy(rules)

    def decide(self, cards, upcard, legal, counter, hands_now=1):
        a = self.table.action(cards, upcard, legal)
        return Decision(a, "basic", "Estrategia básica (tabla calculada por EV para estas reglas)")


class HiLoDeviationPolicy(BasicStrategyPolicy):
    name = "hilo"
    description = "Estrategia básica + Illustrious 18 / Fab 4 según True Count Hi-Lo."

    def decide(self, cards, upcard, legal, counter, hands_now=1):
        base = self.table.action(cards, upcard, legal)
        tc = counter.true_count if self.rules.counting_applicable else 0.0
        if not self.rules.counting_applicable:
            return Decision(base, "basic", "Conteo no aplicable (barajado continuo/RNG)")
        up = card_value(upcard)
        total, soft = hand_total(cards)
        # Fab 4: no rendirse por debajo del índice
        if base == "surrender" and not soft:
            for ip in FAB_4:
                if ip.total == total and ip.upcard == up and tc < ip.index:
                    alt = next(a for a in self.table.ranking(cards, upcard)
                               if a != "surrender" and a in legal)
                    return Decision(alt, "deviation", f"{ip.name}: TC {tc:.1f} < {ip.index}, no rendirse")
        dev = find_deviation(cards, upcard, tc, legal)
        if dev:
            act, ip = dev
            if base == "split" and ip.kind == "hard":
                return Decision(base, "basic", "Pareja: se mantiene la división")
            if act != base:
                return Decision(act, "deviation", f"Índice {ip.name}: TC {tc:.1f} vs índice {ip.index:+g}")
        return Decision(base, "basic", "Estrategia básica")

    def insurance(self, counter, cards):
        return self.rules.counting_applicable and take_insurance(counter.true_count)


class EVPolicy(Policy):
    name = "ev"
    description = ("EV dependiente de la composición conocida en cada decisión "
                   "(máximo EV entre acciones legales). Lento: para sesiones cortas.")

    def __init__(self, rules: Rules, precision: str = "auto"):
        super().__init__(rules)
        self.precision = precision

    def _prec(self) -> str:
        if self.precision != "auto":
            return self.precision
        return "exact" if self.rules.num_decks <= 2 else "fast"

    def decide(self, cards, upcard, legal, counter, hands_now=1):
        counts = counter.known_remaining_composition()
        calc = make_calculator(self.rules, counts, upcard, self._prec())
        evs = calc.analyze(cards, legal, hands_now=hands_now)
        best = evs[0]
        return Decision(best.action, "ev", f"Máximo EV {best.ev:+.4f} con la composición visible",
                        [e.to_dict() for e in evs])

    def insurance(self, counter, cards):
        counts = counter.known_remaining_composition()
        n = sum(counts)
        p10 = counts[9] / n if n else 0
        return 2 * p10 - (1 - p10) > 0


class MimicDealerPolicy(Policy):
    name = "mimic_dealer"
    description = "Heurística de referencia: imita al crupier (pide hasta 17). No óptima."

    def decide(self, cards, upcard, legal, counter, hands_now=1):
        total, soft = hand_total(cards)
        hit = total < 17 or (total == 17 and soft and self.rules.dealer_hits_soft_17)
        return Decision("hit" if hit and "hit" in legal else "stand", "heuristic", "Imitar al crupier")


class NeverBustPolicy(Policy):
    name = "never_bust"
    description = "Heurística de referencia: nunca arriesga pasarse con total duro >= 12. No óptima."

    def decide(self, cards, upcard, legal, counter, hands_now=1):
        total, soft = hand_total(cards)
        hit = total < 18 if soft else total < 12
        return Decision("hit" if hit and "hit" in legal else "stand", "heuristic", "Nunca pasarse")


POLICIES = {p.name: p for p in (BasicStrategyPolicy, HiLoDeviationPolicy, EVPolicy,
                                MimicDealerPolicy, NeverBustPolicy)}


def make_policy(name: str, rules: Rules) -> Policy:
    if name not in POLICIES:
        raise ValueError(f"Estrategia desconocida '{name}'. Opciones: {list(POLICIES)}")
    return POLICIES[name](rules)
