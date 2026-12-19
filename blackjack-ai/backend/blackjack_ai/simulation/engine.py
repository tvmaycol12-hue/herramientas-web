"""Motor de simulación Monte Carlo.

* Reproducible: la secuencia se divide en bloques de ``CHUNK`` rondas; el
  bloque i usa la semilla ``seed * 1_000_003 + i``. El resultado es idéntico
  con 1 o N procesos.
* Sin sesgos de truncado: cada bloque usa su propio zapato barajado desde el
  inicio; las estadísticas por mano se agregan sobre todas las rondas.
* Sistemas de apuesta con estado secuencial (Kelly, martingala) se ejecutan
  en un solo bloque continuo (no paralelizable sin cambiar su semántica).

Unidades: el resultado "por mano" se expresa en unidades de apuesta inicial
(net / apuesta inicial) para el EV de la estrategia, y en dinero para el
bankroll.
"""
from __future__ import annotations

import math
import multiprocessing as mp
import os
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from ..agent.autonomous import play_round
from ..bankroll.betting import (BetContext, make_bet_system, max_drawdown,
                                risk_of_ruin_analytic, risk_of_ruin_bootstrap)
from ..counting.hilo import HiLoCounter
from ..engine.rules import Rules
from ..engine.shoe import Shoe
from ..strategy.basic import get_strategy
from ..strategy.policies import make_policy

CHUNK = 25_000
MAX_HANDS = 50_000_000
TC_MIN, TC_MAX = -6, 8


@dataclass
class SimulationConfig:
    rules: Rules = field(default_factory=Rules)
    mode: str = "live"                 # rng | live (etiqueta; las reglas definen el barajado)
    strategy: str = "basic"
    bet_system: dict = field(default_factory=lambda: {"name": "flat", "units": 1})
    hands: int = 100_000
    seed: int = 12345
    bankroll: float = 10_000.0
    unit: float = 10.0
    table_min: float = 0.0
    table_max: float = 1e12
    stop_loss: float | None = None
    workers: int = 0                   # 0 = automático
    ror_horizon: int = 10_000

    def validate(self) -> None:
        if self.mode not in ("rng", "live"):
            raise ValueError("mode debe ser 'rng' o 'live'")
        if not 1 <= self.hands <= MAX_HANDS:
            raise ValueError(f"hands debe estar entre 1 y {MAX_HANDS}")
        if self.strategy == "ev" and self.hands > 20_000:
            raise ValueError("La estrategia 'ev' calcula cada decisión de forma exacta: máximo 20.000 manos")
        if self.unit <= 0 or self.bankroll <= 0:
            raise ValueError("unit y bankroll deben ser positivos")

    def to_dict(self) -> dict:
        return {"rules": self.rules.to_dict(), "mode": self.mode, "strategy": self.strategy,
                "bet_system": self.bet_system, "hands": self.hands, "seed": self.seed,
                "bankroll": self.bankroll, "unit": self.unit, "table_min": self.table_min,
                "table_max": self.table_max if self.table_max < 1e12 else None,
                "stop_loss": self.stop_loss, "ror_horizon": self.ror_horizon}


