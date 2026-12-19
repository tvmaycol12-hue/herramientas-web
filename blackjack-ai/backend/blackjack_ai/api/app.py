"""API REST de Blackjack AI (FastAPI).

Arranque: ``uvicorn blackjack_ai.api.app:create_app --factory --host 0.0.0.0 --port 8000``

Documentación interactiva: /docs (Swagger) y /redoc. Resumen en
documentation/API.md. El dashboard móvil se sirve en "/".

Límites de integración: la API solo trabaja con su propio simulador y con datos
introducidos manualmente o capturados en entornos autorizados. No se conecta a
casinos ni automatiza apuestas reales.
"""
from __future__ import annotations

import base64
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..agent.autonomous import AgentSession
from ..analytics import reports
from ..bankroll.betting import SYSTEMS, make_bet_system
from ..engine.cards import parse_rank, Card
from ..engine.rules import PRESETS, Rules
from ..live_analyzer.session import LiveSession
from ..opportunity_detector.detector import classify
from ..rng_analyzer import analyzer as rng
from ..simulation.engine import SimulationConfig, run_simulation
from ..storage.db import Store
from ..strategy.basic import get_strategy
from ..strategy.decision import decide
from ..strategy.policies import POLICIES

MOBILE_DIR = Path(__file__).resolve().parents[3] / "mobile"


# --------------------------------------------------------------------------- modelos
class RulesIn(BaseModel):
    num_decks: int = 6
    dealer_hits_soft_17: bool = False
    double_after_split: bool = True
    double_on: str = "any"
    max_split_hands: int = 4
    resplit_aces: bool = False
    hit_split_aces: bool = False
    split_by_value: bool = True
    surrender: str = "late"
    blackjack_payout: float = 1.5
    dealer_peeks: bool = True
    insurance_allowed: bool = True
    shuffle_method: str = "shoe"
    penetration: float = 0.75
    burn_cards: int = 1
    name: str = "Mesa personalizada"

    def to_rules(self) -> Rules:
        return Rules.from_dict(self.model_dump())


class DecisionIn(BaseModel):
    rules: RulesIn = Field(default_factory=RulesIn)
    player_cards: list[str] = Field(..., examples=[["10", "6"]])
    upcard: str = Field(..., examples=["10"])
    composition: list[int] | None = Field(None, description="10 valores A..10 de cartas NO vistas restantes")
    seen_cards: list[str] | None = Field(None, description="Cartas vistas previamente en el zapato (excluye la mano)")
    true_count: float | None = None
    mode: str = "live"
    precision: str = "auto"
    hands_now: int = 1
    is_split_hand: bool = False


class TableIn(BaseModel):
    name: str = "Mesa"
    mode: str = "live"
    rules: RulesIn = Field(default_factory=RulesIn)


class SimIn(BaseModel):
    name: str = "Simulación"
    rules: RulesIn = Field(default_factory=RulesIn)
    mode: str = "live"
    strategy: str = "basic"
    bet_system: dict = Field(default_factory=lambda: {"name": "flat", "units": 1})
    hands: int = 100_000
    seed: int = 12345
    bankroll: float = 10_000
    unit: float = 10
    table_min: float = 0
    table_max: float | None = None
    stop_loss: float | None = None
    ror_horizon: int = 10_000
    run_async: bool = True


class CompareIn(BaseModel):
    base: SimIn
    strategies: list[str] = Field(default_factory=lambda: ["basic", "hilo", "mimic_dealer", "never_bust"])


class AgentIn(BaseModel):
    rules: RulesIn = Field(default_factory=RulesIn)
    strategy: str = "basic"
    bet_system: dict = Field(default_factory=lambda: {"name": "flat", "units": 1})
    rounds: int = 1000
    seed: int | None = 1
    bankroll: float = 1000
    unit: float = 10
    stop_loss: float | None = None
    keep_log_rounds: int = 50


class LiveIn(BaseModel):
    name: str = "Mesa en vivo"
    rules: RulesIn = Field(default_factory=RulesIn)
    tracked_from_start: bool = True


class CardIn(BaseModel):
    card: str | None = None
    role: str = "player"
    hand_index: int = 0


class RoundEndIn(BaseModel):
    result_units: float | None = None


