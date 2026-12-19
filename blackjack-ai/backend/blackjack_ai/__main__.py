"""CLI de Blackjack AI.

Ejemplos:
  python -m blackjack_ai serve --host 0.0.0.0 --port 8000
  python -m blackjack_ai simulate --hands 1000000 --decks 6 --strategy hilo --bets hilo_ramp --pdf ../reports/sim.pdf
  python -m blackjack_ai decide 10 6 vs 10 --decks 6
  python -m blackjack_ai strategy --decks 6 --h17
"""
from __future__ import annotations

import argparse
import json
import sys

from .engine.cards import parse_rank
from .engine.rules import PRESETS, Rules


def _rules(a) -> Rules:
    if getattr(a, "preset", None):
        return PRESETS[a.preset]
    return Rules(num_decks=a.decks, dealer_hits_soft_17=a.h17, surrender=a.surrender,
                 blackjack_payout=1.2 if a.six_five else 1.5, double_after_split=not a.no_das,
                 dealer_peeks=not a.enhc, shuffle_method=a.shuffle, penetration=a.penetration)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="blackjack_ai", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def rule_args(sp):
        sp.add_argument("--preset", choices=list(PRESETS))
        sp.add_argument("--decks", type=int, default=6)
        sp.add_argument("--h17", action="store_true", help="el crupier pide con soft 17")
        sp.add_argument("--surrender", default="late", choices=["none", "late", "early"])
        sp.add_argument("--six-five", action="store_true", help="blackjack paga 6:5")
        sp.add_argument("--no-das", action="store_true")
        sp.add_argument("--enhc", action="store_true", help="sin carta oculta (europeo)")
        sp.add_argument("--shuffle", default="shoe", choices=["shoe", "csm", "rng_per_round"])
        sp.add_argument("--penetration", type=float, default=0.75)

    s = sub.add_parser("serve", help="arranca la API + dashboard")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8000)

    sim = sub.add_parser("simulate", help="ejecuta una simulación Monte Carlo")
    rule_args(sim)
    sim.add_argument("--hands", type=int, default=100_000)
    sim.add_argument("--seed", type=int, default=12345)
    sim.add_argument("--strategy", default="basic")
    sim.add_argument("--bets", default="flat")
    sim.add_argument("--bankroll", type=float, default=10_000)
    sim.add_argument("--unit", type=float, default=10)
    sim.add_argument("--mode", default="live", choices=["live", "rng"])
    sim.add_argument("--json", help="guardar resumen JSON")
    sim.add_argument("--csv", help="guardar CSV")
    sim.add_argument("--pdf", help="guardar PDF")
    sim.add_argument("--save", action="store_true", help="guardar en la base de datos local")

    d = sub.add_parser("decide", help="EV de cada acción: decide 10 6 vs 10")
    rule_args(d)
    d.add_argument("cards", nargs="+")

    st = sub.add_parser("strategy", help="imprime la estrategia básica calculada")
    rule_args(st)

    a = p.parse_args(argv)
    if a.cmd == "serve":
        import uvicorn
        uvicorn.run("blackjack_ai.api.app:create_app", factory=True, host=a.host, port=a.port)
        return 0
    rules = _rules(a)
    if a.cmd == "simulate":
        from .analytics import reports
        from .simulation.engine import SimulationConfig, run_simulation
        cfg = SimulationConfig(rules=rules, mode=a.mode, strategy=a.strategy, bet_system={"name": a.bets},
                               hands=a.hands, seed=a.seed, bankroll=a.bankroll, unit=a.unit)
        res = run_simulation(cfg, progress=lambda f: print(f"\r  progreso {f:6.1%}", end="", file=sys.stderr))
        print(file=sys.stderr)
        keys = ["hands_played", "elapsed_s", "ev_per_initial_unit", "ev_ci95", "analytic_ev_basic_strategy",
                "ev_units_per_round", "ev_units_ci95", "std_units_per_round", "net_money", "max_drawdown",
                "risk_of_ruin_horizon", "interpretation"]
        print(json.dumps({k: res[k] for k in keys}, indent=2, ensure_ascii=False))
        if a.json:
            open(a.json, "wb").write(reports.simulation_json(res))
        if a.csv:
            open(a.csv, "wb").write(reports.simulation_csv(res))
        if a.pdf:
            open(a.pdf, "wb").write(reports.simulation_pdf(res))
        if a.save:
            from .storage.db import Store
            print("guardada con id", Store().save_simulation(f"CLI {a.strategy}", res))
        return 0
    if a.cmd == "decide":
        from .strategy.decision import decide
        if "vs" not in a.cards:
            p.error("formato: decide <cartas> vs <carta crupier>")
        i = a.cards.index("vs")
        res = decide(rules, [parse_rank(c) for c in a.cards[:i]], parse_rank(a.cards[i + 1]))
        for act in res["actions"]:
            print(f"  {act['action']:<10} EV {act['ev']:+.4f}  gana {act['p_win']:.3f}  empata {act['p_push']:.3f}  pierde {act['p_loss']:.3f}")
        print("Recomendado:", res["recommended"], "|", " ".join(res["justification"]))
        return 0
    if a.cmd == "strategy":
        from .strategy.basic import get_strategy
        t = get_strategy(rules)
        g = t.to_grid()
        print(rules.describe(), f"| ventaja casa {t.house_edge:.3%}")
        print("      " + " ".join(f"{u:>3}" for u in g["upcards"]))
        for kind in ("hard", "soft", "pairs"):
            for k, row in g[kind].items():
                print(f"{k:>5} " + " ".join(f"{c:>3}" for c in row))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
