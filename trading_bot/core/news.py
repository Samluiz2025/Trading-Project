"""
news.py – high-impact economic calendar for the news filter.

Sources (merged):
  1. Forex Factory weekly feed (free JSON, refreshed every 6h, cached to disk)
  2. data/economic_calendar.json – your own list, for anything the feed misses:
       [{"time": "2027-01-08T13:30:00Z", "currency": "USD", "event": "NFP", "impact": "high"}]

If no calendar data is available the filter reports `unknown` (alerts say so)
instead of silently pretending there is no news.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from .instrument_universe import symbol_currencies
from .store import DATA_DIR

logger = logging.getLogger(__name__)

FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
CACHE_FILE = DATA_DIR / "news_cache.json"
MANUAL_FILE = DATA_DIR / "economic_calendar.json"
REFRESH = timedelta(hours=6)
MAX_CACHE_AGE = timedelta(days=8)


def parse_ff(items: list[dict]) -> list[dict]:
    out = []
    for it in items or []:
        if str(it.get("impact", "")).lower() != "high":
            continue
        try:
            t = datetime.fromisoformat(str(it["date"]).replace("Z", "+00:00")).astimezone(timezone.utc)
        except Exception:
            continue
        out.append({"time": t.isoformat(), "currency": str(it.get("country", "")).upper(),
                    "event": it.get("title", ""), "impact": "high"})
    return out


class NewsCalendar:
    def __init__(self, cache_file: Path = CACHE_FILE, manual_file: Path = MANUAL_FILE, fetch=None):
        self.cache_file, self.manual_file = cache_file, manual_file
        self._fetch = fetch or self._http_get
        self._events: list[dict] = []
        self._fetched_at: Optional[datetime] = None
        self._load_cache()

    @staticmethod
    def _http_get() -> list[dict]:
        import requests
        r = requests.get(FF_URL, timeout=10, headers={"User-Agent": "trading-bot/3"})
        r.raise_for_status()
        return r.json()

    def _load_cache(self):
        try:
            data = json.loads(self.cache_file.read_text())
            self._events = data.get("events", [])
            self._fetched_at = datetime.fromisoformat(data["fetched_at"])
        except Exception:
            pass

    def refresh(self, now: Optional[datetime] = None) -> None:
        now = now or datetime.now(timezone.utc)
        if self._fetched_at and now - self._fetched_at < REFRESH:
            return
        try:
            events = parse_ff(self._fetch())
            # keep last week's cached events too, so Monday morning still knows Friday's NFP
            seen = {(e["time"], e["currency"], e["event"]) for e in events}
            events += [e for e in self._events if (e["time"], e["currency"], e["event"]) not in seen
                       and datetime.fromisoformat(e["time"]) > now - timedelta(days=3)]
            self._events, self._fetched_at = events, now
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"fetched_at": now.isoformat(), "events": events}, indent=1))
            tmp.replace(self.cache_file)
        except Exception as e:
            logger.warning("News calendar refresh failed: %s", e)

    def _manual(self) -> list[dict]:
        try:
            raw = json.loads(self.manual_file.read_text())
        except Exception:
            return []
        out = []
        for e in raw:
            try:
                t = datetime.fromisoformat(str(e["time"]).replace("Z", "+00:00")).astimezone(timezone.utc)
                out.append({"time": t.isoformat(), "currency": str(e["currency"]).upper(),
                            "event": e.get("event", "event"), "impact": "high"})
            except Exception:
                continue
        return out

    def status(self, now: Optional[datetime] = None) -> str:
        now = now or datetime.now(timezone.utc)
        if self._fetched_at and now - self._fetched_at < MAX_CACHE_AGE:
            return "ok"
        return "ok" if self._manual() else "unknown"

    def events_near(self, symbol: str, when: datetime, window_minutes: int) -> list[dict]:
        ccys = set(symbol_currencies(symbol)) | ({"USD"} if symbol.upper().startswith("XAU") else set())
        w = timedelta(minutes=window_minutes)
        out = []
        for e in self._events + self._manual():
            t = datetime.fromisoformat(e["time"])
            if e["currency"] in ccys and abs(t - when) <= w:
                out.append({**e, "minutes_from_now": round((t - when).total_seconds() / 60)})
        return sorted(out, key=lambda e: e["time"])

    def upcoming(self, symbol: str, now: Optional[datetime] = None, hours: int = 48) -> list[dict]:
        now = now or datetime.now(timezone.utc)
        ccys = set(symbol_currencies(symbol))
        out = [e for e in self._events + self._manual()
               if e["currency"] in ccys and now - timedelta(hours=1) <= datetime.fromisoformat(e["time"]) <= now + timedelta(hours=hours)]
        return sorted(out, key=lambda e: e["time"])
