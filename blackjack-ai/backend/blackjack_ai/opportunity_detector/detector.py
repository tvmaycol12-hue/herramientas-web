"""Opportunity Detector: clasifica una situación de mesa.

Clases: FAVORABLE · DESFAVORABLE · NEUTRAL · INFORMACIÓN INSUFICIENTE

Se basa en la VENTAJA MATEMÁTICA calculada (reglas + composición visible),
nunca en rachas de resultados. Los resultados observados solo se usan para
mostrar que una racha es compatible con el azar.
"""
from __future__ import annotations

import math

from ..engine.rules import Rules
from ..strategy.basic import generate, get_strategy

FAVORABLE, UNFAVORABLE, NEUTRAL, INSUFFICIENT = ("FAVORABLE", "DESFAVORABLE", "NEUTRAL",
                                                 "INFORMACIÓN INSUFICIENTE")
SD_PER_HAND = 1.15          # desviación típica aproximada de una mano de Blackjack (unidades)


def classify(rules: Rules, mode: str = "live", composition: list[int] | None = None,
             true_count: float | None = None, cards_seen: int = 0, tracked_from_start: bool = True,
             rules_verified: bool = True, margin: float = 0.002,
             observed_hands: int | None = None, observed_net_units: float | None = None) -> dict:
    reasons: list[str] = []
    base = -get_strategy(rules).house_edge
    reasons.append(f"Reglas ({rules.describe()}): EV base con estrategia óptima {base:+.3%} por mano.")
    counting = rules.counting_applicable and mode == "live"
    edge = base
    edge_source = "reglas (zapato completo)"
    if not rules_verified:
        return _result(INSUFFICIENT, None, reasons + [
            "Las reglas de la mesa no están verificadas: sin reglas exactas no se puede calcular la ventaja."],
            rules, mode, margin)
    if mode == "rng" or not rules.counting_applicable:
        reasons.append("Barajado por ronda / continuo: las cartas pasadas no cambian las probabilidades; "
                       "el conteo no aplica y no se buscan patrones.")
    elif counting:
        if not tracked_from_start:
            return _result(INSUFFICIENT, None, reasons + [
                "El conteo no se ha seguido desde el inicio del zapato: el True Count no es fiable.",
                "Espera al próximo barajado y registra desde la primera carta."], rules, mode, margin)
        if composition is not None and sum(composition) >= 20:
            edge = -generate(rules, composition).house_edge
            edge_source = "composición visible (análisis combinatorio de primer orden)"
            reasons.append(f"Cartas vistas: {cards_seen}. EV de la próxima ronda según la composición "
                           f"restante: {edge:+.3%}.")
        elif true_count is not None:
            edge = base + 0.005 * true_count
            edge_source = "aproximación Hi-Lo (~0,5% por punto de TC)"
            reasons.append(f"TC {true_count:+.2f}: ventaja aproximada {edge:+.3%} (regla de ~0,5%/TC).")
        if true_count is not None:
            reasons.append(f"True Count actual: {true_count:+.2f}.")
    if edge > margin:
        cls = FAVORABLE
        reasons.append(f"La ventaja estimada supera el margen de seguridad de {margin:.2%} "
                       "(que cubre el error de aproximación del modelo).")
    elif edge < -margin:
        cls = UNFAVORABLE
        reasons.append("La casa conserva ventaja matemática en esta situación.")
    else:
        cls = NEUTRAL
        reasons.append(f"La ventaja estimada está dentro de ±{margin:.2%}: no se distingue de cero "
                       "con la precisión del modelo.")
    out = _result(cls, edge, reasons, rules, mode, margin)
    out["edge_source"] = edge_source
    out["counting_applicable"] = counting
    if edge and abs(edge) > 1e-9:
        n_hands = (SD_PER_HAND / abs(edge)) ** 2
        out["hands_for_one_sd"] = n_hands
        reasons.append(f"Variabilidad: con σ≈{SD_PER_HAND} por mano, hacen falta ~{n_hands:,.0f} manos "
                       "para que el valor esperado iguale una desviación típica del resultado.")
    if observed_hands:
        out["observed"] = streak_check(observed_hands, observed_net_units or 0.0, edge)
        reasons.append(out["observed"]["explanation"])
    return out


def streak_check(hands: int, net_units: float, expected_edge: float) -> dict:
    """¿Es una racha compatible con el EV calculado? (prueba z)."""
    sd = SD_PER_HAND * math.sqrt(hands)
    z = (net_units - expected_edge * hands) / sd if sd > 0 else 0.0
    compatible = abs(z) < 2
    return {"hands": hands, "net_units": net_units, "expected_units": expected_edge * hands,
            "sd_units": sd, "z": z, "compatible_with_model": compatible,
            "explanation": (f"Resultado observado {net_units:+.1f} u en {hands} manos (z={z:+.2f}). "
                            + ("Es compatible con el azar: una racha NO demuestra ventaja."
                               if compatible else
                               "Desviación inusual (|z|≥2): revisar reglas/registro; aun así no prueba ventaja."))}


def _result(cls, edge, reasons, rules, mode, margin) -> dict:
    return {"classification": cls, "estimated_edge": edge, "margin": margin, "mode": mode,
            "rules_text": rules.describe(), "reasons": reasons,
            "disclaimer": "Clasificación matemática con incertidumbre; no garantiza ganancias."}
