"""Informes descargables: JSON, CSV y PDF (reportlab)."""
from __future__ import annotations

import csv
import io
import json
import time


def simulation_json(sim: dict) -> bytes:
    return json.dumps(sim, indent=2, ensure_ascii=False, default=str).encode("utf-8")


def simulation_csv(sim: dict) -> bytes:
    s = sim["summary"] if "summary" in sim else sim
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["métrica", "valor"])
    for k in ("hands_played", "ev_per_initial_unit", "std_per_initial_unit", "ev_units_per_round",
              "std_units_per_round", "analytic_ev_basic_strategy", "net_money", "wagered_money",
              "return_on_wagered", "final_bankroll", "min_bankroll", "max_drawdown",
              "risk_of_ruin_infinite", "risk_of_ruin_horizon", "ror_horizon_hands", "elapsed_s"):
        w.writerow([k, s.get(k)])
    lo, hi = s.get("ev_units_ci95", [None, None])
    w.writerow(["ev_units_ci95_low", lo])
    w.writerow(["ev_units_ci95_high", hi])
    for k, v in (s.get("counts") or {}).items():
        w.writerow([f"count_{k}", v])
    w.writerow([])
    w.writerow(["true_count", "manos", "frecuencia", "ev_por_unidad", "ic95", "apuesta_media"])
    for b in s.get("by_true_count", []):
        w.writerow([b["tc"], b["hands"], round(b["freq"], 6), round(b["ev_per_unit"], 6),
                    round(b["ci95"], 6), round(b["avg_bet"], 2)])
    w.writerow([])
    w.writerow(["config", json.dumps(s.get("config"), ensure_ascii=False)])
    return buf.getvalue().encode("utf-8")


def rows_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    if not rows:
        return b""
    keys = list(rows[0].keys())
    w = csv.DictWriter(buf, fieldnames=keys)
    w.writeheader()
    for r in rows:
        w.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                    for k, v in r.items()})
    return buf.getvalue().encode("utf-8")


def simulation_pdf(sim: dict, title: str = "Informe de simulación — Blackjack AI") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics.charts.lineplots import LinePlot

    s = sim["summary"] if "summary" in sim else sim
    cfg = s.get("config", {})
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=title)
    st = getSampleStyleSheet()
    els = [Paragraph(title, st["Title"]),
           Paragraph(time.strftime("Generado %Y-%m-%d %H:%M"), st["Normal"]), Spacer(1, 8)]
    rules = cfg.get("rules", {})
    els.append(Paragraph("Configuración", st["Heading2"]))
    cfg_rows = [["Modalidad", cfg.get("mode")], ["Estrategia", cfg.get("strategy")],
                ["Apuestas", json.dumps(cfg.get("bet_system"), ensure_ascii=False)],
                ["Manos", f"{s.get('hands_played', 0):,}"], ["Semilla", cfg.get("seed")],
                ["Barajas", rules.get("num_decks")],
                ["Crupier", "H17" if rules.get("dealer_hits_soft_17") else "S17"],
                ["DAS", rules.get("double_after_split")], ["Rendición", rules.get("surrender")],
                ["Pago BJ", rules.get("blackjack_payout")], ["Barajado", rules.get("shuffle_method")],
                ["Penetración", rules.get("penetration")]]
    els.append(_table(cfg_rows, colors))
    els.append(Paragraph("Resultados", st["Heading2"]))
    ci = s.get("ev_units_ci95", [0, 0])
    res_rows = [
        ["EV estrategia (por unidad inicial)", f"{s.get('ev_per_initial_unit', 0):+.4%}"],
        ["EV analítico estrategia básica", f"{s.get('analytic_ev_basic_strategy', 0):+.4%}"],
        ["Resultado medio (unidades/ronda)", f"{s.get('ev_units_per_round', 0):+.5f}"],
        ["IC 95% (unidades/ronda)", f"{ci[0]:+.5f} a {ci[1]:+.5f}"],
        ["Desviación típica (unidades/ronda)", f"{s.get('std_units_per_round', 0):.4f}"],
        ["Beneficio neto", f"{s.get('net_money', 0):,.2f}"],
        ["Total apostado", f"{s.get('wagered_money', 0):,.2f}"],
        ["Bankroll final / mínimo", f"{s.get('final_bankroll', 0):,.2f} / {s.get('min_bankroll', 0):,.2f}"],
        ["Máximo drawdown", f"{s.get('max_drawdown', 0):,.2f}"],
        ["Riesgo de ruina (infinito)", f"{s.get('risk_of_ruin_infinite', 0):.2%}"],
        [f"Riesgo de ruina ({s.get('ror_horizon_hands')} manos)", f"{s.get('risk_of_ruin_horizon', 0):.2%}"],
    ]
    counts = s.get("counts", {})
    n = max(s.get("hands_played", 1), 1)
    for k in ("wins", "losses", "pushes", "blackjacks", "doubles", "splits", "surrenders"):
        res_rows.append([k, f"{counts.get(k, 0):,} ({counts.get(k, 0) / n:.2%})"])
    els.append(_table(res_rows, colors))
    els.append(Spacer(1, 6))
    els.append(Paragraph(s.get("interpretation", ""), st["Normal"]))
    els.append(Paragraph(s.get("interpretation_strategy", ""), st["Normal"]))
    curve = s.get("bankroll_curve") or []
    if len(curve) > 2:
        els.append(Paragraph("Evolución del bankroll", st["Heading2"]))
        d = Drawing(460, 180)
        lp = LinePlot()
        lp.x, lp.y, lp.width, lp.height = 40, 20, 400, 150
        lp.data = [[(i, v) for i, v in enumerate(curve)]]
        lp.lines[0].strokeColor = colors.HexColor("#1f6feb")
        d.add(lp)
        els.append(d)
    if s.get("by_true_count"):
        els.append(Paragraph("Resultado por True Count", st["Heading2"]))
        rows = [["TC", "Manos", "Frec.", "EV/unidad", "IC95"]]
        for b in s["by_true_count"]:
            rows.append([b["tc"], f"{b['hands']:,}", f"{b['freq']:.2%}", f"{b['ev_per_unit']:+.4f}",
                         f"±{b['ci95']:.4f}"])
        els.append(_table(rows, colors, header=True))
    els.append(Spacer(1, 10))
    els.append(Paragraph("Aviso: resultados de simulación con incertidumbre estadística. El Blackjack no "
                         "garantiza ganancias; la varianza a corto plazo es alta.", st["Italic"]))
    doc.build(els)
    return buf.getvalue()


def _table(rows, colors, header=False):
    from reportlab.platypus import Table, TableStyle
    t = Table([[str(c) for c in r] for r in rows], hAlign="LEFT")
    style = [("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef7")))
    t.setStyle(TableStyle(style))
    return t
