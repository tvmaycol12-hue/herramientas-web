import base64
import time

import cv2
import pytest
from fastapi.testclient import TestClient

from blackjack_ai.api.app import create_app
from blackjack_ai.vision.recognizer import CardRecognizer, render_table
from blackjack_ai.vision.tracker import CardTracker


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(":memory:")) as c:
        yield c


def test_health(client):
    r = client.get("/api/health").json()
    assert r["status"] == "ok" and "hilo" in r["strategies"]


def test_presets_and_rules(client):
    p = client.get("/api/presets").json()
    assert "vegas_6d_s17" in p
    r = client.post("/api/rules/validate", json={"num_decks": 6}).json()
    assert 0 < r["house_edge"] < 0.01
    assert client.post("/api/rules/validate", json={"num_decks": 3}).status_code == 400
    t = client.post("/api/tables", json={"name": "Mi mesa", "rules": {"num_decks": 2}}).json()
    assert t["id"] >= 1 and client.get("/api/tables").json()[0]["name"] == "Mi mesa"


def test_strategy_grid(client):
    g = client.post("/api/strategy", json={"num_decks": 6}).json()
    assert g["grid"]["hard"]["16"][-2] == "Rh"


def test_decision_and_ev(client):
    r = client.post("/api/decision", json={"player_cards": ["10", "6"], "upcard": "10"}).json()
    assert r["recommended"] == "surrender" and len(r["actions"]) == 4
    r = client.post("/api/ev", json={"player_cards": ["A", "7"], "upcard": "9",
                                     "seen_cards": ["2", "3", "4"]}).json()
    assert r["recommended"] == "hit"
    assert client.post("/api/decision", json={"player_cards": ["10"], "upcard": "10"}).status_code == 400


def test_rng_endpoints(client):
    r = client.post("/api/rng/analyze", json={"num_decks": 8, "shuffle_method": "rng_per_round"}).json()
    assert r["shuffle_model"]["counting_applicable"] is False
    c = client.post("/api/rng/compare", json={"configs": [{"num_decks": 8}, {"num_decks": 1}]}).json()
    assert c[0]["house_edge"] <= c[1]["house_edge"]
    t = client.post("/api/rng/shuffle-test", json={"cards": ["5"] * 10, "num_decks": 6}).json()
    assert t["verdict"] == "INFORMACIÓN INSUFICIENTE"


def test_live_flow(client):
    sid = client.post("/api/live/sessions", json={"name": "Test", "rules": {"num_decks": 6}}).json()["id"]
    for card, role in [("10H", "player"), ("6S", "dealer_up"), ("6D", "player")]:
        assert client.post(f"/api/live/sessions/{sid}/cards", json={"card": card, "role": role}).status_code == 200
    client.post(f"/api/live/sessions/{sid}/cards", json={"role": "hole_hidden"})
    c = client.get(f"/api/live/sessions/{sid}/count").json()
    assert c["running_count"] == 1 and c["unknown_cards"] == 1
    rec = client.get(f"/api/live/sessions/{sid}/recommend").json()
    assert rec["recommended"] == "stand"
    assert client.get(f"/api/live/sessions/{sid}/opportunity").json()["classification"]
    assert "composition_ev" in client.get(f"/api/live/sessions/{sid}/advantage").json()
    client.post(f"/api/live/sessions/{sid}/undo")
    assert client.get(f"/api/live/sessions/{sid}/count").json()["unknown_cards"] == 0
    client.post(f"/api/live/sessions/{sid}/round/end", json={"result_units": 1})
    st = client.post(f"/api/live/sessions/{sid}/new-shoe").json()
    assert st["counter"]["running_count"] == 0
    assert len(client.get(f"/api/live/sessions/{sid}/events").json()) >= 5
    bad = client.post(f"/api/live/sessions/{sid}/cards", json={"card": "ZZ", "role": "player"})
    assert bad.status_code == 400


def test_live_session_restored_after_restart(tmp_path):
    db = str(tmp_path / "bj.sqlite3")
    with TestClient(create_app(db)) as c1:
        sid = c1.post("/api/live/sessions", json={"rules": {"num_decks": 2}}).json()["id"]
        c1.post(f"/api/live/sessions/{sid}/cards", json={"card": "2H", "role": "player"})
        c1.post(f"/api/live/sessions/{sid}/cards", json={"card": "3H", "role": "player"})
        c1.post(f"/api/live/sessions/{sid}/cards", json={"card": "KS", "role": "dealer_up"})
    # "reinicio": nueva app sobre la misma base de datos -> reconstruye el conteo desde los eventos
    with TestClient(create_app(db)) as c2:
        cnt = c2.get(f"/api/live/sessions/{sid}/count").json()
        assert cnt["running_count"] == 1 and cnt["cards_seen"] == 3


