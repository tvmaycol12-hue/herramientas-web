"""Sistema de conteo Hi-Lo.

Etiquetas: 2-6 = +1 ; 7-9 = 0 ; 10, J, Q, K, A = -1.

Solo se cuentan cartas VISIBLES para el jugador. Las cartas repartidas pero
no vistas (carta quemada boca abajo, carta oculta del crupier antes de
revelarse) se registran como "desconocidas": no cambian el Running Count pero
sí reducen las barajas restantes estimadas (el jugador ve la bandeja de
descartes, no su contenido).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..engine.cards import CARDS_PER_DECK, card_value, full_deck_counts


def hilo_tag(rank: int) -> int:
    v = card_value(rank)
    if 2 <= v <= 6:
        return 1
    if 7 <= v <= 9:
        return 0
    return -1


@dataclass
class HiLoCounter:
    num_decks: int
    running_count: int = 0
    cards_seen: int = 0
    unknown_cards: int = 0
    seen_by_value: list[int] = field(default_factory=lambda: [0] * 10)
    shoe_id: int = 1
    min_decks_divisor: float = 0.25   # evita divisiones absurdas al final del zapato

    @property
    def total_cards(self) -> int:
        return self.num_decks * CARDS_PER_DECK

    def reset(self, new_shoe: bool = True) -> None:
        """Nuevo zapato: el conteo vuelve a cero. NUNCA se mezclan zapatos."""
        self.running_count = 0
        self.cards_seen = 0
        self.unknown_cards = 0
        self.seen_by_value = [0] * 10
        if new_shoe:
            self.shoe_id += 1

    def add_card(self, rank: int) -> None:
        v = card_value(rank)
        if self.seen_by_value[v - 1] >= full_deck_counts(self.num_decks)[v - 1]:
            raise ValueError(
                f"Imposible: ya se han visto todas las cartas de valor {v} de {self.num_decks} baraja(s). "
                "¿Carta duplicada o zapato nuevo no registrado?")
        if self.cards_seen + self.unknown_cards >= self.total_cards:
            raise ValueError("El zapato ya no tiene cartas")
        self.running_count += hilo_tag(rank)
        self.cards_seen += 1
        self.seen_by_value[v - 1] += 1

    def remove_card(self, rank: int) -> None:
        """Deshacer un registro (corrección manual)."""
        v = card_value(rank)
        if self.seen_by_value[v - 1] <= 0:
            raise ValueError("No hay ninguna carta de ese valor registrada")
        self.running_count -= hilo_tag(rank)
        self.cards_seen -= 1
        self.seen_by_value[v - 1] -= 1

    def add_unknown(self, n: int = 1) -> None:
        if self.cards_seen + self.unknown_cards + n > self.total_cards:
            raise ValueError("El zapato ya no tiene cartas")
        self.unknown_cards += n

    def resolve_unknown(self, rank: int) -> None:
        """Una carta desconocida (p.ej. la oculta del crupier) se revela."""
        if self.unknown_cards <= 0:
            raise ValueError("No hay cartas desconocidas pendientes")
        self.unknown_cards -= 1
        self.add_card(rank)

    @property
    def cards_remaining(self) -> int:
        return self.total_cards - self.cards_seen - self.unknown_cards

    @property
    def decks_remaining(self) -> float:
        return self.cards_remaining / CARDS_PER_DECK

    @property
    def true_count(self) -> float:
        return self.running_count / max(self.decks_remaining, self.min_decks_divisor)

    @property
    def penetration(self) -> float:
        return (self.cards_seen + self.unknown_cards) / self.total_cards

    def known_remaining_composition(self) -> list[int]:
        """Composición restante deducible SOLO con información visible.

        Las cartas desconocidas ya repartidas no se pueden restar por valor:
        siguen formando parte de lo "no visto", así que la composición devuelta
        incluye su distribución (es la mejor estimación posible)."""
        full = full_deck_counts(self.num_decks)
        return [f - s for f, s in zip(full, self.seen_by_value)]

    def snapshot(self) -> dict:
        return {
            "system": "Hi-Lo",
            "shoe_id": self.shoe_id,
            "num_decks": self.num_decks,
            "running_count": self.running_count,
            "true_count": round(self.true_count, 3),
            "cards_seen": self.cards_seen,
            "unknown_cards": self.unknown_cards,
            "cards_remaining": self.cards_remaining,
            "decks_remaining": round(self.decks_remaining, 3),
            "penetration": round(self.penetration, 4),
            "seen_by_value": dict(zip(["A", "2", "3", "4", "5", "6", "7", "8", "9", "10"], self.seen_by_value)),
            "unseen_by_value": dict(zip(["A", "2", "3", "4", "5", "6", "7", "8", "9", "10"],
                                        self.known_remaining_composition())),
        }
