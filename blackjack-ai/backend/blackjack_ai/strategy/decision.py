"""Decision Engine: compara HIT / STAND / DOUBLE / SPLIT / SURRENDER.

Para cada acción legal devuelve EV, probabilidades de ganar/empatar/perder y
desviación típica, y recomienda la de MAYOR EV. Además indica qué diría la
estrategia básica y la desviación Hi-Lo, para justificar la decisión.

La composición usada es SIEMPRE la conocida por el jugador:
  * RNG / desconocida: zapato completo menos las cartas visibles de la mano;
  * LIVE: lo que proporciona el contador (todas las cartas vistas del zapato).
"""
from __future__ import annotations

from ..engine.cards import RANK_LABELS, card_value, full_deck_counts
from ..engine.hand import hand_total
from ..engine.rules import Rules
from .basic import get_strategy
from .deviations import find_deviation, take_insurance
from .ev import make_calculator, remove_cards


def legal_actions_for(rules: Rules, cards: list[int], hands_now: int = 1,
                      is_split_hand: bool = False, split_from_aces: bool = False) -> list[str]:
    total, _ = hand_total(cards)
    if total >= 21:
        return ["stand"]
    if split_from_aces and not rules.hit_split_aces:
        acts = ["stand"]
    else:
        acts = ["hit", "stand"]
    two = len(cards) == 2
    if two and rules.can_double_total(total) and (not is_split_hand or rules.double_after_split):
        if not (split_from_aces and not rules.hit_split_aces):
            acts.append("double")
    vals = [card_value(c) for c in cards]
    pair = two and (vals[0] == vals[1] if rules.split_by_value else cards[0] == cards[1])
    if pair and hands_now < rules.max_split_hands and not (split_from_aces and not rules.resplit_aces):
        acts.append("split")
    if two and not is_split_hand and hands_now == 1 and rules.surrender != "none":
        acts.append("surrender")
    return acts


ES = {"hit": "PEDIR", "stand": "PLANTARSE", "double": "DOBLAR", "split": "DIVIDIR", "surrender": "RENDIRSE"}


def _confidence(gap: float) -> tuple[str, str]:
    if gap >= 0.02:
        return "alta", "La mejor acción supera a la segunda por más de 2 centésimas de apuesta."
    if gap >= 0.005:
        return "media", "Diferencia moderada entre las dos mejores acciones."
    return "baja", ("Las dos mejores acciones son casi equivalentes (diferencia < 0,5% de la apuesta): "
                    "elegir cualquiera apenas cambia el resultado esperado.")


def decide(rules: Rules, player_cards: list[int], upcard: int, composition: list[int] | None = None,
           true_count: float | None = None, hands_now: int = 1, is_split_hand: bool = False,
           split_from_aces: bool = False, legal: list[str] | None = None,
           precision: str = "auto", mode: str = "live") -> dict:
    """``composition``: cartas restantes NO vistas (10 valores), ya sin la mano y la carta visible.
    Si es None se usa el zapato completo menos las cartas visibles de esta mano."""
    if len(player_cards) < 2:
        raise ValueError("La mano del jugador necesita al menos 2 cartas")
    if composition is None:
        composition = remove_cards(full_deck_counts(rules.num_decks), list(player_cards) + [upcard])
        comp_source = "zapato completo menos las cartas visibles de esta mano"
    else:
        comp_source = "composición conocida (cartas vistas eliminadas)"
    if legal is None:
        legal = legal_actions_for(rules, player_cards, hands_now, is_split_hand, split_from_aces)
    if precision == "auto":
        precision = "exact" if rules.num_decks <= 2 else "fast"
    calc = make_calculator(rules, composition, upcard, precision)
    evs = calc.analyze(player_cards, legal, hands_now=hands_now, is_split_hand=is_split_hand)
    notes = []
    up = card_value(upcard)
    p_bj = calc.prob_dealer_blackjack()
    early = (rules.surrender == "early" and rules.dealer_peeks and up in (1, 10)
             and "surrender" in legal)
    if early:
        # La rendición temprana se decide ANTES del peek: se descuentan los BJ del crupier.
        for a in evs:
            if a.action != "surrender":
                a.ev = p_bj * -1 + (1 - p_bj) * a.ev
                a.p_win *= (1 - p_bj)
                a.p_push *= (1 - p_bj)
                a.p_loss = 1 - a.p_win - a.p_push
        evs.sort(key=lambda a: a.ev, reverse=True)
        notes.append(f"Rendición temprana: EV incluye P(BJ crupier)={p_bj:.4f}.")
    elif rules.dealer_peeks and up in (1, 10):
        notes.append("El crupier ya ha comprobado que no tiene blackjack (peek): EV condicionado.")
    elif not rules.dealer_peeks and up in (1, 10):
        notes.append("ENHC: el posible blackjack del crupier está incluido en los EV (pierdes dobles/divisiones).")
    best = evs[0]
    second = evs[1] if len(evs) > 1 else None
    gap = best.ev - second.ev if second else 1.0
    conf, conf_txt = _confidence(gap)
    basic = get_strategy(rules).action(player_cards, upcard, legal)
    dev = None
    counting_ok = rules.counting_applicable and mode == "live"
    if true_count is not None and counting_ok:
        d = find_deviation(player_cards, upcard, true_count, legal)
        if d and not (basic == "split" and d[1].kind == "hard"):
            dev = {"action": d[0], "index_play": d[1].name, "index": d[1].index,
                   "true_count": round(true_count, 2)}
    insurance = None
    if up == 1 and rules.insurance_allowed:
        ins_ev = calc.insurance_ev()
        insurance = {"ev_per_unit": round(ins_ev, 5), "take": ins_ev > 0,
                     "p_ten_hole": round(composition[9] / sum(composition), 5),
                     "hilo_index_says_take": (take_insurance(true_count) if (true_count is not None and counting_ok) else None)}
    total, soft = hand_total(player_cards)
    labels = [RANK_LABELS[c] for c in player_cards]
    why = [f"Mano {'-'.join(labels)} ({'blanda' if soft else 'dura'} {total}) contra {RANK_LABELS[upcard]}.",
           f"Mayor EV entre acciones legales: {ES[best.action]} ({best.ev:+.4f} unidades).",
           (f"Segunda opción: {ES[second.action]} ({second.ev:+.4f}); diferencia {gap:.4f}." if second else ""),
           f"Estrategia básica para estas reglas: {ES[basic]}."]
    if basic != best.action:
        why.append("La recomendación difiere de la estrategia básica por la composición concreta de cartas "
                   "(estrategia dependiente de la composición).")
    if dev and dev["action"] != basic:
        why.append(f"Desviación Hi-Lo {dev['index_play']}: con TC {dev['true_count']:+.1f} "
                   f"la tabla de índices indica {ES[dev['action']]}.")
    return {
        "player_cards": labels, "upcard": RANK_LABELS[upcard], "total": total, "soft": soft,
        "legal_actions": legal, "actions": [a.to_dict() for a in evs],
        "recommended": best.action, "recommended_ev": best.ev,
        "basic_strategy": basic, "hilo_deviation": dev, "insurance": insurance,
        "confidence": conf, "confidence_detail": conf_txt,
        "precision": precision, "composition_source": comp_source,
        "composition": dict(zip(["A", "2", "3", "4", "5", "6", "7", "8", "9", "10"], composition)),
        "dealer_blackjack_probability": p_bj,
        "notes": notes + ([a.note for a in evs if a.note and a.action == "split"][:1]),
        "justification": [w for w in why if w],
    }
