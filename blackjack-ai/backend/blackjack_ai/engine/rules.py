"""Reglas configurables de una mesa de Blackjack.

Ninguna regla se inventa: cada parámetro es explícito y se valida.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

DoubleOn = Literal["any", "9-11", "10-11"]
Surrender = Literal["none", "late", "early"]
ShuffleMethod = Literal["rng_per_round", "csm", "shoe"]

ALLOWED_DECKS = (1, 2, 4, 6, 8)


@dataclass(frozen=True)
class Rules:
    num_decks: int = 6
    dealer_hits_soft_17: bool = False          # False = se planta en soft 17 (S17)
    double_after_split: bool = True            # DAS
    double_on: DoubleOn = "any"                # restricción para doblar
    max_split_hands: int = 4                   # nº máximo de manos tras dividir
    resplit_aces: bool = False
    hit_split_aces: bool = False               # ases divididos reciben solo 1 carta
    split_by_value: bool = True                # J+K se pueden dividir (mismo valor)
    surrender: Surrender = "late"
    blackjack_payout: float = 1.5              # 3:2 = 1.5 ; 6:5 = 1.2
    dealer_peeks: bool = True                  # False = ENHC (sin carta oculta, europeo)
    insurance_allowed: bool = True
    shuffle_method: ShuffleMethod = "shoe"     # rng_per_round | csm | shoe
    penetration: float = 0.75                  # fracción repartida antes de barajar (shoe)
    burn_cards: int = 1                        # cartas quemadas (boca abajo) tras barajar
    name: str = field(default="Mesa personalizada", compare=False)

    def __post_init__(self) -> None:
        if self.num_decks not in ALLOWED_DECKS:
            raise ValueError(f"num_decks debe ser uno de {ALLOWED_DECKS}")
        if self.double_on not in ("any", "9-11", "10-11"):
            raise ValueError("double_on inválido")
        if self.surrender not in ("none", "late", "early"):
            raise ValueError("surrender inválido")
        if self.shuffle_method not in ("rng_per_round", "csm", "shoe"):
            raise ValueError("shuffle_method inválido")
        if not 2 <= self.max_split_hands <= 8:
            raise ValueError("max_split_hands debe estar entre 2 y 8")
        if self.blackjack_payout not in (1.5, 1.2, 1.0, 2.0):
            raise ValueError("blackjack_payout admitido: 1.5 (3:2), 1.2 (6:5), 1.0, 2.0")
        if not 0.2 <= self.penetration <= 0.95:
            raise ValueError("penetration debe estar entre 0.2 y 0.95")
        if not 0 <= self.burn_cards <= 5:
            raise ValueError("burn_cards entre 0 y 5")

    # --- utilidades -------------------------------------------------------
    def can_double_total(self, total: int) -> bool:
        if self.double_on == "any":
            return True
        if self.double_on == "9-11":
            return total in (9, 10, 11)
        return total in (10, 11)

    @property
    def counting_applicable(self) -> bool:
        """El conteo solo tiene sentido si el zapato no se rebaraja cada ronda."""
        return self.shuffle_method == "shoe"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "Rules":
        if not data:
            return cls()
        allowed = {f for f in cls.__dataclass_fields__}
        clean = {k: v for k, v in data.items() if k in allowed}
        if "blackjack_payout" in clean:
            clean["blackjack_payout"] = float(clean["blackjack_payout"])
        return cls(**clean)

    def describe(self) -> str:
        parts = [f"{self.num_decks} baraja(s)",
                 "H17" if self.dealer_hits_soft_17 else "S17",
                 "DAS" if self.double_after_split else "NDAS",
                 f"doblar: {self.double_on}",
                 f"rendición: {self.surrender}",
                 "BJ 3:2" if self.blackjack_payout == 1.5 else
                 ("BJ 6:5" if self.blackjack_payout == 1.2 else f"BJ x{self.blackjack_payout}"),
                 "peek" if self.dealer_peeks else "ENHC",
                 f"barajado: {self.shuffle_method}"]
        if self.shuffle_method == "shoe":
            parts.append(f"penetración {int(self.penetration * 100)}%")
        return ", ".join(parts)


PRESETS: dict[str, Rules] = {
    "vegas_6d_s17": Rules(num_decks=6, dealer_hits_soft_17=False, surrender="late",
                          name="6 barajas S17 DAS LS 3:2"),
    "vegas_6d_h17": Rules(num_decks=6, dealer_hits_soft_17=True, surrender="late",
                          name="6 barajas H17 DAS LS 3:2"),
    "atlantic_8d": Rules(num_decks=8, dealer_hits_soft_17=False, surrender="late",
                         name="8 barajas S17 DAS LS 3:2"),
    "double_deck_h17": Rules(num_decks=2, dealer_hits_soft_17=True, surrender="none",
                             penetration=0.65, name="2 barajas H17 DAS 3:2"),
    "single_deck_65": Rules(num_decks=1, dealer_hits_soft_17=True, surrender="none",
                            double_after_split=False, blackjack_payout=1.2,
                            penetration=0.6, name="1 baraja H17 6:5"),
    "european_enhc": Rules(num_decks=6, dealer_peeks=False, surrender="none",
                           double_on="9-11", name="Europeo ENHC 6 barajas"),
    "rng_online": Rules(num_decks=8, dealer_hits_soft_17=False, surrender="none",
                        shuffle_method="rng_per_round", name="RNG online 8 barajas (rebaraja cada ronda)"),
    "live_dealer_8d": Rules(num_decks=8, dealer_hits_soft_17=False, surrender="none",
                            dealer_peeks=False, penetration=0.5,
                            name="Live dealer 8 barajas ENHC, ~50% penetración"),
}