class OpportunityIn(BaseModel):
    rules: RulesIn = Field(default_factory=RulesIn)
    mode: str = "live"
    composition: list[int] | None = None
    true_count: float | None = None
    cards_seen: int = 0
    tracked_from_start: bool = True
    rules_verified: bool = True
    observed_hands: int | None = None
    observed_net_units: float | None = None


class RngCompareIn(BaseModel):
    configs: list[RulesIn]


class ShuffleTestIn(BaseModel):
    cards: list[str]
    num_decks: int = 6
    suits: list[str] | None = None


class VisionIn(BaseModel):
    image_base64: str
    session_id: int | None = None
    register_cards: bool = False
    role: str = "other"


# --------------------------------------------------------------------------- app
def create_app(db_path: str | None = None) -> FastAPI:
    app = FastAPI(title="Blackjack AI API", version=__version__,
                  description="Motor matemático de Blackjack: decisiones por EV, conteo Hi-Lo, "
                              "simulación Monte Carlo, agente autónomo, detector de oportunidades. "
                              "Sin conexión a casinos ni apuestas reales.")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    store = Store(db_path or os.environ.get("BJAI_DB"))
    app.state.store = store
    jobs: dict[str, dict] = {}
    live: dict[int, LiveSession] = {}
    trackers: dict[int, Any] = {}
    pool = ThreadPoolExecutor(max_workers=2)
    lock = threading.Lock()
    recognizer_holder: dict = {}

    def err(e: Exception, code: int = 400):
        raise HTTPException(status_code=code, detail=str(e))

    # ------------------------------------------------------------------- estado
    @app.get("/api/health", tags=["estado"])
    def health():
        try:
            import cv2  # noqa
            vision = "opencv " + cv2.__version__
        except Exception:  # pragma: no cover
            vision = "no disponible"
        return {"status": "ok", "version": __version__, "cpus": os.cpu_count(),
                "modules": {"engine": "ok", "decision_engine": "ok", "rng_analyzer": "ok",
                            "live_analyzer": "ok", "hilo": "ok", "opportunity_detector": "ok",
                            "simulation": "ok", "agent": "ok", "bankroll": "ok", "storage": "sqlite",
                            "vision": f"experimental ({vision})"},
                "strategies": {k: v.description for k, v in POLICIES.items()},
                "bet_systems": {k: v.description for k, v in SYSTEMS.items()},
                "safety": "Solo simulación propia y datos manuales/autorizados. Sin apuestas reales."}

    @app.get("/api/presets", tags=["mesa"])
    def presets():
        return {k: {**r.to_dict(), "description": r.describe()} for k, r in PRESETS.items()}

    @app.post("/api/rules/validate", tags=["mesa"])
    def validate_rules(rules: RulesIn):
        try:
            r = rules.to_rules()
        except Exception as e:
            err(e)
        return {"rules": r.to_dict(), "description": r.describe(), "house_edge": rng.house_edge(r),
                "counting_applicable": r.counting_applicable}

    @app.post("/api/tables", tags=["mesa"])
    def save_table(t: TableIn):
        try:
            r = t.rules.to_rules()
        except Exception as e:
            err(e)
        id_ = store.save_table(t.name, t.mode, r.to_dict())
        return {"id": id_, "house_edge": rng.house_edge(r)}

    @app.get("/api/tables", tags=["mesa"])
    def list_tables():
        return store.list_tables()

    @app.post("/api/strategy", tags=["decisión"])
    def strategy(rules: RulesIn):
        try:
            t = get_strategy(rules.to_rules())
        except Exception as e:
            err(e)
        return t.to_dict()

    # ------------------------------------------------------------------- decisión
    def _decision(d: DecisionIn) -> dict:
        r = d.rules.to_rules()
        pc = [parse_rank(c) for c in d.player_cards]
        up = parse_rank(d.upcard)
        comp = d.composition
        if comp is None and d.seen_cards:
            from ..engine.cards import full_deck_counts
            from ..strategy.ev import remove_cards
            comp = remove_cards(full_deck_counts(r.num_decks),
                                [parse_rank(c) for c in d.seen_cards] + pc + [up])
        return decide(r, pc, up, composition=comp, true_count=d.true_count, hands_now=d.hands_now,
                      is_split_hand=d.is_split_hand, precision=d.precision, mode=d.mode)

    @app.post("/api/decision", tags=["decisión"])
    def decision(d: DecisionIn):
        try:
            res = _decision(d)
        except Exception as e:
            err(e)
        store.save_decision(d.mode, d.model_dump(), res)
        return res

    @app.post("/api/ev", tags=["decisión"])
    def ev(d: DecisionIn):
        try:
            res = _decision(d)
        except Exception as e:
            err(e)
        return {"actions": res["actions"], "recommended": res["recommended"], "precision": res["precision"]}

    # ------------------------------------------------------------------- RNG
    @app.post("/api/rng/analyze", tags=["rng"])
    def rng_analyze(rules: RulesIn):
        try:
            return rng.analyze(rules.to_rules())
        except Exception as e:
            err(e)

    @app.post("/api/rng/compare", tags=["rng"])
    def rng_compare(body: RngCompareIn):
        try:
            return rng.compare([c.to_rules() for c in body.configs])
        except Exception as e:
            err(e)

    @app.post("/api/rng/shuffle-test", tags=["rng"])
    def rng_shuffle(body: ShuffleTestIn):
        try:
            return rng.shuffle_evidence(body.cards, body.num_decks, body.suits)
        except Exception as e:
            err(e)

    # ------------------------------------------------------------------- en vivo
    def _live(sid: int) -> LiveSession:
        s = live.get(sid)
        if s is None:
            rows = [x for x in store.list_live_sessions() if x["id"] == sid]
            if not rows:
                raise HTTPException(404, "Sesión en vivo no encontrada")
            s = LiveSession(Rules.from_dict(rows[0]["rules"]), rows[0]["name"])
            _replay(s, store.live_events(sid))
            live[sid] = s
        return s

    def _replay(s: LiveSession, events: list[dict]) -> None:
        """Reconstruye una sesión desde los eventos guardados (memoria persistente)."""
        for e in events:
            t, d = e["type"], e["data"]
            if t == "new_shoe":
                s.new_shoe()
            elif t == "start_round":
                s.start_round()
            elif t == "end_round":
                s.end_round(d.get("result_units"))
            elif t == "split":
                s.split_hand(d.get("hand_index", 0))
            elif t == "card":
                s.register(d.get("card"), d["role"], d.get("hand_index", 0))

    def _persist(sid: int, s: LiveSession, ev: dict) -> None:
        store.add_live_event(sid, ev)
        store.update_live_state(sid, s.state())

    @app.post("/api/live/sessions", tags=["live"])
    def live_create(body: LiveIn):
        try:
            r = body.rules.to_rules()
        except Exception as e:
            err(e)
        sid = store.create_live_session(body.name, r.to_dict())
        s = LiveSession(r, body.name, body.tracked_from_start)
        live[sid] = s
        store.update_live_state(sid, s.state())
        return {"id": sid, "state": s.state()}

    @app.get("/api/live/sessions", tags=["live"])
    def live_list():
        return store.list_live_sessions()

    @app.get("/api/live/sessions/{sid}", tags=["live"])
    def live_get(sid: int):
        return _live(sid).state()

    @app.post("/api/live/sessions/{sid}/cards", tags=["live"])
    def live_card(sid: int, body: CardIn):
        s = _live(sid)
        with lock:
            try:
                n0 = len(s.events)
                s.register(body.card, body.role, body.hand_index)
            except Exception as e:
                err(e)
            for ev in s.events[n0:]:
                _persist(sid, s, ev)
        return s.state()

    @app.post("/api/live/sessions/{sid}/undo", tags=["live"])
    def live_undo(sid: int):
        s = _live(sid)
        with lock:
            try:
                s.undo_last()
            except Exception as e:
                err(e)
            store.delete_last_live_event(sid, "card")
            store.update_live_state(sid, s.state())
        return s.state()

    @app.post("/api/live/sessions/{sid}/new-shoe", tags=["live"])
    def live_new_shoe(sid: int):
        s = _live(sid)
        with lock:
            n0 = len(s.events)
            s.new_shoe()
            for ev in s.events[n0:]:
                _persist(sid, s, ev)
        return s.state()

    @app.post("/api/live/sessions/{sid}/round/start", tags=["live"])
    def live_round_start(sid: int):
        s = _live(sid)
        with lock:
            n0 = len(s.events)
            s.start_round()
            for ev in s.events[n0:]:
                _persist(sid, s, ev)
        return s.state()

    @app.post("/api/live/sessions/{sid}/round/end", tags=["live"])
    def live_round_end(sid: int, body: RoundEndIn):
        s = _live(sid)
        with lock:
            n0 = len(s.events)
            s.end_round(body.result_units)
            for ev in s.events[n0:]:
                _persist(sid, s, ev)
        return s.state()

    @app.post("/api/live/sessions/{sid}/split", tags=["live"])
    def live_split(sid: int, hand_index: int = 0):
        s = _live(sid)
        with lock:
            n0 = len(s.events)
            try:
                s.split_hand(hand_index)
            except Exception as e:
                err(e)
            for ev in s.events[n0:]:
                _persist(sid, s, ev)
        return s.state()

    @app.get("/api/live/sessions/{sid}/count", tags=["live"])
    def live_count(sid: int):
        return _live(sid).counter.snapshot()

    @app.get("/api/live/sessions/{sid}/recommend", tags=["live"])
    def live_recommend(sid: int, hand_index: int = 0, precision: str = "auto"):
        try:
            return _live(sid).recommend(hand_index, precision)
        except HTTPException:
            raise
        except Exception as e:
            err(e)

    @app.get("/api/live/sessions/{sid}/advantage", tags=["live"])
    def live_advantage(sid: int):
        return _live(sid).advantage()

    @app.get("/api/live/sessions/{sid}/opportunity", tags=["live"])
    def live_opportunity(sid: int):
        s = _live(sid)
        snap = s.counter
        return classify(s.rules, "live", composition=snap.known_remaining_composition(),
                        true_count=snap.true_count, cards_seen=snap.cards_seen,
                        tracked_from_start=s.tracked_from_start)

    @app.get("/api/live/sessions/{sid}/events", tags=["live"])
    def live_events(sid: int):
        return store.live_events(sid)

    # ------------------------------------------------------------------- oportunidades
    @app.post("/api/opportunity", tags=["oportunidades"])
    def opportunity(body: OpportunityIn):
        try:
            return classify(body.rules.to_rules(), body.mode, body.composition, body.true_count,
                            body.cards_seen, body.tracked_from_start, body.rules_verified,
                            observed_hands=body.observed_hands, observed_net_units=body.observed_net_units)
        except Exception as e:
            err(e)

    # ------------------------------------------------------------------- simulaciones
    def _sim_cfg(b: SimIn) -> SimulationConfig:
        cfg = SimulationConfig(rules=b.rules.to_rules(), mode=b.mode, strategy=b.strategy,
                               bet_system=b.bet_system, hands=b.hands, seed=b.seed, bankroll=b.bankroll,
                               unit=b.unit, table_min=b.table_min, table_max=b.table_max or 1e12,
                               stop_loss=b.stop_loss, ror_horizon=b.ror_horizon)
        cfg.validate()
        make_bet_system(b.bet_system)
        if b.strategy not in POLICIES:
            raise ValueError(f"Estrategia desconocida: {b.strategy}")
        return cfg

    def _run_job(job_id: str, name: str, cfg: SimulationConfig) -> None:
        job = jobs[job_id]
        try:
            job["status"] = "running"
            res = run_simulation(cfg, progress=lambda p: job.update(progress=round(p, 3)))
            sid = store.save_simulation(name, res)
            job.update(status="done", progress=1.0, simulation_id=sid, finished=time.time())
        except Exception as e:  # pragma: no cover
            job.update(status="error", error=str(e))

    @app.post("/api/simulations", tags=["simulación"])
    def simulate(b: SimIn):
        try:
            cfg = _sim_cfg(b)
        except Exception as e:
            err(e)
        if not b.run_async:
            res = run_simulation(cfg)
            sid = store.save_simulation(b.name, res)
            return {"simulation_id": sid, "summary": res}
        job_id = uuid.uuid4().hex[:12]
        jobs[job_id] = {"id": job_id, "status": "queued", "progress": 0.0, "name": b.name,
                        "created": time.time(), "hands": b.hands}
        pool.submit(_run_job, job_id, b.name, cfg)
        return jobs[job_id]

    @app.post("/api/simulations/compare", tags=["simulación"])
    def simulate_compare(body: CompareIn):
        out = []
        for st in body.strategies:
            b = body.base.model_copy(update={"strategy": st, "name": f"{body.base.name} [{st}]"})
            try:
                cfg = _sim_cfg(b)
            except Exception as e:
                err(e)
            job_id = uuid.uuid4().hex[:12]
            jobs[job_id] = {"id": job_id, "status": "queued", "progress": 0.0, "name": b.name,
                            "created": time.time(), "hands": b.hands}
            pool.submit(_run_job, job_id, b.name, cfg)
            out.append(jobs[job_id])
        return out

    @app.get("/api/jobs/{job_id}", tags=["simulación"])
    def job(job_id: str):
        if job_id not in jobs:
            raise HTTPException(404, "Trabajo no encontrado")
        return jobs[job_id]

    @app.get("/api/jobs", tags=["simulación"])
    def job_list():
        return sorted(jobs.values(), key=lambda j: j["created"], reverse=True)

    @app.get("/api/simulations", tags=["simulación"])
    def sim_list(limit: int = 100):
        return store.list_simulations(limit)

    @app.get("/api/simulations/{sid}", tags=["simulación"])
    def sim_get(sid: int):
        s = store.get_simulation(sid)
        if not s:
            raise HTTPException(404, "Simulación no encontrada")
        return s

    @app.get("/api/simulations/{sid}/report.{fmt}", tags=["informes"])
    def sim_report(sid: int, fmt: str):
        s = store.get_simulation(sid)
        if not s:
            raise HTTPException(404, "Simulación no encontrada")
        fn = f"simulacion_{sid}"
        if fmt == "json":
            return Response(reports.simulation_json(s), media_type="application/json",
                            headers={"Content-Disposition": f'attachment; filename="{fn}.json"'})
        if fmt == "csv":
            return Response(reports.simulation_csv(s), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{fn}.csv"'})
        if fmt == "pdf":
            return Response(reports.simulation_pdf(s), media_type="application/pdf",
                            headers={"Content-Disposition": f'attachment; filename="{fn}.pdf"'})
        raise HTTPException(400, "Formato admitido: json, csv, pdf")

    # ------------------------------------------------------------------- agente
    @app.post("/api/agent/run", tags=["agente"])
    def agent_run(b: AgentIn):
        if b.strategy == "ev" and b.rounds > 2000:
            err(ValueError("La estrategia 'ev' admite como máximo 2.000 rondas por llamada"))
        if not 1 <= b.rounds <= 200_000:
            err(ValueError("rounds debe estar entre 1 y 200.000"))
        try:
            a = AgentSession(b.rules.to_rules(), b.strategy, make_bet_system(b.bet_system), b.seed,
                             b.bankroll, b.unit, b.stop_loss, b.keep_log_rounds)
            summary = a.play(b.rounds, time_budget_s=120)
        except Exception as e:
            err(e)
        aid = store.save_agent_session(b.model_dump(), summary, a.history)
        return {"id": aid, "summary": summary, "history": a.history}

    @app.get("/api/agent/sessions", tags=["agente"])
    def agent_list():
        return store.list_agent_sessions()

    @app.get("/api/agent/sessions/{aid}", tags=["agente"])
    def agent_get(aid: int):
        a = store.get_agent_session(aid)
        if not a:
            raise HTTPException(404, "Sesión de agente no encontrada")
        return a

    @app.get("/api/agent/sessions/{aid}/report.{fmt}", tags=["informes"])
    def agent_report(aid: int, fmt: str):
        a = store.get_agent_session(aid)
        if not a:
            raise HTTPException(404, "Sesión de agente no encontrada")
        if fmt == "json":
            return Response(reports.simulation_json(a), media_type="application/json",
                            headers={"Content-Disposition": f'attachment; filename="agente_{aid}.json"'})
        if fmt == "csv":
            rows = [{k: v for k, v in h.items() if k != "decisions"} for h in a["history"]]
            return Response(reports.rows_csv(rows), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="agente_{aid}.csv"'})
        raise HTTPException(400, "Formato admitido: json, csv")

    # ------------------------------------------------------------------- estadísticas / historial
    @app.get("/api/stats", tags=["historial"])
    def stats():
        return store.stats()

    @app.get("/api/history", tags=["historial"])
    def history(limit: int = 50):
        return {"simulations": store.list_simulations(limit),
                "agent_sessions": [{"id": a["id"], "created": a["created"], "strategy": a["config"].get("strategy"),
                                    "rounds": a["summary"].get("rounds_played_total"),
                                    "net_units": a["summary"].get("net_units")}
                                   for a in store.list_agent_sessions(limit)],
                "live_sessions": [{"id": s["id"], "created": s["created"], "name": s["name"],
                                   "rounds": s["state"].get("rounds"),
                                   "counter": s["state"].get("counter")} for s in store.list_live_sessions()],
                "tables": store.list_tables(),
                "decisions": store.list_decisions(limit)}

    @app.get("/api/history/export.{fmt}", tags=["informes"])
    def history_export(fmt: str):
        data = {"simulations": store.list_simulations(10_000), "tables": store.list_tables(),
                "decisions": store.list_decisions(10_000)}
        if fmt == "json":
            return Response(reports.simulation_json(data), media_type="application/json",
                            headers={"Content-Disposition": 'attachment; filename="historial.json"'})
        if fmt == "csv":
            return Response(reports.rows_csv(data["simulations"]), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": 'attachment; filename="simulaciones.csv"'})
        raise HTTPException(400, "Formato admitido: json, csv")

    @app.get("/api/reports", tags=["informes"])
    def report_index():
        sims = store.list_simulations(200)
        return [{"simulation_id": s["id"], "name": s["name"], "hands": s["hands"],
                 "json": f"/api/simulations/{s['id']}/report.json",
                 "csv": f"/api/simulations/{s['id']}/report.csv",
                 "pdf": f"/api/simulations/{s['id']}/report.pdf"} for s in sims]

    # ------------------------------------------------------------------- visión
    def _recognizer():
        if "r" not in recognizer_holder:
            from ..vision.recognizer import CardRecognizer, TemplateBank
            tpl_dir = Path(__file__).resolve().parents[3] / "datasets" / "card_templates"
            bank = TemplateBank.from_directory(tpl_dir) if any(tpl_dir.glob("*.png")) else None
            recognizer_holder["r"] = CardRecognizer(bank)
        return recognizer_holder["r"]

    def _detect_bytes(data: bytes) -> list[dict]:
        from ..vision.recognizer import decode_image
        img = decode_image(data)
        return [d.to_dict() for d in _recognizer().detect(img)]

    @app.post("/api/vision/detect", tags=["visión"])
    async def vision_detect(file: UploadFile = File(...)):
        try:
            dets = _detect_bytes(await file.read())
        except Exception as e:
            err(e)
        return {"detections": dets, "status": "experimental",
                "note": "Verifica cada carta y corrige manualmente antes de registrarla."}

    @app.post("/api/vision/frame", tags=["visión"])
    def vision_frame(body: VisionIn):
        """Procesa un fotograma; el tracker evita registrar la misma carta varias veces."""
        from ..vision.tracker import CardTracker
        try:
            raw = body.image_base64.split(",", 1)[-1]
            dets = _detect_bytes(base64.b64decode(raw))
        except Exception as e:
            err(e)
        key = body.session_id or 0
        nd = _live(body.session_id).rules.num_decks if body.session_id else 8
        tr = trackers.setdefault(key, CardTracker(num_decks=nd))
        upd = tr.update(dets)
        registered = []
        if body.register_cards and body.session_id:
            s = _live(body.session_id)
            for c in upd["confirmed"]:
                try:
                    n0 = len(s.events)
                    s.register(c["label"], body.role)
                    for ev in s.events[n0:]:
                        _persist(body.session_id, s, ev)
                    registered.append(c["label"])
                except Exception as e:
                    upd["warnings"].append(f"{c['label']}: {e}")
        return {"detections": dets, **upd, "registered": registered}

    @app.post("/api/vision/new-round", tags=["visión"])
    def vision_new_round(session_id: int | None = None):
        tr = trackers.get(session_id or 0)
        if tr:
            tr.new_round()
        return {"ok": True}

    # ------------------------------------------------------------------- dashboard
    if MOBILE_DIR.exists():
        app.mount("/static", StaticFiles(directory=MOBILE_DIR), name="static")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(MOBILE_DIR / "index.html")

        @app.get("/manifest.webmanifest", include_in_schema=False)
        def manifest():
            return FileResponse(MOBILE_DIR / "manifest.webmanifest", media_type="application/manifest+json")

        @app.get("/sw.js", include_in_schema=False)
        def sw():
            return FileResponse(MOBILE_DIR / "sw.js", media_type="application/javascript")

    @app.exception_handler(ValueError)
    async def value_error(_, exc: ValueError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    return app