def _run_chunk(args: tuple) -> dict:
    rules_d, strategy, bet_cfg, n, seed, unit, table_min, table_max, base_edge, bankroll, stop_loss = args
    rules = Rules.from_dict(rules_d)
    shoe = Shoe(rules, seed=seed)
    counter = HiLoCounter(rules.num_decks)
    counter.add_unknown(shoe.unseen_burned)
    policy = make_policy(strategy, rules)
    bets = make_bet_system(bet_cfg)
    net_money = np.empty(n, dtype=np.float64)
    net_per_unit = np.empty(n, dtype=np.float64)     # net / apuesta inicial (EV de la estrategia)
    bet_money = np.empty(n, dtype=np.float64)
    tcs = np.empty(n, dtype=np.int8)
    wins = losses = pushes = bjs = dealer_bjs = doubles = splits = surrenders = ins_taken = 0
    wagered = 0.0
    last_net = last_bet = None
    bank = bankroll
    played = 0
    stop_reason = ""
    for i in range(n):
        if shoe.prepare_round():
            counter.reset()
            counter.add_unknown(shoe.unseen_burned)
        tc = counter.true_count
        units = bets.units(BetContext(tc, bank, unit, last_net, last_bet,
                                      rules.counting_applicable, base_edge))
        money = max(table_min, min(table_max, units * unit))
        units = money / unit
        if bets.sequential and money > bank:
            stop_reason = "ruina: bankroll insuficiente para la apuesta"
            break
        if bets.sequential and stop_loss is not None and bankroll - bank >= stop_loss:
            stop_reason = "límite de pérdida alcanzado"
            break
        res = play_round(shoe, rules, counter, policy, units)
        net = res.net
        net_money[i] = net * unit
        net_per_unit[i] = net / units
        bet_money[i] = money
        tcs[i] = max(TC_MIN, min(TC_MAX, math.floor(tc)))
        bank += net * unit
        wagered += res.wagered * unit
        last_net, last_bet = net, units
        played += 1
        if net > 0:
            wins += 1
        elif net < 0:
            losses += 1
        else:
            pushes += 1
        bjs += res.player_blackjack
        dealer_bjs += res.dealer_blackjack
        ins_taken += res.insurance_net != 0
        for h in res.hands:
            doubles += h["doubled"]
            surrenders += h["surrendered"]
        splits += len(res.hands) - 1
    return {"net_money": net_money[:played], "net_per_unit": net_per_unit[:played],
            "bet_money": bet_money[:played], "tcs": tcs[:played],
            "counts": dict(wins=wins, losses=losses, pushes=pushes, blackjacks=bjs,
                           dealer_blackjacks=dealer_bjs, doubles=doubles, splits=splits,
                           surrenders=surrenders, insurance_taken=ins_taken),
            "wagered": wagered, "stop_reason": stop_reason, "shuffles": shoe.shoe_id}


def _downsample(arr: np.ndarray, points: int = 400) -> list[float]:
    if arr.size <= points:
        return [round(float(x), 2) for x in arr]
    idx = np.linspace(0, arr.size - 1, points).astype(int)
    return [round(float(x), 2) for x in arr[idx]]


