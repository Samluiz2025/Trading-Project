"""
store.py – one SQLite database for trades, alerts and engine state.

Replaces the JSON files that the scanner and the API rewrote concurrently
(which could wipe the journal). SQLite handles several processes safely:
WAL mode + a busy timeout, and every write is a transaction.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.getenv("TRADING_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DB_PATH = DATA_DIR / "engine.db"
LEGACY_JOURNAL = DATA_DIR / "legacy_trade_journal_v2.json"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id          TEXT PRIMARY KEY,
    symbol      TEXT NOT NULL,
    bias        TEXT,
    signal_time TEXT,
    status      TEXT NOT NULL,
    legacy      INTEGER NOT NULL DEFAULT 0,
    data        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trades_status ON trades(status);
CREATE INDEX IF NOT EXISTS trades_symbol ON trades(symbol);
CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,
    symbol      TEXT,
    dedup_key   TEXT UNIQUE,
    text        TEXT NOT NULL,
    payload     TEXT NOT NULL,
    sent        INTEGER NOT NULL DEFAULT 0,
    attempts    INTEGER NOT NULL DEFAULT 0,
    last_error  TEXT,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._retry(lambda: self._conn().executescript(_SCHEMA))
        self._import_legacy_once()

    @staticmethod
    def _retry(fn, attempts: int = 100):
        """Some SQLite operations (switching to WAL, creating tables) fail with 'database is
        locked' instead of waiting when two processes start at the same moment."""
        for i in range(attempts):
            try:
                return fn()
            except sqlite3.OperationalError as e:
                if "locked" not in str(e) and "busy" not in str(e) or i == attempts - 1:
                    raise
                time.sleep(0.05 + random.random() * 0.15)

    # ── connection handling ──────────────────────────────────────────────
    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=30000")

            def to_wal():
                if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                    conn.execute("PRAGMA journal_mode=WAL")
            self._retry(to_wal)
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        return conn

    @contextmanager
    def _tx(self):
        c = self._conn()
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except Exception:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise

    # ── trades ───────────────────────────────────────────────────────────
    def upsert_trade(self, trade: dict, legacy: bool = False) -> None:
        tid = trade.get("signal_id") or trade.get("id")
        now = _now()
        with self._tx() as c:
            c.execute(
                """INSERT INTO trades(id, symbol, bias, signal_time, status, legacy, data, created_at, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET status=excluded.status, data=excluded.data,
                                                 updated_at=excluded.updated_at""",
                (tid, trade["symbol"], trade.get("bias"), trade.get("signal_time"), trade["status"],
                 int(legacy), json.dumps(trade, default=str), now, now),
            )

    def has_trade(self, trade_id: str) -> bool:
        r = self._conn().execute("SELECT 1 FROM trades WHERE id=?", (trade_id,)).fetchone()
        return r is not None

    def trades(self, statuses: Optional[Iterable[str]] = None, include_legacy: bool = False,
               symbol: Optional[str] = None, limit: Optional[int] = None) -> list[dict]:
        q, args = "SELECT data, legacy FROM trades WHERE 1=1", []
        if statuses:
            st = list(statuses)
            q += f" AND status IN ({','.join('?' * len(st))})"
            args += st
        if not include_legacy:
            q += " AND legacy=0"
        if symbol:
            q += " AND symbol=?"
            args.append(symbol.upper())
        q += " ORDER BY signal_time"
        rows = self._conn().execute(q, args).fetchall()
        out = []
        for r in rows:
            d = json.loads(r["data"])
            d["legacy"] = bool(r["legacy"])
            out.append(d)
        return out[-limit:] if limit else out

    # ── alerts (outbox) ──────────────────────────────────────────────────
    def add_alert(self, kind: str, text: str, payload: dict, symbol: str | None = None,
                  dedup_key: str | None = None) -> Optional[int]:
        """Queue an alert. Returns its id, or None if an alert with this dedup_key already exists."""
        with self._tx() as c:
            try:
                cur = c.execute(
                    "INSERT INTO alerts(kind, symbol, dedup_key, text, payload, created_at) VALUES(?,?,?,?,?,?)",
                    (kind, symbol, dedup_key, text, json.dumps(payload, default=str), _now()),
                )
                return cur.lastrowid
            except sqlite3.IntegrityError:
                return None

    def unsent_alerts(self, max_attempts: int = 10) -> list[dict]:
        rows = self._conn().execute(
            "SELECT * FROM alerts WHERE sent=0 AND attempts<? ORDER BY id", (max_attempts,)).fetchall()
        return [dict(r) for r in rows]

    def mark_alert(self, alert_id: int, sent: bool, error: str | None = None) -> None:
        with self._tx() as c:
            c.execute("UPDATE alerts SET sent=?, attempts=attempts+1, last_error=? WHERE id=?",
                      (int(sent), error, alert_id))

    def alerts(self, limit: int = 50) -> list[dict]:
        rows = self._conn().execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d["payload"])
            out.append(d)
        return out[::-1]

    # ── key/value ────────────────────────────────────────────────────────
    def set(self, key: str, value: Any) -> None:
        with self._tx() as c:
            c.execute("INSERT INTO kv(key, value, updated_at) VALUES(?,?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                      (key, json.dumps(value, default=str), _now()))

    def get(self, key: str, default: Any = None) -> Any:
        r = self._conn().execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(r["value"]) if r else default

    # ── one-time import of the v2 JSON journal ───────────────────────────
    def _import_legacy_once(self) -> None:
        if self.get("legacy_imported") or not LEGACY_JOURNAL.exists() or self.path != DB_PATH:
            return
        try:
            entries = json.loads(LEGACY_JOURNAL.read_text())
        except Exception as e:  # never guess – just report
            logger.error("Could not read legacy journal %s: %s", LEGACY_JOURNAL, e)
            return
        n = 0
        for e in entries:
            ts = str(e.get("timestamp") or e.get("logged_at") or "")
            tid = "v2-" + hashlib.sha1(f"{e.get('symbol')}|{ts}|{e.get('bias')}".encode()).hexdigest()[:14]
            outcome = str(e.get("outcome") or e.get("result") or "OPEN").upper()
            self.upsert_trade({**e, "signal_id": tid, "signal_time": ts,
                               "status": outcome if outcome in ("WIN", "LOSS") else "LEGACY_OPEN"},
                              legacy=True)
            n += 1
        self.set("legacy_imported", {"count": n, "at": _now()})
        logger.info("Imported %d legacy v2 journal entries (kept separate from new stats)", n)