def test_opportunity_endpoint(client):
    r = client.post("/api/opportunity", json={"mode": "rng", "rules": {"shuffle_method": "rng_per_round"},
                                              "observed_hands": 20, "observed_net_units": 8}).json()
    assert r["classification"] == "DESFAVORABLE" and r["observed"]["compatible_with_model"]


def test_simulation_sync_and_reports(client):
    r = client.post("/api/simulations", json={"hands": 20_000, "seed": 3, "run_async": False}).json()
    sid = r["simulation_id"]
    assert r["summary"]["hands_played"] == 20_000
    j = client.get(f"/api/simulations/{sid}/report.json")
    assert j.status_code == 200 and j.json()["summary"]["hands_played"] == 20_000
    c = client.get(f"/api/simulations/{sid}/report.csv")
    assert c.status_code == 200 and "hands_played" in c.text
    p = client.get(f"/api/simulations/{sid}/report.pdf")
    assert p.status_code == 200 and p.content[:4] == b"%PDF"
    assert client.get("/api/reports").json()[0]["simulation_id"] == sid


def test_simulation_async_job(client):
    job = client.post("/api/simulations", json={"hands": 10_000, "seed": 1}).json()
    for _ in range(300):
        st = client.get(f"/api/jobs/{job['id']}").json()
        if st["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert st["status"] == "done", st
    assert client.get(f"/api/simulations/{st['simulation_id']}").json()["hands"] == 10_000


def test_simulation_validation(client):
    assert client.post("/api/simulations", json={"hands": 0}).status_code == 400
    assert client.post("/api/simulations", json={"strategy": "magic"}).status_code == 400
    assert client.post("/api/simulations", json={"bet_system": {"name": "x"}}).status_code == 400


def test_agent_endpoint(client):
    r = client.post("/api/agent/run", json={"rounds": 200, "strategy": "hilo", "keep_log_rounds": 3}).json()
    assert r["summary"]["rounds_played_total"] == 200 and len(r["history"]) == 3
    aid = r["id"]
    assert client.get(f"/api/agent/sessions/{aid}").status_code == 200
    assert client.get(f"/api/agent/sessions/{aid}/report.csv").status_code == 200


def test_stats_and_history(client):
    s = client.get("/api/stats").json()
    assert s["simulations"] >= 1
    h = client.get("/api/history").json()
    assert "simulations" in h and "live_sessions" in h
    assert client.get("/api/history/export.json").status_code == 200


def test_dashboard_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Blackjack AI" in r.text


# ------------------------------------------------------------------ visión
def test_vision_synthetic_accuracy():
    rec = CardRecognizer()
    cards = [(1, "S"), (10, "H"), (12, "D"), (7, "C"), (5, "H")]
    img, truth = render_table(cards, seed=4)
    dets = rec.detect(img)
    assert len(dets) == 5
    assert [(d.rank, d.suit) for d in dets] == [(t["rank"], t["suit"]) for t in truth]
    assert all(d.confidence > 0.5 for d in dets)


def test_vision_api_detect(client):
    img, _ = render_table([(13, "S"), (2, "D")], seed=1)
    ok, buf = cv2.imencode(".png", img)
    r = client.post("/api/vision/detect", files={"file": ("t.png", buf.tobytes(), "image/png")}).json()
    assert [d["label"] for d in r["detections"]] == ["KS", "2D"]


def test_vision_frame_registers_once(client):
    sid = client.post("/api/live/sessions", json={"rules": {"num_decks": 6}}).json()["id"]
    img, _ = render_table([(9, "S")], seed=2)
    ok, buf = cv2.imencode(".jpg", img)
    b64 = base64.b64encode(buf.tobytes()).decode()
    registered = []
    for _ in range(6):   # 6 fotogramas consecutivos de la misma carta
        r = client.post("/api/vision/frame", json={"image_base64": b64, "session_id": sid,
                                                   "register_cards": True, "role": "other"}).json()
        registered += r["registered"]
    assert registered == ["9S"]
    assert client.get(f"/api/live/sessions/{sid}/count").json()["cards_seen"] == 1


def test_tracker_dedup_and_duplicates():
    tr = CardTracker(min_frames=3, min_conf=0.6, num_decks=1)
    det = [{"label": "AS", "confidence": 0.9, "bbox": (10, 10, 50, 70)}]
    out = [tr.update(det)["confirmed"] for _ in range(5)]
    assert sum(len(o) for o in out) == 1
    # una segunda AS en otra posición con 1 baraja -> aviso de duplicado
    det2 = det + [{"label": "AS", "confidence": 0.9, "bbox": (300, 10, 50, 70)}]
    warns = []
    for _ in range(4):
        warns += tr.update(det2)["warnings"]
    assert warns
    low = CardTracker(min_frames=2, min_conf=0.95)
    r = [low.update([{"label": "2H", "confidence": 0.5, "bbox": (0, 0, 10, 10)}]) for _ in range(3)]
    assert not any(x["confirmed"] for x in r) and r[-1]["needs_review"]
