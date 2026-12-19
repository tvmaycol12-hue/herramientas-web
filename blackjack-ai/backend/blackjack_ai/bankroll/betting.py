"""Sistemas de apuesta EXPERIMENTALES (solo dentro del simulador).

Ningún sistema de progresión (p.ej. martingala) cambia el valor esperado de
cada mano: solo redistribuye el riesgo. Se incluyen para poder medirlo.
Las apuestas variables solo pueden aportar ventaja cuando se basan en una
información real (True Count en un zapato que no se rebaraja cada ronda).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class BetContext:
    true_count: float
    bankroll: float
    unit: float
    last_net_units: float | None    # resultado de la ronda anterior (en unidades)
    last_bet_units: float | None
    counting_applicable: bool
    base_edge: float                # EV/mano con estrategia básica a TC 0 (negativo = casa)


class BetSystem:
    name = "base"
    sequential = False             # True: el estado depende de la secuencia (no paralelizable)
    description = ""

    def units(self, ctx: BetContext) -> float:
        raise NotImplementedError

    def to_dict(self) -> dict:
        return {"name": self.name, "description": self.description}


class FlatBet(BetSystem):
    name = "flat"
    description = "Apuesta fija de N unidades en todas las rondas."

    def __init__(self, units: float = 1.0):
        self.n = float(units)

    def units(self, ctx):
        return self.n

    def to_dict(self):
        return {**super().to_dict(), "units": self.n}


class HiLoRamp(BetSystem):
    name = "hilo_ramp"
    description = "Apuesta variable según True Count (TC redondeado hacia abajo)."

    def __init__(self, ramp: dict | None = None, min_units: float = 1.0):
        raw = ramp or {1: 1, 2: 2, 3: 4, 4: 8, 5: 12}
        self.ramp = {int(k): float(v) for k, v in raw.items()}
        self.min_units = float(min_units)

    def units(self, ctx):
        if not ctx.counting_applicable:
            return self.min_units
        tc = math.floor(ctx.true_count)
        best = self.min_units
        for k in sorted(self.ramp):
            if tc >= k:
                best = self.ramp[k]
        return best

    def to_dict(self):
        return {**super().to_dict(), "ramp": self.ramp, "min_units": self.min_units}


class KellyBet(BetSystem):
    name = "kelly"
    sequential = True
    description = ("Fracción de Kelly sobre la ventaja estimada (base + pendiente·TC); "
                   "apuesta mínima cuando la ventaja estimada es <= 0.")

    def __init__(self, fraction: float = 0.5, edge_per_tc: float = 0.005, variance: float = 1.3,
                 min_units: float = 1.0, max_units: float = 50.0):
        self.fraction = fraction
        self.edge_per_tc = edge_per_tc
        self.variance = variance
        self.min_units = min_units
        self.max_units = max_units

    def units(self, ctx):
        tc = ctx.true_count if ctx.counting_applicable else 0.0
        edge = ctx.base_edge + self.edge_per_tc * tc
        if edge <= 0 or ctx.bankroll <= 0:
            return self.min_units
        money = self.fraction * edge * ctx.bankroll / self.variance
        return float(min(self.max_units, max(self.min_units, money / ctx.unit)))

    def to_dict(self):
        return {**super().to_dict(), "fraction": self.fraction, "edge_per_tc": self.edge_per_tc}


class Martingale(BetSystem):
    name = "martingale"
    sequential = True
    description = ("Dobla tras cada pérdida hasta un tope. SOLO para estudio: no altera el EV "
                   "por mano y concentra el riesgo en rachas largas.")

    def __init__(self, base_units: float = 1.0, max_units: float = 64.0):
        self.base = base_units
        self.max_units = max_units

    def units(self, ctx):
        if ctx.last_net_units is None or ctx.last_net_units >= 0:
            return self.base
        nxt = (ctx.last_bet_units or self.base) * 2
        return self.base if nxt > self.max_units else nxt


SYSTEMS = {s.name: s for s in (FlatBet, HiLoRamp, KellyBet, Martingale)}


def make_bet_system(cfg: dict | str | None) -> BetSystem:
    if cfg is None:
        return FlatBet()
    if isinstance(cfg, str):
        cfg = {"name": cfg}
    cfg = dict(cfg)
    name = cfg.pop("name", "flat")
    if name not in SYSTEMS:
        raise ValueError(f"Sistema de apuestas desconocido '{name}'. Opciones: {list(SYSTEMS)}")
    cfg.pop("description", None)
    return SYSTEMS[name](**cfg)


@dataclass
class BankrollLimits:
    initial: float = 1000.0
    unit: float = 10.0
    table_min: float = 0.0
    table_max: float = float("inf")
    stop_loss: float | None = None       # pérdida máxima permitida (positiva)
    max_exposure_units: float = field(default=float("inf"))   # apuesta máxima en unidades

    def clamp_bet(self, units: float, bankroll: float) -> float:
        units = min(units, self.max_exposure_units)
        money = units * self.unit
        money = max(self.table_min, min(self.table_max, money))
        return money


def risk_of_ruin_analytic(mean: float, std: float, bankroll_units: float) -> float:
    """Riesgo de ruina (horizonte infinito) con aproximación de difusión.

    RoR = exp(-2·μ·B / σ²) si μ > 0. Si μ <= 0 la ruina es segura a largo plazo (1.0)."""
    if bankroll_units <= 0:
        return 1.0
    if mean <= 0:
        return 1.0
    if std <= 0:
        return 0.0
    return float(math.exp(-2 * mean * bankroll_units / (std ** 2)))


def risk_of_ruin_bootstrap(results_units, bankroll_units: float, horizon: int, trials: int = 2000,
                           seed: int = 0) -> float:
    """Riesgo de ruina en un horizonte finito re-muestreando resultados simulados."""
    import numpy as np
    arr = np.asarray(results_units, dtype=np.float64)
    if arr.size == 0:
        return float("nan")
    rng = np.random.default_rng(seed)
    ruined = 0
    batch = 200
    done = 0
    while done < trials:
        b = min(batch, trials - done)
        idx = rng.integers(0, arr.size, size=(b, horizon))
        paths = np.cumsum(arr[idx], axis=1)
        ruined += int(np.sum(paths.min(axis=1) <= -bankroll_units))
        done += b
    return ruined / trials


def max_drawdown(path) -> tuple[float, int, int]:
    """(máxima caída desde un pico, índice pico, índice valle)."""
    peak = -float("inf")
    peak_i = 0
    best = (0.0, 0, 0)
    for i, v in enumerate(path):
        if v > peak:
            peak, peak_i = v, i
        dd = peak - v
        if dd > best[0]:
            best = (dd, peak_i, i)
    return best
