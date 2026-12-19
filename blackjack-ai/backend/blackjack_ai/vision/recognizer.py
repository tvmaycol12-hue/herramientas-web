"""Reconocimiento de cartas (Vision Engine) — ESTADO: EXPERIMENTAL.

Pipeline clásico con OpenCV:
 1. Escala de grises + desenfoque + umbral (Otsu) para separar cartas claras del tapete.
 2. Contornos cuadriláteros con área y proporción de carta (~0,71).
 3. Corrección de perspectiva a 200x280 px.
 4. Recorte de la esquina superior izquierda (índice: rango + palo).
 5. Separación de rango y palo por componentes conectados y comparación con
    plantillas (correlación normalizada) -> (rango, palo, confianza).

Limitaciones honestas:
* Las plantillas por defecto se generan con la fuente DejaVu; funciona con
  imágenes limpias/sintéticas. Para barajas reales hay que crear plantillas a
  partir de recortes reales (``TemplateBank.from_directory``) o entrenar un
  detector (p.ej. YOLO) con un dataset etiquetado. Ver documentation/VISION.md.
* No resuelve cartas solapadas (abanicos de cartas en la mesa).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..engine.cards import RANK_LABELS, SUIT_SYMBOLS, SUITS

FONT_PATHS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/Library/Fonts/Arial Unicode.ttf", "C:/Windows/Fonts/arialbd.ttf"]
WARP_W, WARP_H = 200, 280
CORNER = (4, 4, 36, 92)     # x, y, w, h de la esquina con el índice en la carta normalizada
GLYPH = (32, 40)


def _font(size: int):
    from PIL import ImageFont
    for p in FONT_PATHS:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


# ----------------------------------------------------------------------------- render sintético
def render_card(rank: int, suit: str) -> np.ndarray:
    """Carta sintética 200x280 BGR con índice en las esquinas (para pruebas y datasets)."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (WARP_W, WARP_H), (250, 250, 250))
    d = ImageDraw.Draw(img)
    red = suit in ("H", "D")
    col = (200, 20, 20) if red else (10, 10, 10)
    lab = RANK_LABELS[rank]
    f_rank = _font(30 if len(lab) == 1 else 24)
    f_suit = _font(30)
    d.text((CORNER[0] + 3, CORNER[1] + 2), lab, font=f_rank, fill=col)
    d.text((CORNER[0] + 4, CORNER[1] + 44), SUIT_SYMBOLS[suit], font=f_suit, fill=col)
    big = _font(90)
    d.text((WARP_W // 2 - 30, WARP_H // 2 - 55), SUIT_SYMBOLS[suit], font=big, fill=col)
    rot = img.rotate(180)
    # índice inferior derecho (carta rotada) — se pega solo la esquina
    img.paste(rot.crop((0, 0, 50, 100)), (WARP_W - 50, WARP_H - 100))
    d.rectangle((0, 0, WARP_W - 1, WARP_H - 1), outline=(120, 120, 120), width=2)
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


def render_table(cards: list[tuple[int, str]], seed: int = 0, size=(1280, 720), noise: float = 6.0,
                 max_angle: float = 20.0) -> tuple[np.ndarray, list[dict]]:
    """Escena sintética: cartas sobre tapete verde con rotación y ruido. Devuelve (imagen, verdad)."""
    rng = np.random.default_rng(seed)
    W, H = size
    canvas = np.zeros((H, W, 3), np.uint8)
    canvas[:] = (40, 110, 30)
    truth = []
    cols = max(1, len(cards))
    for i, (rank, suit) in enumerate(cards):
        card = render_card(rank, suit)
        scale = rng.uniform(0.75, 0.95)
        cw, ch = int(WARP_W * scale), int(WARP_H * scale)
        card = cv2.resize(card, (cw, ch))
        cx = int((i + 0.5) * W / cols)
        cy = int(H / 2 + rng.uniform(-60, 60))
        ang = rng.uniform(-max_angle, max_angle)
        M = cv2.getRotationMatrix2D((cw / 2, ch / 2), ang, 1.0)
        cos, sin = abs(M[0, 0]), abs(M[0, 1])
        nw, nh = int(ch * sin + cw * cos), int(ch * cos + cw * sin)
        M[0, 2] += nw / 2 - cw / 2
        M[1, 2] += nh / 2 - ch / 2
        rotated = cv2.warpAffine(card, M, (nw, nh), borderValue=(0, 0, 0))
        mask = cv2.warpAffine(np.full((ch, cw), 255, np.uint8), M, (nw, nh))
        x0, y0 = cx - nw // 2, cy - nh // 2
        x0, y0 = max(0, min(W - nw, x0)), max(0, min(H - nh, y0))
        roi = canvas[y0:y0 + nh, x0:x0 + nw]
        roi[mask > 0] = rotated[mask > 0]
        truth.append({"rank": rank, "suit": suit, "center": (cx, cy), "bbox": (x0, y0, nw, nh)})
    if noise:
        canvas = np.clip(canvas.astype(np.float32) + rng.normal(0, noise, canvas.shape), 0, 255).astype(np.uint8)
    return canvas, truth


# ----------------------------------------------------------------------------- plantillas
def _norm_glyph(binary: np.ndarray) -> np.ndarray | None:
    ys, xs = np.nonzero(binary)
    if ys.size == 0:
        return None
    crop = binary[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return cv2.resize(crop, GLYPH, interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0


def _split_corner(corner_bgr: np.ndarray) -> tuple[np.ndarray | None, np.ndarray | None, bool]:
    """Separa el índice en (glifo rango, glifo palo, es_rojo)."""
    gray = cv2.cvtColor(corner_bgr, cv2.COLOR_BGR2GRAY)
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(th, 8)
    comps = [(stats[i], i) for i in range(1, n) if stats[i][cv2.CC_STAT_AREA] >= 12]
    if not comps:
        return None, None, False
    # El palo es el componente grande más bajo; el rango, lo que queda por encima.
    comps.sort(key=lambda c: c[0][cv2.CC_STAT_TOP])
    heights = [c[0][cv2.CC_STAT_TOP] + c[0][cv2.CC_STAT_HEIGHT] for c in comps]
    split_y = None
    # buscar el mayor hueco vertical entre componentes
    gaps = []
    for k in range(1, len(comps)):
        prev_bottom = max(heights[:k])
        gaps.append((comps[k][0][cv2.CC_STAT_TOP] - prev_bottom, k))
    if gaps:
        g, k = max(gaps)
        split_y = comps[k][0][cv2.CC_STAT_TOP]
    if split_y is None:
        return _norm_glyph(th), None, False
    rank_mask = np.zeros_like(th)
    suit_mask = np.zeros_like(th)
    for st, i in comps:
        (rank_mask if st[cv2.CC_STAT_TOP] < split_y else suit_mask)[lab == i] = 255
    hsv = cv2.cvtColor(corner_bgr, cv2.COLOR_BGR2HSV)
    ink = th > 0
    red = False
    if ink.any():
        h, s = hsv[..., 0][ink], hsv[..., 1][ink]
        red = float(np.mean(((h < 12) | (h > 168)) & (s > 80))) > 0.3
    return _norm_glyph(rank_mask), _norm_glyph(suit_mask), red


class TemplateBank:
    def __init__(self):
        self.ranks: dict[int, list[np.ndarray]] = {}
        self.suits: dict[str, list[np.ndarray]] = {}

    def add_card_image(self, card: np.ndarray, rank: int, suit: str, augment: bool = True) -> None:
        """Añade los glifos de una carta normalizada (200x280). Con ``augment`` se añaden
        variantes reescaladas y desenfocadas para tolerar cámaras/perspectivas reales."""
        variants = [card]
        if augment:
            for f in (0.55, 0.7, 0.85):
                small = cv2.resize(card, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
                variants.append(cv2.resize(small, (WARP_W, WARP_H), interpolation=cv2.INTER_LINEAR))
            variants.append(cv2.GaussianBlur(card, (5, 5), 1.2))
        x, y, w, h = CORNER
        for v in variants:
            rg, sg, _ = _split_corner(v[y:y + h, x:x + w])
            if rg is not None:
                self.ranks.setdefault(rank, []).append(rg)
            if sg is not None:
                self.suits.setdefault(suit, []).append(sg)

    @classmethod
    def synthetic(cls) -> "TemplateBank":
        bank = cls()
        for suit in SUITS:
            for rank in range(1, 14):
                bank.add_card_image(render_card(rank, suit), rank, suit)
        return bank

    @classmethod
    def from_directory(cls, path: str | Path) -> "TemplateBank":
        """Plantillas reales: ``<path>/<rango>_<palo>.png`` con la carta normalizada 200x280."""
        bank = cls()
        for f in Path(path).glob("*.png"):
            try:
                rk, su = f.stem.split("_")[:2]
                from ..engine.cards import parse_rank
                rank = parse_rank(rk)
            except Exception:
                continue
            card = cv2.resize(cv2.imread(str(f)), (WARP_W, WARP_H))
            bank.add_card_image(card, rank, su.upper())
        return bank

    @staticmethod
    def _score(g: np.ndarray, tpl: np.ndarray) -> float:
        a = g - g.mean()
        b = tpl - tpl.mean()
        den = float(np.sqrt((a * a).sum() * (b * b).sum()))
        return float((a * b).sum() / den) if den > 0 else 0.0

    def match(self, glyph, table: dict, allowed=None) -> tuple:
        best, best_s, second = None, -1.0, -1.0
        for key, tpls in table.items():
            if allowed is not None and key not in allowed:
                continue
            s = max(self._score(glyph, t) for t in tpls)
            if s > best_s:
                best, best_s, second = key, s, best_s
            elif s > second:
                second = s
        return best, best_s, second


@dataclass
class Detection:
    rank: int | None
    suit: str | None
    confidence: float
    quad: list[list[int]]
    bbox: tuple[int, int, int, int]

    @property
    def label(self) -> str | None:
        if self.rank is None or self.suit is None:
            return None
        return RANK_LABELS[self.rank] + self.suit

    def to_dict(self) -> dict:
        return {"rank": self.rank, "suit": self.suit, "label": self.label,
                "confidence": round(self.confidence, 3), "quad": self.quad, "bbox": list(self.bbox)}


def _order_quad(pts: np.ndarray) -> np.ndarray:
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(1)
    d = np.diff(pts, axis=1).ravel()
    tl, br = pts[np.argmin(s)], pts[np.argmax(s)]
    tr, bl = pts[np.argmin(d)], pts[np.argmax(d)]
    quad = np.array([tl, tr, br, bl], np.float32)
    # si la carta está "tumbada", rotar el orden para que el lado corto sea el superior
    w = np.linalg.norm(tr - tl)
    h = np.linalg.norm(bl - tl)
    if w > h:
        quad = np.array([tr, br, bl, tl], np.float32)
    return quad


class CardRecognizer:
    def __init__(self, bank: TemplateBank | None = None, min_area_frac: float = 0.004,
                 max_area_frac: float = 0.5):
        self.bank = bank or TemplateBank.synthetic()
        self.min_area_frac = min_area_frac
        self.max_area_frac = max_area_frac

    def find_cards(self, img: np.ndarray) -> list[np.ndarray]:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        area_img = img.shape[0] * img.shape[1]
        quads = []
        for c in contours:
            a = cv2.contourArea(c)
            if not self.min_area_frac * area_img <= a <= self.max_area_frac * area_img:
                continue
            peri = cv2.arcLength(c, True)
            approx = cv2.approxPolyDP(c, 0.02 * peri, True)
            if len(approx) != 4:
                rect = cv2.minAreaRect(c)
                approx = cv2.boxPoints(rect).reshape(-1, 1, 2)
                if a / max(rect[1][0] * rect[1][1], 1) < 0.85:
                    continue
            q = _order_quad(approx)
            w = np.linalg.norm(q[1] - q[0])
            h = np.linalg.norm(q[3] - q[0])
            ratio = min(w, h) / max(w, h)
            if 0.55 <= ratio <= 0.85:
                quads.append(q)
        return quads

    def read_card(self, img: np.ndarray, quad: np.ndarray) -> tuple[int | None, str | None, float]:
        dst = np.array([[0, 0], [WARP_W - 1, 0], [WARP_W - 1, WARP_H - 1], [0, WARP_H - 1]], np.float32)
        M = cv2.getPerspectiveTransform(quad, dst)
        warped = cv2.warpPerspective(img, M, (WARP_W, WARP_H))
        best = (None, None, 0.0)
        # probar las dos orientaciones (índice arriba-izquierda o carta girada 180º)
        for k in (0, 2):
            w = np.rot90(warped, k).copy() if k else warped
            x, y, cw, ch = CORNER
            rg, sg, red = _split_corner(w[y:y + ch, x:x + cw])
            if rg is None or sg is None:
                continue
            allowed_suits = {"H", "D"} if red else {"S", "C"}
            r, rs, r2 = self.bank.match(rg, self.bank.ranks)
            s, ss, s2 = self.bank.match(sg, self.bank.suits, allowed_suits)
            if r is None or s is None:
                continue
            # confianza: correlación media penalizada por la ambigüedad con la 2ª opción
            margin = max(0.0, min(rs - max(r2, 0), ss - max(s2, 0)))
            conf = max(0.0, min(1.0, 0.5 * (rs + ss) * (0.6 + 0.4 * min(1.0, margin * 5))))
            if conf > best[2]:
                best = (r, s, conf)
        return best

    def detect(self, img: np.ndarray, min_conf: float = 0.0) -> list[Detection]:
        out = []
        for q in self.find_cards(img):
            r, s, conf = self.read_card(img, q)
            x, y, w, h = cv2.boundingRect(q.astype(np.int32))
            d = Detection(r, s, conf, q.astype(int).tolist(), (int(x), int(y), int(w), int(h)))
            if conf >= min_conf:
                out.append(d)
        out.sort(key=lambda d: d.bbox[0])
        return out


def decode_image(data: bytes) -> np.ndarray:
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("No se pudo decodificar la imagen")
    h, w = img.shape[:2]
    if max(h, w) > 1600:
        f = 1600 / max(h, w)
        img = cv2.resize(img, (int(w * f), int(h * f)))
    return img
