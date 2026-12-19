"""Persistencia local en SQLite (sin servidor, un solo fichero).

Tablas: tables (configuraciones de mesa), simulations, agent_sessions,
live_sessions, live_events, decisions.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path

DEFAULT_DB = Path(os.environ.get("BJAI_DB", Path(__file__).resolve().parents[3] / "datasets" / "blackjack_ai.sqlite3"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS tables (
  id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, name TEXT, mode TEXT, rules TEXT);
CREATE TABLE IF NOT EXISTS simulations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, name TEXT, config TEXT, summary TEXT,
  hands INTEGER, ev REAL, strategy TEXT, mode TEXT);
CREATE TABLE IF NOT EXISTS agent_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, config TEXT, summary TEXT, history TEXT);
CREATE TABLE IF NOT EXISTS live_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, name TEXT, rules TEXT, state TEXT);
CREATE TABLE IF NOT EXISTS live_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, t REAL, type TEXT, shoe_id INTEGER,
  data TEXT, running_count INTEGER, true_count REAL);
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, mode TEXT, request TEXT, result TEXT);
"""


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = str(path or DEFAULT_DB)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def _all(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    # -------------------------------------------------------------- mesas
    def save_table(self, name: str, mode: str, rules: dict) -> int:
        return self._exec("INSERT INTO tables (created,name,mode,rules) VALUES (?,?,?,?)",
                          (time.time(), name, mode, json.dumps(rules))).lastrowid

    def list_tables(self) -> list[dict]:
        rows = self._all("SELECT * FROM tables ORDER BY id DESC")
        for r in rows:
            r["rules"] = json.loads(r["rules"])
        return rows

    def get_table(self, id_: int) -> dict | None:
        rows = self._all("SELECT * FROM tables WHERE id=?", (id_,))
        if not rows:
            return None
        rows[0]["rules"] = json.loads(rows[0]["rules"])
        return rows[0]

    # -------------------------------------------------------------- simulaciones
    def save_simulation(self, name: str, summary: dict) -> int:
        cfg = summary.get("config", {})
        return self._exec(
            "INSERT INTO simulations (created,name,config,summary,hands,ev,strategy,mode) VALUES (?,?,?,?,?,?,?,?)",
            (time.time(), name, json.dumps(cfg), json.dumps(summary), summary.get("hands_played", 0),
             summary.get("ev_units_per_round", 0.0), cfg.get("strategy"), cfg.get("mode"))).lastrowid

    def list_simulations(self, limit: int = 100) -> list[dict]:
        return self._all("SELECT id,created,name,hands,ev,strategy,mode FROM simulations ORDER BY id DESC LIMIT ?",
                         (limit,))

    def get_simulation(self, id_: int) -> dict | None:
        rows = self._all("SELECT * FROM simulations WHERE id=?", (id_,))
        if not rows:
            return None
        r = rows[0]
        r["config"] = json.loads(r["config"])
        r["summary"] = json.loads(r["summary"])
        return r

    # -------------------------------------------------------------- agente
    def save_agent_session(self, config: dict, summary: dict, history: list) -> int:
        return self._exec("INSERT INTO agent_sessions (created,config,summary,history) VALUES (?,?,?,?)",
                          (time.time(), json.dumps(config), json.dumps(summary), json.dumps(history))).lastrowid

    def list_agent_sessions(self, limit: int = 100) -> list[dict]:
        rows = self._all("SELECT id,created,config,summary FROM agent_sessions ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            r["config"] = json.loads(r["config"])
            r["summary"] = json.loads(r["summary"])
        return rows

    def get_agent_session(self, id_: int) -> dict | None:
        rows = self._all("SELECT * FROM agent_sessions WHERE id=?", (id_,))
        if not rows:
            return None
        r = rows[0]
        for k in ("config", "summary", "history"):
            r[k] = json.loads(r[k])
        return r

    # -------------------------------------------------------------- en vivo
    def create_live_session(self, name: str, rules: dict) -> int:
        return self._exec("INSERT INTO live_sessions (created,name,rules,state) VALUES (?,?,?,?)",
                          (time.time(), name, json.dumps(rules), "{}")).lastrowid

    def update_live_state(self, id_: int, state: dict) -> None:
        self._exec("UPDATE live_sessions SET state=? WHERE id=?", (json.dumps(state), id_))

    def add_live_event(self, session_id: int, e: dict) -> None:
        self._exec("INSERT INTO live_events (session_id,t,type,shoe_id,data,running_count,true_count) "
                   "VALUES (?,?,?,?,?,?,?)",
                   (session_id, e["t"], e["type"], e["shoe_id"], json.dumps(e["data"]),
                    e["running_count"], e["true_count"]))

    def delete_last_live_event(self, session_id: int, type_: str = "card") -> None:
        self._exec("DELETE FROM live_events WHERE id = (SELECT MAX(id) FROM live_events WHERE session_id=? AND type=?)",
                   (session_id, type_))

    def list_live_sessions(self) -> list[dict]:
        rows = self._all("SELECT id,created,name,rules,state FROM live_sessions ORDER BY id DESC")
        for r in rows:
            r["rules"] = json.loads(r["rules"])
            r["state"] = json.loads(r["state"])
        return rows

    def live_events(self, session_id: int) -> list[dict]:
        rows = self._all("SELECT * FROM live_events WHERE session_id=? ORDER BY id", (session_id,))
        for r in rows:
            r["data"] = json.loads(r["data"])
        return rows

    # -------------------------------------------------------------- decisiones
    def save_decision(self, mode: str, request: dict, result: dict) -> int:
        return self._exec("INSERT INTO decisions (created,mode,request,result) VALUES (?,?,?,?)",
                          (time.time(), mode, json.dumps(request), json.dumps(result))).lastrowid

    def list_decisions(self, limit: int = 100) -> list[dict]:
        rows = self._all("SELECT * FROM decisions ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            r["request"] = json.loads(r["request"])
            r["result"] = json.loads(r["result"])
        return rows

    def stats(self) -> dict:
        def one(sql):
            return self._all(sql)[0]["n"]
        return {"tables": one("SELECT COUNT(*) n FROM tables"),
                "simulations": one("SELECT COUNT(*) n FROM simulations"),
                "simulated_hands": one("SELECT COALESCE(SUM(hands),0) n FROM simulations"),
                "agent_sessions": one("SELECT COUNT(*) n FROM agent_sessions"),
                "live_sessions": one("SELECT COUNT(*) n FROM live_sessions"),
                "live_events": one("SELECT COUNT(*) n FROM live_events"),
                "decisions": one("SELECT COUNT(*) n FROM decisions")}
