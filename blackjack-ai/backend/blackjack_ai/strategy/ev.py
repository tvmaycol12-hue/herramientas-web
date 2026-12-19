"""Calculador de valor esperado por análisis combinatorio (combinatorial analysis).

Calcula, para una mano concreta, carta visible del crupier y composición
CONOCIDA del zapato restante, el EV y las probabilidades de ganar/empatar/
perder de cada acción: STAND, HIT, DOUBLE, SPLIT, SURRENDER (+ seguro).

Dos modos:

* ``full_removal=True`` (exacto): cada carta robada (por el jugador o el
  crupier) se elimina de la composición. Es un cálculo dependiente de la
  composición completo para HIT/STAND/DOUBLE.
* ``full_removal=True, dealer_removal=False`` (rápido): las cartas que roba
  el jugador se eliminan exactamente; el crupier roba con las probabilidades
  de la composición al empezar su turno.
* ``full_removal=False`` (primer orden): las probabilidades se fijan con la
  composición recibida (ya sin las cartas visibles) y no cambian al robar.
  Es mucho más rápido y se usa para generar tablas de estrategia básica y la
  ventaja de la casa analítica.

Aproximaciones documentadas:

1. La carta oculta del crupier se condiciona a "no blackjack" (si hay peek)
   en la distribución final del crupier, pero no se descuenta de las cartas
   que roba el jugador (práctica estándar en calculadoras CA; el error es del
   orden de 1e-4).
2. SPLIT: cada mano dividida se evalúa de forma independiente (se ignora la
   interacción de cartas entre manos hermanas) y las re-divisiones usan una
   recursión E_k = Σ p_c·V(par,c) + p_par·max(V(par,par), 2·E_{k-1}).

Representación: composición = tupla de 10 enteros (A,2,...,9,10).
Distribución del crupier = vector [17,18,19,20,21,bust,BJ].
Resultado de acción = (ev, p_win, p_push, p_loss).
"""
from __future__ import annotations

from dataclasses import dataclass

from ..engine.cards import card_value
from ..engine.rules import Rules

Outcome = tuple[float, float, float, float]   # ev, win, push, loss
BUST, BJ = 5, 6


def _best_total(hard: int, ace: bool) -> int:
    return hard + 10 if ace and hard + 10 <= 21 else hard


def _is_soft(hard: int, ace: bool) -> bool:
    return ace and hard + 10 <= 21


@dataclass
class ActionEV:
    action: str
    ev: float
    p_win: float
    p_push: float
    p_loss: float
    std: float
    note: str = ""

    def to_dict(self) -> dict:
        return {"action": self.action, "ev": round(self.ev, 6), "p_win": round(self.p_win, 6),
                "p_push": round(self.p_push, 6), "p_loss": round(self.p_loss, 6),
                "std": round(self.std, 4), "note": self.note}


