"""RNG Analyzer: Blackjack digital.

Principios:
* Si el juego rebaraja (o genera cartas independientes) en cada ronda, la
  composición al empezar cada ronda es SIEMPRE la del zapato completo. Las
  cartas de rondas anteriores no cambian ninguna probabilidad: el conteo de
  cartas no es aplicable y no se buscan "patrones".
* La única palanca matemática es elegir mesas con mejores reglas y jugar la
  estrategia óptima. La ventaja de la casa se calcula, no se estima a ojo.
* Si hay datos de cartas observadas, se ofrecen PRUEBAS ESTADÍSTICAS
  verificables (no predicciones) para distinguir rebarajado por ronda de un
  zapato que se agota.
"""
from __future__ import annotations

import math
from dataclasses import replace

from ..engine.cards import SUITS, card_value, full_deck_counts
from ..engine.rules import Rules
from ..counting.hilo import hilo_tag
from ..strategy.basic import get_strategy

SHUFFLE_MODELS = {
    "rng_per_round": ("RNG / rebarajado en cada ronda",
                      "Cada ronda parte de un zapato completo: las cartas anteriores no aportan "
                      "información. El conteo de cartas NO es aplicable."),
    "csm": ("Máquina de barajado continuo (CSM)",
            "Las cartas usadas vuelven al zapato: el efecto de eliminación es prácticamente nulo. "
            "El conteo de cartas NO es aplicable."),
    "shoe": ("Zapato con penetración",
             "Las cartas se reparten hasta un corte y luego se rebaraja. El conteo SOLO es aplicable "
             "si el juego realmente reparte de un zapato persistente y esto es verificable."),
}


def house_edge(rules: Rules) -> float:
    """Ventaja de la casa (positivo = casa) por CA de primer orden."""
    return get_strategy(rules).house_edge


def rule_effects(rules: Rules) -> list[dict]:
    """Efecto CALCULADO de cambiar cada regla respecto a la mesa dada."""
    base = house_edge(rules)
    variants = []
    alt = {
        "dealer_hits_soft_17": not rules.dealer_hits_soft_17,
        "double_after_split": not rules.double_after_split,
        "surrender": "late" if rules.surrender == "none" else "none",
        "blackjack_payout": 1.2 if rules.blackjack_payout == 1.5 else 1.5,
        "dealer_peeks": not rules.dealer_peeks,
        "resplit_aces": not rules.resplit_aces,
        "double_on": "any" if rules.double_on != "any" else "10-11",
    }
    for field_, val in alt.items():
        r2 = replace(rules, **{field_: val})
        he = house_edge(r2)
        variants.append({"rule": field_, "from": getattr(rules, field_), "to": val,
                         "house_edge": he, "delta": he - base})
    for nd in (1, 2, 4, 6, 8):
        if nd != rules.num_decks:
            he = house_edge(replace(rules, num_decks=nd))
            variants.append({"rule": "num_decks", "from": rules.num_decks, "to": nd,
                             "house_edge": he, "delta": he - base})
    variants.sort(key=lambda v: v["delta"])
    return variants


def analyze(rules: Rules) -> dict:
    table = get_strategy(rules)
    he = table.house_edge
    model_name, model_txt = SHUFFLE_MODELS[rules.shuffle_method]
    return {
        "rules": rules.to_dict(),
        "rules_text": rules.describe(),
        "house_edge": he,
        "player_ev_per_hand": -he,
        "method": ("Análisis combinatorio de primer orden: EV de cada mano inicial con la mejor acción, "
                   "eliminando las 3 cartas iniciales; validado contra simulación Monte Carlo."),
        "shuffle_model": {"name": model_name, "explanation": model_txt,
                          "counting_applicable": rules.counting_applicable},
        "independence_statement": (
            "En un RNG independiente, que una carta haya salido menos en rondas anteriores NO aumenta su "
            "probabilidad futura. Este analizador no infiere patrones a partir de resultados pasados."),
        "basic_strategy": table.to_grid(),
        "rule_effects": rule_effects(rules),
    }


def compare(configs: list[Rules]) -> list[dict]:
    rows = [{"name": r.name, "rules_text": r.describe(), "house_edge": house_edge(r),
             "counting_applicable": r.counting_applicable, "rules": r.to_dict()} for r in configs]
    rows.sort(key=lambda x: x["house_edge"])
    return rows


