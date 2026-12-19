"""Live Dealer Analyzer: registro de una mesa real con zapato físico.

Registra las cartas que el JUGADOR puede ver (manuales o desde visión):
  player       carta de una mano del jugador
  dealer_up    carta visible del crupier
  dealer       otras cartas del crupier (robadas boca arriba)
  hole_hidden  el crupier recibe su carta oculta (se cuenta como DESCONOCIDA)
  hole_revealed  se revela la carta oculta (resuelve la desconocida)
  other        cartas de otros jugadores en la mesa
  burn_unknown carta quemada boca abajo (desconocida)
  burn_visible carta quemada mostrada

Reglas de integridad:
* La carta oculta nunca entra en el conteo hasta que se revela.
* Un zapato nuevo reinicia TODO el conteo (``new_shoe``). Nunca se mezclan zapatos.
* Si se registran más cartas de un valor de las que existen, se rechaza.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..counting.hilo import HiLoCounter
from ..engine.cards import RANK_LABELS, Card, card_value
from ..engine.hand import hand_total
from ..engine.rules import Rules
from ..strategy.basic import generate, get_strategy
from ..strategy.decision import decide

ROLES = ("player", "dealer_up", "dealer", "hole_hidden", "hole_revealed", "other",
         "burn_unknown", "burn_visible")


@dataclass
class LiveRound:
    number: int
    player_hands: list[list[Card]] = field(default_factory=lambda: [[]])
    dealer_up: Card | None = None
    dealer_cards: list[Card] = field(default_factory=list)
    hole_pending: bool = False
    other_cards: list[Card] = field(default_factory=list)
    result_units: float | None = None
    closed: bool = False

    def to_dict(self) -> dict:
        def lab(cs):
            return [str(c.label) + c.suit for c in cs]
        return {"number": self.number,
                "player_hands": [{"cards": lab(h), "total": hand_total([c.rank for c in h])[0] if h else 0,
                                  "soft": hand_total([c.rank for c in h])[1] if h else False}
                                 for h in self.player_hands],
                "dealer_up": (self.dealer_up.label + self.dealer_up.suit) if self.dealer_up else None,
                "dealer_cards": lab(self.dealer_cards), "hole_pending": self.hole_pending,
                "other_cards": lab(self.other_cards), "result_units": self.result_units,
                "closed": self.closed}


class LiveSession:
    def __init__(self, rules: Rules, name: str = "Mesa en vivo", tracked_from_start: bool = True):
        self.rules = rules
        self.name = name
        self.counter = HiLoCounter(rules.num_decks)
        self.counter.shoe_id = 1
        self.tracked_from_start = tracked_from_start
        self.rounds: list[LiveRound] = []
        self.events: list[dict] = []
        self.created = time.time()
        self.shoes_completed = 0

    # ------------------------------------------------------------ zapato
    def new_shoe(self, tracked_from_start: bool = True) -> None:
        if self.current and not self.current.closed:
            self.end_round()
        self.counter.reset(new_shoe=True)
        self.tracked_from_start = tracked_from_start
        self.shoes_completed += 1
        self._event("new_shoe", {"shoe_id": self.counter.shoe_id})

    # ------------------------------------------------------------ rondas
    @property
    def current(self) -> LiveRound | None:
        return self.rounds[-1] if self.rounds else None

    def start_round(self) -> LiveRound:
        if self.current and not self.current.closed:
            self.end_round()
        r = LiveRound(number=len(self.rounds) + 1)
        self.rounds.append(r)
        self._event("start_round", {"round": r.number})
        return r

    def end_round(self, result_units: float | None = None) -> None:
        r = self.current
        if r is None:
            return
        if r.hole_pending:
            # La carta oculta nunca se mostró: queda como desconocida en el descarte.
            r.hole_pending = False
        r.result_units = result_units
        r.closed = True
        self._event("end_round", {"round": r.number, "result_units": result_units})

    def register(self, card: str | Card | None, role: str, hand_index: int = 0) -> dict:
        if role not in ROLES:
            raise ValueError(f"Rol desconocido '{role}'. Opciones: {ROLES}")
        if role in ("player", "dealer_up", "dealer", "hole_hidden", "hole_revealed") and (
                self.current is None or self.current.closed):
            self.start_round()
        r = self.current
        c = None
        if role in ("hole_hidden", "burn_unknown"):
            self.counter.add_unknown(1)
            if role == "hole_hidden":
                if r.hole_pending:
                    raise ValueError("Ya hay una carta oculta pendiente en esta ronda")
                r.hole_pending = True
        else:
            if card is None:
                raise ValueError("Falta la carta")
            c = card if isinstance(card, Card) else Card.parse(card)
            if role == "hole_revealed":
                if not r or not r.hole_pending:
                    raise ValueError("No hay carta oculta pendiente de revelar")
                self.counter.resolve_unknown(c.rank)
                r.hole_pending = False
                r.dealer_cards.append(c)
            else:
                self.counter.add_card(c.rank)
                if role == "player":
                    while len(r.player_hands) <= hand_index:
                        r.player_hands.append([])
                    r.player_hands[hand_index].append(c)
                elif role == "dealer_up":
                    if r.dealer_up is not None:
                        self.counter.remove_card(c.rank)
                        raise ValueError("La carta visible del crupier ya está registrada")
                    r.dealer_up = c
                    r.dealer_cards.insert(0, c)
                elif role == "dealer":
                    r.dealer_cards.append(c)
                elif role == "other":
                    if r is None:
                        r = self.start_round()
                    r.other_cards.append(c)
        ev = self._event("card", {"role": role, "card": (c.label + c.suit) if c else None,
                                  "hand_index": hand_index})
        return ev

    def split_hand(self, hand_index: int = 0) -> None:
        r = self.current
        if r is None or hand_index >= len(r.player_hands) or len(r.player_hands[hand_index]) != 2:
            raise ValueError("Solo se puede dividir una mano de 2 cartas")
        h = r.player_hands[hand_index]
        if card_value(h[0].rank) != card_value(h[1].rank):
            raise ValueError("Las cartas no forman pareja")
        second = h.pop()
        r.player_hands.insert(hand_index + 1, [second])
        self._event("split", {"hand_index": hand_index})

    def undo_last(self) -> dict:
        """Deshace el último registro de carta (corrección manual)."""
        for i in range(len(self.events) - 1, -1, -1):
            e = self.events[i]
            if e["type"] == "new_shoe":
                raise ValueError("No se puede deshacer más allá del inicio del zapato")
            if e["type"] != "card":
                continue
            role, lab, hi = e["data"]["role"], e["data"]["card"], e["data"]["hand_index"]
            r = self.current
            if role in ("hole_hidden", "burn_unknown"):
                self.counter.unknown_cards -= 1
                if role == "hole_hidden" and r:
                    r.hole_pending = False
            else:
                c = Card.parse(lab)
                self.counter.remove_card(c.rank)
                if role == "hole_revealed":
                    self.counter.unknown_cards += 1
                    r.hole_pending = True
                    r.dealer_cards.remove(c)
                elif role == "player":
                    r.player_hands[hi].remove(c)
                elif role == "dealer_up":
                    r.dealer_up = None
                    r.dealer_cards.remove(c)
                elif role == "dealer":
                    r.dealer_cards.remove(c)
                elif role == "other":
                    r.other_cards.remove(c)
            self.events.pop(i)
            return {"undone": e}
        raise ValueError("No hay cartas que deshacer")

    # ------------------------------------------------------------ análisis
    def recommend(self, hand_index: int = 0, precision: str = "auto") -> dict:
        r = self.current
        if r is None or r.dealer_up is None:
            raise ValueError("Registra la carta visible del crupier primero")
        hand = r.player_hands[hand_index] if hand_index < len(r.player_hands) else []
        if len(hand) < 2:
            raise ValueError("La mano necesita al menos 2 cartas")
        hands_now = len([h for h in r.player_hands if h])
        is_split = len(r.player_hands) > 1
        split_aces = is_split and card_value(hand[0].rank) == 1
        return decide(self.rules, [c.rank for c in hand], r.dealer_up.rank,
                      composition=self.counter.known_remaining_composition(),
                      true_count=self.counter.true_count, hands_now=hands_now,
                      is_split_hand=is_split, split_from_aces=split_aces,
                      precision=precision, mode="live")

    def advantage(self) -> dict:
        """Ventaja estimada de la PRÓXIMA ronda con la información visible."""
        comp = self.counter.known_remaining_composition()
        base = -get_strategy(self.rules).house_edge
        tc = self.counter.true_count
        out = {"true_count": tc, "base_ev": base,
               "hilo_approx_ev": base + 0.005 * tc,
               "hilo_approx_note": "Aproximación de literatura: ~0,5% de ventaja por punto de TC Hi-Lo.",
               "composition_ev": None, "composition_note": ""}
        if sum(comp) >= 20:
            out["composition_ev"] = -generate(self.rules, comp).house_edge
            out["composition_note"] = ("EV de primer orden de la próxima ronda con la composición de cartas "
                                       "no vistas (incluye la incertidumbre de las cartas desconocidas).")
        return out

    def state(self) -> dict:
        return {"name": self.name, "rules": self.rules.to_dict(), "rules_text": self.rules.describe(),
                "counter": self.counter.snapshot(), "tracked_from_start": self.tracked_from_start,
                "rounds": len(self.rounds), "current_round": self.current.to_dict() if self.current else None,
                "shoes_completed": self.shoes_completed,
                "counting_applicable": self.rules.counting_applicable}

    def _event(self, type_: str, data: dict) -> dict:
        e = {"t": time.time(), "type": type_, "shoe_id": self.counter.shoe_id, "data": data,
             "running_count": self.counter.running_count, "true_count": round(self.counter.true_count, 3)}
        self.events.append(e)
        return e


def labels(ranks: list[int]) -> list[str]:
    return [RANK_LABELS[r] for r in ranks]