class EVCalculator:
    def __init__(self, rules: Rules, counts: list[int] | tuple[int, ...], upcard: int,
                 full_removal: bool = True, condition_no_bj: bool | None = None,
                 dealer_removal: bool = True):
        """``counts``: composición restante SIN la mano del jugador ni la carta visible.
        ``upcard``: valor 1..10 de la carta visible del crupier."""
        self.rules = rules
        self.counts0 = tuple(int(c) for c in counts)
        if len(self.counts0) != 10 or min(self.counts0) < 0:
            raise ValueError("La composición debe tener 10 valores no negativos")
        if sum(self.counts0) < 10:
            raise ValueError("Quedan demasiado pocas cartas para calcular")
        self.up = card_value(upcard)
        self.full = full_removal
        # dealer_removal=False: el crupier roba con las probabilidades fijadas al
        # inicio de su turno (mucho más rápido; error ~1e-4 con 6+ barajas).
        self.dealer_removal = full_removal and dealer_removal
        self.peek = rules.dealer_peeks if condition_no_bj is None else condition_no_bj
        self._dealer_cache: dict = {}
        self._dist_cache: dict = {}
        self._hit_cache: dict = {}
        self._stand_cache: dict = {}
        # Composición mutable + clave entera empaquetada (rápida de hashear).
        self._c = list(self.counts0)
        self._n = sum(self._c)
        self._k = sum(c * (256 ** i) for i, c in enumerate(self._c))
        self._w = [256 ** i for i in range(10)]

    # ------------------------------------------------------------ composición
    def _take(self, v: int) -> None:
        if self.full:
            self._c[v - 1] -= 1
            self._n -= 1
            self._k -= self._w[v - 1]

    def _put(self, v: int) -> None:
        if self.full:
            self._c[v - 1] += 1
            self._n += 1
            self._k += self._w[v - 1]

    def _ckey(self) -> int:
        return self._k if self.full else 0

    # ------------------------------------------------------------ crupier
    def _dealer_rec(self, hard: int, ace: bool) -> tuple:
        key = self._ckey() * 64 + hard * 2 + ace
        hit = self._dealer_cache.get(key)
        if hit is not None:
            return hit
        best = _best_total(hard, ace)
        if best > 21:
            res = (0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
        elif best >= 17 and not (best == 17 and _is_soft(hard, ace) and self.rules.dealer_hits_soft_17):
            r = [0.0] * 7
            r[best - 17] = 1.0
            res = tuple(r)
        else:
            n = self._n
            c = self._c
            a0 = a1 = a2 = a3 = a4 = a5 = 0.0
            for v in range(1, 11):
                cnt = c[v - 1]
                if not cnt:
                    continue
                p = cnt / n
                if self.dealer_removal:
                    self._take(v)
                    sub = self._dealer_rec(hard + v, ace or v == 1)
                    self._put(v)
                else:
                    sub = self._dealer_rec(hard + v, ace or v == 1)
                a0 += p * sub[0]; a1 += p * sub[1]; a2 += p * sub[2]
                a3 += p * sub[3]; a4 += p * sub[4]; a5 += p * sub[5]
            res = (a0, a1, a2, a3, a4, a5, 0.0)
        self._dealer_cache[key] = res
        return res

    def dealer_distribution(self) -> tuple:
        """Distribución final del crupier dada la composición ACTUAL (sin la carta visible)."""
        key = self._ckey()
        cached = self._dist_cache.get(key)
        if cached is not None:
            return cached
        n = self._n
        acc = [0.0] * 7
        denom = 0.0
        for v in range(1, 11):
            cnt = self._c[v - 1]
            if not cnt:
                continue
            p = cnt / n
            if self.up + v == 11 and (self.up == 1 or v == 1):   # BJ en dos cartas
                if self.peek:
                    continue
                acc[BJ] += p
                denom += p
                continue
            denom += p
            if self.dealer_removal:
                self._take(v)
                sub = self._dealer_rec(self.up + v, self.up == 1 or v == 1)
                self._put(v)
            else:
                sub = self._dealer_rec(self.up + v, self.up == 1 or v == 1)
            for i in range(6):
                acc[i] += p * sub[i]
        res = tuple(a / denom for a in acc)
        self._dist_cache[key] = res
        return res

    def prob_dealer_blackjack(self) -> float:
        counts = self.counts0
        n = sum(counts)
        if self.up == 1:
            return counts[9] / n
        if self.up == 10:
            return counts[0] / n
        return 0.0

    # ------------------------------------------------------------ jugador
    def _stand(self, hard: int, ace: bool) -> Outcome:
        total = _best_total(hard, ace)
        if total > 21:
            return (-1.0, 0.0, 0.0, 1.0)
        key = self._ckey() * 32 + total
        c = self._stand_cache.get(key)
        if c is not None:
            return c
        d = self.dealer_distribution()
        win = d[BUST]
        push = 0.0
        loss = d[BJ]
        for i in range(5):
            dt = 17 + i
            if dt < total:
                win += d[i]
            elif dt == total:
                push += d[i]
            else:
                loss += d[i]
        res = (win - loss, win, push, loss)
        self._stand_cache[key] = res
        return res

    def _hit(self, hard: int, ace: bool) -> Outcome:
        """EV de pedir y luego jugar de forma óptima (hit/stand)."""
        key = self._ckey() * 64 + hard * 2 + ace
        cached = self._hit_cache.get(key)
        if cached is not None:
            return cached
        n = self._n
        ev = w = pu = lo = 0.0
        for v in range(1, 11):
            cnt = self._c[v - 1]
            if not cnt:
                continue
            p = cnt / n
            nh, na = hard + v, ace or v == 1
            if nh > 21:
                ev -= p
                lo += p
                continue
            self._take(v)
            s = self._stand(nh, na)
            if _best_total(nh, na) < 21:
                h = self._hit(nh, na)
                if h[0] > s[0]:
                    s = h
            self._put(v)
            ev += p * s[0]
            w += p * s[1]
            pu += p * s[2]
            lo += p * s[3]
        res = (ev, w, pu, lo)
        self._hit_cache[key] = res
        return res

    def _double(self, hard: int, ace: bool) -> Outcome:
        n = self._n
        ev = w = pu = lo = 0.0
        for v in range(1, 11):
            cnt = self._c[v - 1]
            if not cnt:
                continue
            p = cnt / n
            self._take(v)
            s = self._stand(hard + v, ace or v == 1)
            self._put(v)
            ev += p * 2 * s[0]
            w += p * s[1]
            pu += p * s[2]
            lo += p * s[3]
        return (ev, w, pu, lo)

    # ------------------------------------------------------------ división
    def _post_split_value(self, pv: int, c: int) -> Outcome:
        """Valor de una mano dividida que empieza con (pv, c) jugada óptimamente."""
        hard, ace = pv + c, pv == 1 or c == 1
        if pv == 1 and not self.rules.hit_split_aces:
            return self._stand(hard, ace)
        best = self._stand(hard, ace)
        if _best_total(hard, ace) < 21:
            h = self._hit(hard, ace)
            if h[0] > best[0]:
                best = h
            if self.rules.double_after_split and self.rules.can_double_total(_best_total(hard, ace)):
                d = self._double(hard, ace)
                if d[0] > best[0]:
                    best = d
        return best

    def _split_hand(self, pv: int, k: int) -> Outcome:
        n = self._n
        ev = w = pu = lo = 0.0
        for v in range(1, 11):
            cnt = self._c[v - 1]
            if not cnt:
                continue
            p = cnt / n
            self._take(v)
            val = self._post_split_value(pv, v)
            if v == pv and k > 0:
                rs = self._split_hand(pv, k - 1)
                if 2 * rs[0] > val[0]:
                    val = (2 * rs[0], rs[1], rs[2], rs[3])
            self._put(v)
            ev += p * val[0]
            w += p * val[1]
            pu += p * val[2]
            lo += p * val[3]
        return (ev, w, pu, lo)

    def split_ev(self, pair_value: int, hands_now: int = 1) -> Outcome:
        pv = card_value(pair_value)
        resplits = self.rules.max_split_hands - hands_now - 1
        if pv == 1 and not self.rules.resplit_aces:
            resplits = 0
        resplits = max(0, min(resplits, 3))
        e = self._split_hand(pv, resplits)
        return (2 * e[0], e[1], e[2], e[3])

    # ------------------------------------------------------------ API pública
    def analyze(self, player_cards: list[int], legal: list[str] | None = None,
                hands_now: int = 1, is_split_hand: bool = False) -> list[ActionEV]:
        """Analiza todas las acciones (filtrando por ``legal`` si se da)."""
        vals = [card_value(c) for c in player_cards]
        hard = sum(vals)
        ace = 1 in vals
        total = _best_total(hard, ace)
        out: list[ActionEV] = []

        def add(name: str, o: Outcome, mult: float = 1.0, note: str = "") -> None:
            ev, w, pu, lo = o
            var = (mult ** 2) * (w + lo) - ev ** 2
            out.append(ActionEV(name, ev, w, pu, lo, max(var, 0.0) ** 0.5, note))

        want = set(legal) if legal is not None else {"stand", "hit", "double", "split", "surrender"}
        if "stand" in want:
            add("stand", self._stand(hard, ace))
        if "hit" in want and total < 21:
            add("hit", self._hit(hard, ace))
        if "double" in want and len(vals) == 2 and total < 21:
            add("double", self._double(hard, ace), 2.0)
        if "split" in want and len(vals) == 2 and vals[0] == vals[1]:
            note = "aprox.: manos independientes; re-división recursiva"
            add("split", self.split_ev(vals[0], hands_now), 2.0, note)
        if "surrender" in want:
            out.append(ActionEV("surrender", -0.5, 0.0, 0.0, 1.0, 0.0, "pierde la mitad de la apuesta"))
        out.sort(key=lambda a: a.ev, reverse=True)
        return out

    def insurance_ev(self) -> float:
        """EV por unidad apostada al seguro (paga 2:1). Solo con As visible."""
        if self.up != 1:
            return float("nan")
        p10 = self.counts0[9] / sum(self.counts0)
        return 2 * p10 - (1 - p10)


PRECISIONS = {
    "exact": dict(full_removal=True, dealer_removal=True),
    "fast": dict(full_removal=True, dealer_removal=False),
    "first_order": dict(full_removal=False, dealer_removal=False),
}


def make_calculator(rules: Rules, counts, upcard: int, precision: str = "fast",
                    condition_no_bj: bool | None = None) -> EVCalculator:
    if precision not in PRECISIONS:
        raise ValueError(f"precision debe ser una de {list(PRECISIONS)}")
    return EVCalculator(rules, counts, upcard, condition_no_bj=condition_no_bj, **PRECISIONS[precision])


def remove_cards(counts: list[int], values: list[int]) -> list[int]:
    out = list(counts)
    for v in values:
        idx = card_value(v) - 1
        if out[idx] <= 0:
            raise ValueError("La carta indicada no puede estar en la composición restante")
        out[idx] -= 1
    return out