def shuffle_evidence(cards: list[str | int], num_decks: int, suits: list[str] | None = None) -> dict:
    """Pruebas sobre una secuencia observada de cartas CONSECUTIVAS del mismo juego.

    1. Bondad de ajuste χ² de las frecuencias por valor frente a la composición del zapato.
    2. Correlación entre el Running Count de las cartas previas y la etiqueta Hi-Lo de la
       siguiente. En un zapato que se agota es NEGATIVA (si salieron bajas, quedan altas);
       con rebarajado por ronda es ~0.
    3. Si hay palos: si una carta exacta aparece más veces que barajas hay en el zapato,
       es una PRUEBA de que hubo rebarajado dentro de la ventana observada.
    Son pruebas estadísticas, no predicciones.
    """
    from ..engine.cards import Card, SYMBOL_TO_SUIT, parse_rank
    ranks: list[int] = []
    parsed_suits: list[str] = []
    for c in cards:
        if isinstance(c, int):
            ranks.append(parse_rank(c))
            continue
        t = str(c).strip()
        has_suit = len(t) > 1 and (t[-1].upper() in SUITS or t[-1] in SYMBOL_TO_SUIT)
        if has_suit:
            card = Card.parse(t)
            ranks.append(card.rank)
            parsed_suits.append(card.suit)
        else:
            ranks.append(parse_rank(t))
    if suits is None and len(parsed_suits) == len(ranks):
        suits = parsed_suits
    n = len(ranks)
    if n < 30:
        return {"verdict": "INFORMACIÓN INSUFICIENTE", "cards": n,
                "explanation": "Se necesitan al menos 30 cartas consecutivas (idealmente miles)."}
    full = full_deck_counts(num_decks)
    tot = sum(full)
    obs = [0] * 10
    for r in ranks:
        obs[card_value(r) - 1] += 1
    chi2 = sum((o - n * f / tot) ** 2 / (n * f / tot) for o, f in zip(obs, full))
    # p-valor aproximado con 9 g.l. (Wilson–Hilferty)
    k = 9
    z_chi = ((chi2 / k) ** (1 / 3) - (1 - 2 / (9 * k))) / math.sqrt(2 / (9 * k))
    p_chi = 0.5 * math.erfc(z_chi / math.sqrt(2))
    rc = 0
    xs, ys = [], []
    for r in ranks:
        xs.append(rc)
        t = hilo_tag(r)
        ys.append(t)
        rc += t
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    corr = sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else 0.0
    z_corr = corr * math.sqrt(n)
    p_corr = 0.5 * math.erfc(-z_corr / math.sqrt(2))   # una cola (correlación negativa)
    exact_overflow = None
    if suits and len(suits) == n:
        seen: dict = {}
        for r, s in zip(ranks, suits):
            seen[(r, s)] = seen.get((r, s), 0) + 1
        over = [k for k, v in seen.items() if v > num_decks]
        exact_overflow = len(over)
    if exact_overflow:
        verdict = "REBARAJADO DEMOSTRADO"
        expl = ("Al menos una carta exacta aparece más veces de las que existen en el zapato: hubo "
                "rebarajado dentro de la ventana observada.")
    elif p_corr < 0.01:
        verdict = "COMPATIBLE CON ZAPATO QUE SE AGOTA"
        expl = ("Correlación negativa significativa entre el conteo previo y la carta siguiente: "
                "patrón esperado en un zapato persistente. Verificar con más datos antes de contar.")
    else:
        verdict = "COMPATIBLE CON CARTAS INDEPENDIENTES / REBARAJADO"
        expl = ("No hay evidencia de efecto de eliminación de cartas. Tratar el juego como RNG "
                "independiente: el conteo no aporta ventaja.")
    return {"verdict": verdict, "cards": n, "explanation": expl,
            "chi2": chi2, "chi2_p_value": p_chi,
            "chi2_note": "p bajo (<0,01) indicaría frecuencias anómalas respecto a una baraja francesa.",
            "count_next_card_correlation": corr, "correlation_z": z_corr, "correlation_p_one_sided": p_corr,
            "exact_card_overflow": exact_overflow, "observed_by_value": obs,
            "suits_known": bool(suits), "valid_suits": list(SUITS)}
