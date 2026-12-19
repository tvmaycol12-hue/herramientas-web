"""Máquina de estados de una ronda de Blackjack (un jugador, varias manos).

Flujo:
  deal -> [seguro] -> [peek del crupier] -> turnos del jugador -> crupier -> liquidación

Rendición temprana: el peek se pospone hasta la primera acción del jugador
que no sea rendirse (el jugador puede rendirse antes de que el crupier mire).
En ENHC (sin carta oculta) el crupier recibe su segunda carta después de que
el jugador termine y un blackjack del crupier gana todas las apuestas
(incluidas dobladas y divididas), salvo blackjack del jugador (empate).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .cards import card_value
from .hand import Hand, hand_total, is_blackjack
from .rules import Rules
from .shoe import Shoe

HIT, STAND, DOUBLE, SPLIT, SURRENDER = "hit", "stand", "double", "split", "surrender"
ACTIONS = (HIT, STAND, DOUBLE, SPLIT, SURRENDER)


class IllegalAction(ValueError):
    pass


@dataclass
class RoundResult:
    net: float                      # resultado neto en unidades de apuesta
    wagered: float                  # total apostado (incl. dobles, divisiones, seguro)
    hand_results: list[float]
    player_blackjack: bool
    dealer_blackjack: bool
    insurance_net: float
    outcome: str                    # win / loss / push (según signo de net)
    hands: list[dict] = field(default_factory=list)
    dealer_cards: list[int] = field(default_factory=list)
    dealer_total: int = 0


class Round:
    def __init__(self, shoe: Shoe, rules: Rules, bet: float = 1.0):
        self.shoe = shoe
        self.rules = rules
        self.base_bet = bet
        self.hands: list[Hand] = []
        self.dealer: list[int] = []
        self.hole_revealed = False
        self.revealed: list[int] = []      # cartas visibles para el jugador, en orden
        self.active = 0
        self.phase = "new"
        self.insurance_bet = 0.0
        self.insurance_decided = False
        self.peeked = False
        self.dealer_bj = False
        self.first_action_taken = False
        self.hole_reveal_pos: int | None = None   # índice en ``revealed`` de la carta oculta
        self.result: RoundResult | None = None

    # ------------------------------------------------------------------ helpers
    def _draw_visible(self) -> int:
        c = self.shoe.deal()
        self.revealed.append(c)
        return c

    @property
    def upcard(self) -> int:
        return self.dealer[0]

    @property
    def hand(self) -> Hand:
        return self.hands[self.active]

    # ------------------------------------------------------------------ deal
    def deal(self) -> "Round":
        if self.phase != "new":
            raise IllegalAction("La ronda ya se repartió")
        h = Hand(bet=self.base_bet)
        h.cards.append(self._draw_visible())
        self.dealer.append(self._draw_visible())
        h.cards.append(self._draw_visible())
        if self.rules.dealer_peeks:
            self.dealer.append(self.shoe.deal())   # carta oculta: NO visible
        self.hands = [h]
        if self.rules.insurance_allowed and card_value(self.upcard) == 1:
            self.phase = "insurance"
        else:
            self.insurance_decided = True
            self._after_insurance()
        return self

    def take_insurance(self, take: bool) -> None:
        if self.phase != "insurance":
            raise IllegalAction("No se ofrece seguro ahora")
        self.insurance_bet = self.base_bet / 2 if take else 0.0
        self.insurance_decided = True
        self._after_insurance()

    def _after_insurance(self) -> None:
        self.phase = "player"
        if self.rules.surrender != "early":
            self._peek()
        if self.phase == "player" and self.hands[0].is_natural:
            # Con blackjack natural el jugador no actúa.
            if not self.peeked and self.rules.dealer_peeks:
                self._peek()
            if self.phase == "player":
                self.hands[0].finished = True
                self._advance()

    def _peek(self) -> None:
        if self.peeked:
            return
        self.peeked = True
        if not self.rules.dealer_peeks:
            return
        if card_value(self.upcard) in (1, 10) and is_blackjack(self.dealer):
            self.dealer_bj = True
            self._reveal_hole()
            for h in self.hands:
                h.finished = True
            self._settle()

    def _reveal_hole(self) -> None:
        if not self.hole_revealed and len(self.dealer) >= 2:
            self.hole_revealed = True
            self.hole_reveal_pos = len(self.revealed)
            self.revealed.append(self.dealer[1])

    # ------------------------------------------------------------------ acciones
    def legal_actions(self) -> list[str]:
        if self.phase == "insurance":
            return []
        if self.phase != "player":
            return []
        h = self.hand
        if h.finished:
            return []
        acts = [HIT, STAND]
        two = len(h.cards) == 2
        if h.split_from_aces and not self.rules.hit_split_aces:
            acts = [STAND]
        if two and self.rules.can_double_total(h.total):
            if not h.is_split_hand or (self.rules.double_after_split and
                                       not (h.split_from_aces and not self.rules.hit_split_aces)):
                acts.append(DOUBLE)
        if two and h.is_pair(self.rules.split_by_value) and len(self.hands) < self.rules.max_split_hands:
            if not (h.split_from_aces and not self.rules.resplit_aces):
                acts.append(SPLIT)
        if (two and len(self.hands) == 1 and not h.is_split_hand and not self.first_action_taken
                and self.rules.surrender != "none"):
            acts.append(SURRENDER)
        return acts

    def act(self, action: str) -> None:
        if action not in self.legal_actions():
            raise IllegalAction(f"Acción ilegal '{action}'. Legales: {self.legal_actions()}")
        if action != SURRENDER and not self.peeked:
            self._peek()                  # rendición temprana: peek tras decidir no rendirse
            if self.phase != "player":
                return
        self.first_action_taken = True
        h = self.hand
        if action == HIT:
            h.cards.append(self._draw_visible())
            if h.total >= 21:
                h.finished = True
        elif action == STAND:
            h.finished = True
        elif action == DOUBLE:
            h.bet *= 2
            h.doubled = True
            h.cards.append(self._draw_visible())
            h.finished = True
        elif action == SURRENDER:
            # Rendición temprana (antes del peek): se pierde la mitad aunque el
            # crupier tenga BJ. Tardía: el peek ya se hizo.
            h.surrendered = True
            h.finished = True
        elif action == SPLIT:
            self._split()
        self._advance()

    def _split(self) -> None:
        h = self.hand
        aces = card_value(h.cards[0]) == 1
        second = h.cards.pop()
        new = Hand(cards=[second], bet=h.bet, is_split_hand=True, split_from_aces=aces,
                   split_depth=h.split_depth + 1)
        h.is_split_hand = True
        h.split_from_aces = aces
        h.split_depth += 1
        self.hands.insert(self.active + 1, new)
        h.cards.append(self._draw_visible())
        self._auto_finish_split_aces(h)

    def _auto_finish_split_aces(self, h: Hand) -> None:
        if h.split_from_aces and not self.rules.hit_split_aces:
            can_resplit = (self.rules.resplit_aces and h.is_pair(self.rules.split_by_value)
                           and len(self.hands) < self.rules.max_split_hands)
            if not can_resplit:
                h.finished = True
        if h.total >= 21:
            h.finished = True

    def _advance(self) -> None:
        while self.active < len(self.hands) and self.hands[self.active].finished:
            self.active += 1
            if self.active < len(self.hands):
                nh = self.hands[self.active]
                if len(nh.cards) == 1:
                    nh.cards.append(self._draw_visible())
                    self._auto_finish_split_aces(nh)
        if self.active >= len(self.hands):
            self.active = len(self.hands) - 1
            self._dealer_play()

    # ------------------------------------------------------------------ crupier
    def _dealer_play(self) -> None:
        if self.phase == "done":
            return
        self.phase = "dealer"
        live = [h for h in self.hands if not h.busted and not h.surrendered]
        need_draw = bool(live) and not (len(self.hands) == 1 and self.hands[0].is_natural)
        if not self.rules.dealer_peeks:
            # ENHC: segunda carta del crupier tras el turno del jugador.
            if live:
                c = self._draw_visible()
                self.dealer.append(c)
                self.hole_revealed = True
                if is_blackjack(self.dealer):
                    self.dealer_bj = True
                    need_draw = False
        else:
            self._reveal_hole()
        if need_draw:
            while True:
                total, soft = hand_total(self.dealer)
                if total < 17 or (total == 17 and soft and self.rules.dealer_hits_soft_17):
                    self.dealer.append(self._draw_visible())
                else:
                    break
        self._settle()

    # ------------------------------------------------------------------ liquidación
    def _settle(self) -> None:
        self.phase = "done"
        d_total = hand_total(self.dealer)[0]
        d_bj = self.dealer_bj or (len(self.dealer) == 2 and is_blackjack(self.dealer))
        self.dealer_bj = d_bj
        results = []
        player_bj = len(self.hands) == 1 and self.hands[0].is_natural
        for h in self.hands:
            if h.surrendered:
                results.append(-h.bet / 2)
            elif h.is_natural:
                results.append(0.0 if d_bj else h.bet * self.rules.blackjack_payout)
            elif d_bj:
                # Con peek: solo se ha apostado la apuesta original (ronda terminada antes).
                results.append(-h.bet)
            elif h.busted:
                results.append(-h.bet)
            elif d_total > 21 or h.total > d_total:
                results.append(h.bet)
            elif h.total == d_total:
                results.append(0.0)
            else:
                results.append(-h.bet)
        ins = 0.0
        if self.insurance_bet:
            ins = self.insurance_bet * 2 if d_bj else -self.insurance_bet
        net = sum(results) + ins
        wagered = sum(h.bet for h in self.hands) + self.insurance_bet
        self.result = RoundResult(
            net=net, wagered=wagered, hand_results=results, player_blackjack=player_bj,
            dealer_blackjack=d_bj, insurance_net=ins,
            outcome="win" if net > 0 else ("loss" if net < 0 else "push"),
            hands=[h.to_dict() for h in self.hands], dealer_cards=list(self.dealer),
            dealer_total=d_total)

    # ------------------------------------------------------------------ vistas
    @property
    def done(self) -> bool:
        return self.phase == "done"

    def player_view(self) -> dict:
        """Estado visible para el jugador: NUNCA incluye la carta oculta sin revelar."""
        dealer_visible = [self.dealer[0]] if self.dealer else []
        if self.hole_revealed:
            dealer_visible = list(self.dealer)
        elif not self.rules.dealer_peeks and len(self.dealer) > 1:
            dealer_visible = list(self.dealer)
        return {
            "phase": self.phase,
            "hands": [h.to_dict() for h in self.hands],
            "active_hand": self.active,
            "dealer_visible": dealer_visible,
            "dealer_upcard": self.dealer[0] if self.dealer else None,
            "hole_card_hidden": self.rules.dealer_peeks and not self.hole_revealed,
            "legal_actions": self.legal_actions(),
            "insurance_offered": self.phase == "insurance",
            "revealed_cards": list(self.revealed),
            "result": self.result.__dict__ if self.result else None,
        }