def run_simulation(cfg: SimulationConfig, progress=None) -> dict:
    cfg.validate()
    t0 = time.time()
    rules = cfg.rules
    base_edge = -get_strategy(rules).house_edge
    bets = make_bet_system(cfg.bet_system)
    if bets.sequential:
        sizes = [cfg.hands]
    else:
        sizes = [CHUNK] * (cfg.hands // CHUNK)
        if cfg.hands % CHUNK:
            sizes.append(cfg.hands % CHUNK)
    rd = rules.to_dict()
    args = [(rd, cfg.strategy, cfg.bet_system, n, cfg.seed * 1_000_003 + i, cfg.unit,
             cfg.table_min, cfg.table_max, base_edge, cfg.bankroll, cfg.stop_loss)
            for i, n in enumerate(sizes)]
    workers = cfg.workers or min(len(args), os.cpu_count() or 1)
    results: list[dict] = []
    if workers <= 1 or len(args) == 1:
        for a in args:
            results.append(_run_chunk(a))
            if progress:
                progress(len(results) / len(args))
    else:
        # "spawn" evita problemas de fork con hilos (la API ejecuta simulaciones en hilos).
        with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn")) as ex:
            for r in ex.map(_run_chunk, args):
                results.append(r)
                if progress:
                    progress(len(results) / len(args))
    net_money = np.concatenate([r["net_money"] for r in results])
    npu = np.concatenate([r["net_per_unit"] for r in results])
    bet_money = np.concatenate([r["bet_money"] for r in results])
    tcs = np.concatenate([r["tcs"] for r in results])
    counts: dict = {}
    for r in results:
        for k, v in r["counts"].items():
            counts[k] = counts.get(k, 0) + int(v)
    wagered = sum(r["wagered"] for r in results)
    n = int(net_money.size)
    elapsed = time.time() - t0
    return summarize(cfg, net_money, npu, bet_money, tcs, counts, wagered, n, elapsed, base_edge,
                     stop_reason=next((r["stop_reason"] for r in results if r["stop_reason"]), ""))


def summarize(cfg, net_money, npu, bet_money, tcs, counts, wagered, n, elapsed, base_edge, stop_reason=""):
    if n == 0:
        return {"config": cfg.to_dict(), "hands_played": 0, "error": stop_reason or "sin manos"}
    mean_u = float(npu.mean())
    sd_u = float(npu.std(ddof=1)) if n > 1 else 0.0
    se_u = sd_u / math.sqrt(n)
    mean_m = float(net_money.mean())
    sd_m = float(net_money.std(ddof=1)) if n > 1 else 0.0
    path = cfg.bankroll + np.cumsum(net_money)
    dd, peak_i, trough_i = max_drawdown(np.concatenate([[cfg.bankroll], path]))
    ruined_idx = np.nonzero(path <= 0)[0]
    by_tc = []
    for t in range(TC_MIN, TC_MAX + 1):
        m = tcs == t
        k = int(m.sum())
        if k == 0:
            continue
        sub = npu[m]
        s = float(sub.std(ddof=1)) if k > 1 else 0.0
        by_tc.append({"tc": t, "hands": k, "freq": k / n, "ev_per_unit": float(sub.mean()),
                      "ci95": 1.96 * s / math.sqrt(k), "avg_bet": float(bet_money[m].mean())})
    vals, cnts = np.unique(np.round(npu, 2), return_counts=True)
    if vals.size <= 40:
        hist = {"values": [float(v) for v in vals], "counts": cnts.tolist()}
    else:
        h, e = np.histogram(npu, bins=30)
        hist = {"values": [round(float((e[i] + e[i + 1]) / 2), 3) for i in range(len(h))],
                "counts": h.tolist()}
    units_mean = mean_m / cfg.unit
    units_sd = sd_m / cfg.unit
    br_units = cfg.bankroll / cfg.unit
    ci = 1.96 * se_u
    ci_units = 1.96 * units_sd / math.sqrt(n)
    return {
        "config": cfg.to_dict(),
        "hands_played": n,
        "elapsed_s": round(elapsed, 3),
        "hands_per_second": round(n / elapsed) if elapsed > 0 else None,
        "counts": counts,
        "rates": {k: v / n for k, v in counts.items()},
        "ev_per_initial_unit": mean_u,
        "ev_ci95": [mean_u - ci, mean_u + ci],
        "std_per_initial_unit": sd_u,
        "analytic_ev_basic_strategy": base_edge,
        # Resultado ponderado por la apuesta (incluye el efecto de la apuesta variable):
        "ev_units_per_round": units_mean,
        "ev_units_ci95": [units_mean - ci_units, units_mean + ci_units],
        "std_units_per_round": units_sd,
        "net_money": float(net_money.sum()),
        "wagered_money": wagered,
        "return_on_wagered": float(net_money.sum()) / wagered if wagered else 0.0,
        "mean_money_per_hand": mean_m,
        "std_money_per_hand": sd_m,
        "final_bankroll": float(path[-1]),
        "min_bankroll": float(path.min()),
        "max_drawdown": float(dd),
        "max_drawdown_hands": [int(peak_i), int(trough_i)],
        "ruined": bool(ruined_idx.size),
        "ruin_hand": int(ruined_idx[0]) + 1 if ruined_idx.size else None,
        "risk_of_ruin_infinite": risk_of_ruin_analytic(units_mean, units_sd, br_units),
        "risk_of_ruin_horizon": risk_of_ruin_bootstrap(net_money / cfg.unit, br_units,
                                                       min(cfg.ror_horizon, max(n, 1)),
                                                       trials=1000, seed=cfg.seed),
        "ror_horizon_hands": min(cfg.ror_horizon, max(n, 1)),
        "by_true_count": by_tc,
        "bankroll_curve": _downsample(path),
        "histogram_units": hist,
        "stop_reason": stop_reason,
        "significant": bool(units_mean - ci_units > 0 or units_mean + ci_units < 0),
        "interpretation": _interpret(units_mean, ci_units, n),
        "interpretation_strategy": ("EV de la estrategia por unidad de apuesta inicial (sin efecto de la "
                                    f"apuesta variable): {mean_u:+.4%} ± {ci:.4%} (IC95%)."),
    }


def _interpret(mean: float, ci: float, n: int) -> str:
    """mean/ci en unidades por ronda (ponderado por la apuesta)."""
    lo, hi = mean - ci, mean + ci
    rng = f"IC95% {lo:+.4f} a {hi:+.4f} unidades/ronda"
    n_txt = f"{n:,}".replace(",", ".")
    if lo > 0:
        return (f"Resultado esperado positivo y estadísticamente significativo ({rng}) en {n_txt} manos "
                "simuladas. La varianza a corto plazo sigue siendo alta.")
    if hi < 0:
        return (f"Resultado esperado negativo y estadísticamente significativo ({rng}): "
                "la casa tiene ventaja con esta configuración.")
    return (f"El intervalo ({rng}) incluye el 0: la muestra no permite afirmar ventaja ni "
            "desventaja. Hacen falta más manos.")
