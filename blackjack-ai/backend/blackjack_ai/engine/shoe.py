"""Zapato de cartas con barajado reproducible (semilla)."""
from __future__ import annotations

import random

from .cards import CARDS_PER_DECK
from .rules import Rules


class Shoe:
    """Zapato físico/simulado de ``num_decks`` barajas francesas.

    - ``rng_per_round``: el zapato completo se rebaraja antes de cada ronda
      (equivale a un RNG con cartas independientes entre rondas).
    - ``csm``: máquina de barajado continuo; las cartas usadas vuelven al
      zapato al terminar la ronda y se rebaraja.
    - ``shoe``: se reparte hasta la penetración configurada y luego se
      rebaraja el zapato entero (nuevo ``shoe_id``).
    """

    def __init__(self, rules: Rules, seed: int | None = None, rng: random.Random | None = None):
        self.rules = rules
        self.rng = rng or random.Random(seed)
        self.total_cards = rules.num_decks * CARDS_PER_DECK
        self.shoe_id = 0
        self.cards: list[int] = []
        self.pos = 0
        self.unseen_burned = 0
        self.emergency_shuffles = 0
        self.shuffle()

    # ------------------------------------------------------------------
    def shuffle(self) -> None:
        self.cards = [r for r in range(1, 14) for _ in range(4 * self.rules.num_decks)]
        self.rng.shuffle(self.cards)
        self.pos = 0
        self.shoe_id += 1
        self.unseen_burned = 0
        for _ in range(self.rules.burn_cards if self.rules.shuffle_method == "shoe" else 0):
            self.pos += 1
            self.unseen_burned += 1

    def deal(self) -> int:
        if self.pos >= len(self.cards):
            # Emergencia: zapato agotado a mitad de ronda (muy raro gracias al
            # mínimo de 15 cartas). Se baraja un zapato nuevo.
            self.emergency_shuffles += 1
            self.shuffle()
        c = self.cards[self.pos]
        self.pos += 1
        return c

    @property
    def cards_dealt(self) -> int:
        return self.pos

    @property
    def cards_remaining(self) -> int:
        return len(self.cards) - self.pos

    @property
    def decks_remaining(self) -> float:
        return self.cards_remaining / CARDS_PER_DECK

    def needs_shuffle(self) -> bool:
        # Además de la penetración, se garantiza un mínimo de cartas para la ronda.
        return self.pos >= self.rules.penetration * self.total_cards or self.cards_remaining < 15

    def prepare_round(self) -> bool:
        """Llamar antes de cada ronda. Devuelve True si se ha barajado (zapato nuevo)."""
        m = self.rules.shuffle_method
        if m in ("rng_per_round", "csm"):
            self.shuffle()
            return True
        if self.needs_shuffle():
            self.shuffle()
            return True
        return False

    def remaining_composition(self) -> list[int]:
        """Composición REAL restante (uso interno/verificación; el jugador no la conoce)."""
        counts = [0] * 10
        for r in self.cards[self.pos:]:
            counts[min(r, 10) - 1] += 1
        return counts
