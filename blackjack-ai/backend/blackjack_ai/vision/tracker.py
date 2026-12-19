"""Seguimiento entre fotogramas para NO registrar la misma carta varias veces.

Una detección se convierte en una carta confirmada solo cuando la misma
etiqueta aparece en la misma zona (IoU) durante ``min_frames`` fotogramas
consecutivos con confianza media >= ``min_conf``. Cada pista se emite una sola
vez. Las detecciones de baja confianza quedan como "pendientes de revisión"
para corrección manual.
"""
from __future__ import annotations

from dataclasses import dataclass, field


def iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = aw * ah + bw * bh - inter
    return inter / union if union else 0.0


@dataclass
class Track:
    id: int
    label: str | None
    bbox: tuple
    hits: int = 1
    misses: int = 0
    conf_sum: float = 0.0
    emitted: bool = False
    label_votes: dict = field(default_factory=dict)

    @property
    def mean_conf(self) -> float:
        return self.conf_sum / max(self.hits, 1)

    def best_label(self) -> str | None:
        if not self.label_votes:
            return self.label
        return max(self.label_votes, key=self.label_votes.get)


class CardTracker:
    def __init__(self, min_frames: int = 3, min_conf: float = 0.6, iou_threshold: float = 0.3,
                 max_misses: int = 5, num_decks: int = 6):
        self.min_frames = min_frames
        self.min_conf = min_conf
        self.iou_threshold = iou_threshold
        self.max_misses = max_misses
        self.num_decks = num_decks
        self.tracks: list[Track] = []
        self.next_id = 1
        self.round_labels: dict[str, int] = {}

    def new_round(self) -> None:
        self.tracks.clear()
        self.round_labels.clear()

    def update(self, detections: list[dict]) -> dict:
        """``detections``: [{label, confidence, bbox}]. Devuelve cartas nuevas confirmadas."""
        matched = set()
        for d in detections:
            best, best_iou = None, self.iou_threshold
            for t in self.tracks:
                if t.id in matched:
                    continue
                v = iou(t.bbox, d["bbox"])
                if v >= best_iou:
                    best, best_iou = t, v
            if best is None:
                best = Track(self.next_id, d.get("label"), tuple(d["bbox"]), hits=0)
                self.next_id += 1
                self.tracks.append(best)
            best.bbox = tuple(d["bbox"])
            best.hits += 1
            best.misses = 0
            best.conf_sum += float(d.get("confidence", 0))
            lab = d.get("label")
            if lab:
                best.label_votes[lab] = best.label_votes.get(lab, 0) + float(d.get("confidence", 0))
            matched.add(best.id)
        for t in self.tracks:
            if t.id not in matched:
                t.misses += 1
        self.tracks = [t for t in self.tracks if t.misses <= self.max_misses]
        confirmed, review, warnings = [], [], []
        for t in self.tracks:
            if t.emitted or t.hits < self.min_frames:
                continue
            lab = t.best_label()
            if lab and t.mean_conf >= self.min_conf:
                t.emitted = True
                self.round_labels[lab] = self.round_labels.get(lab, 0) + 1
                if self.round_labels[lab] > self.num_decks:
                    warnings.append(f"{lab} aparece más veces que barajas hay ({self.num_decks}): "
                                    "posible duplicado, revisar manualmente.")
                confirmed.append({"track_id": t.id, "label": lab, "confidence": round(t.mean_conf, 3)})
            else:
                review.append({"track_id": t.id, "label": lab, "confidence": round(t.mean_conf, 3)})
        return {"confirmed": confirmed, "needs_review": review, "warnings": warnings,
                "active_tracks": len(self.tracks)}
