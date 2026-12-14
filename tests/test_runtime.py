"""Storage, alerts, risk, news, data handling, the scanner loop and the API."""
import json
import multiprocessing as mp
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from trading_bot.config import RiskConfig, Settings


# ── store ───────────────────────────────────────────────────────────────────
def _writer(path, start):
    from trading_bot.core.store import Store
    s = Store(path)
    for i in range(start, start + 100):
        s.upsert_trade({"signal_id": f"id{i}", "symbol": "EURUSD", "bias": "BUY",
                        "signal_time": f"2026-01-01T00:{i % 60:02d}:00", "status": "PENDING"})


def test_two_processes_writing_lose_nothing(tmp_path):
    """The JSON journal lost everything when both processes wrote at once."""
    path = tmp_path / "x.db"
    ctx = mp.get_context("spawn")
    ps = [ctx.Process(target=_writer, args=(path, k * 100)) for k in range(2)]
    [p.start() for p in ps]
    [p.join(60) for p in ps]
    from trading_bot.core.store import Store
    assert len(Store(path).trades()) == 200


def test_alert_dedup(tmp_store):
    assert tmp_store.add_alert("SIGNAL", "x", {}, dedup_key="SIGNAL:1") is not None
    assert tmp_store.add_alert("SIGNAL", "x", {}, dedup_key="SIGNAL:1") is None


# ── alerts ──────────────────────────────────────────────────────────────────
class FakeResp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body
        self.content = b"x"
        self.text = json.dumps(body)

    def json(self):
        return self._b


class FakeSession:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def post(self, url, json=None, timeout=None):
        self.calls.append(json)
        return self.answers.pop(0)


@pytest.fixture()
def tg(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "c")
    monkeypatch.setattr("time.sleep", lambda s: None)


def test_telegram_checks_the_answer(tg):
    from trading_bot.core.alert_system import send_telegram
    ok, err = send_telegram("hi", session=FakeSession([FakeResp(400, {"ok": False, "description": "bad"})]))
    assert not ok and "bad" in err


def test_telegram_retries_after_rate_limit(tg):
    from trading_bot.core.alert_system import send_telegram
    s = FakeSession([FakeResp(429, {"ok": False, "parameters": {"retry_after": 1}}), FakeResp(200, {"ok": True})])
    assert send_telegram("hi", session=s) == (True, None)
    assert s.calls[0]["parse_mode"] == "HTML"


def test_signal_text_escapes_html():
    from trading_bot.core.alert_system import signal_text
    sig = {"symbol": "EUR<USD", "bias": "BUY", "score": 80, "confidence": "HIGH", "entry": 1.1, "sl": 1.09,
           "tp": 1.13, "rr": 3.0, "sweep_kind": "Previous day low", "sweep_level": 1.095, "bos_level": 1.105,
           "expires_at": "2026-03-02T12:00:00+00:00", "session": "London", "signal_id": "abc"}
    txt = signal_text(sig, {"risk_amount": 100, "lots": 0.2, "note": ""}, [], "unknown")
    assert "EUR&lt;USD" in txt and "news calendar unavailable" in txt


# ── risk ────────────────────────────────────────────────────────────────────
def test_risk_rules():
    from trading_bot.core.risk import block_reason
    cfg = RiskConfig(max_open_trades=3, max_usd_majors_same_side=2, max_daily_loss_r=3)
    sig = {"symbol": "GBPUSD", "bias": "BUY"}
    opens = [{"symbol": "EURUSD", "bias": "BUY"}, {"symbol": "USDCHF", "bias": "SELL"}]
    assert block_reason(sig, opens, 0, 0, cfg) == "USD exposure cap"
    assert block_reason({"symbol": "EURUSD", "bias": "SELL"}, opens, 0, 0, cfg) == "symbol already has a trade"
    assert block_reason({"symbol": "US30", "bias": "BUY"}, opens, -3.0, 0, cfg) == "daily loss stop"
    assert block_reason({"symbol": "US30", "bias": "BUY"}, opens, 0, 0, cfg) is None


def test_position_size():
    from trading_bot.core.risk import position_size
    assert position_size("EURUSD", 1.1000, 1.0980, 10_000, 1, {})["lots"] == 0.5
    assert position_size("USDJPY", 150.00, 149.80, 10_000, 1, {"USDJPY": 150.0})["lots"] == 0.75
    assert position_size("XAUUSD", 2400, 2390, 10_000, 1, {})["lots"] == 0.1
    assert position_size("NAS100", 20000, 19950, 10_000, 1, {})["lots"] is None


# ── news ────────────────────────────────────────────────────────────────────
def test_news_feed(tmp_path):
    from trading_bot.core.news import NewsCalendar
    now = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)
    feed = [{"title": "CPI m/m", "country": "USD", "date": "2026-12-14T08:30:00-05:00", "impact": "High"},
            {"title": "Minor", "country": "USD", "date": "2026-12-14T08:30:00-05:00", "impact": "Low"}]
    cal = NewsCalendar(tmp_path / "c.json", tmp_path / "m.json", fetch=lambda: feed)
    assert cal.status(now) == "unknown"
    cal.refresh(now)
    assert cal.status(now) == "ok"
    near = cal.events_near("EURUSD", now + timedelta(minutes=20), 30)
    assert [e["event"] for e in near] == ["CPI m/m"]
    assert cal.events_near("EURJPY", now, 30) == []
    assert cal.events_near("XAUUSD", now, 30)       # gold reacts to USD news


# ── data ────────────────────────────────────────────────────────────────────
def test_yfinance_frame_layouts():
    from trading_bot.core.data_fetcher import _split_yf_frame
    idx = pd.date_range("2026-01-05", periods=3, freq="15min", tz="UTC")
    fields = ["Open", "High", "Low", "Close", "Volume"]
    a = pd.DataFrame(1.0, index=idx, columns=pd.MultiIndex.from_product([["EURUSD=X", "GC=F"], fields]))
    b = pd.DataFrame(1.0, index=idx, columns=pd.MultiIndex.from_product([fields, ["EURUSD=X", "GC=F"]]))
    for raw in (a, b):
        out = _split_yf_frame(raw, ["EURUSD=X", "GC=F"])
        assert set(out) == {"EURUSD=X", "GC=F"} and list(out["GC=F"].columns) == fields


def test_market_hours():
    from trading_bot.core.data_fetcher import market_open
    assert not market_open("EURUSD", pd.Timestamp("2026-12-12 12:00", tz="UTC"))   # Saturday
    assert market_open("BTCUSDT", pd.Timestamp("2026-12-12 12:00", tz="UTC"))
    assert market_open("EURUSD", pd.Timestamp("2026-12-14 12:00", tz="UTC"))


# ── scanner loop ────────────────────────────────────────────────────────────
class FakeData:
    """MarketData stand-in that reveals synthetic candles as the fake clock moves."""

    def __init__(self, m15, clock, mock=False):
        from trading_bot.core.timeframes import resample
        self.full, self.h1full, self.clock = m15, resample(m15, "1h"), clock
        self.source, self.errors, self.mock = ("mock" if mock else "csv"), {}, mock
        self.m15 = {"EURUSD": m15}

    def refresh(self):
        pass

    def bundle(self, sym):
        from trading_bot.core.strategy import Bundle
        from trading_bot.core.timeframes import closed_only
        now = self.clock()
        m = closed_only(self.full, now)
        m = m[m.index >= now - pd.Timedelta(days=30)]
        return Bundle.from_m15_h1(sym, m, closed_only(self.h1full, now), is_mock=self.mock)

    def latest_prices(self):
        return {}


def _run_monitor(m15, store, start, end, mock=False, trade_symbols=("EURUSD",)):
    from trading_bot.core.market_monitor import MarketMonitor

    class NoNews:
        def refresh(self, now): pass
        def events_near(self, *a): return []
        def status(self, now=None): return "ok"

    s = Settings()
    s = replace(s, runtime=replace(s.runtime, symbols=("EURUSD",), news_mode="off", models=("sweep_bos",),
                                   trade_symbols=trade_symbols))
    clock = {"now": start}
    mon = MarketMonitor(s, store=store, data=FakeData(m15, lambda: clock["now"], mock), news=NoNews(),
                        clock=lambda: clock["now"])
    while clock["now"] < end:
        clock["now"] += pd.Timedelta(minutes=15)
        mon.cycle()
    return mon


@pytest.fixture(scope="module")
def window(m15):
    from trading_bot.core.strategy import Bundle, run
    sigs = run(Bundle.from_m15("EURUSD", m15), Settings().strategy).signals
    t = pd.Timestamp(sigs[-1].signal_time)
    return t - pd.Timedelta(hours=6), t + pd.Timedelta(hours=2), sigs[-1]


def test_scanner_alerts_once_and_survives_restart(m15, tmp_store, window):
    start, end, sig = window
    _run_monitor(m15, tmp_store, start, end)
    signals = [a for a in tmp_store.alerts(500) if a["kind"] == "SIGNAL"]
    assert [a["payload"]["signal_id"] for a in signals] == [sig.signal_id]
    _run_monitor(m15, tmp_store, end - pd.Timedelta(hours=1), end)   # restart: nothing re-sent
    assert len([a for a in tmp_store.alerts(500) if a["kind"] == "SIGNAL"]) == 1


def test_mock_data_never_alerts(m15, tmp_store, window):
    start, end, _ = window
    _run_monitor(m15, tmp_store, start, end, mock=True)
    assert not [a for a in tmp_store.alerts(500) if a["kind"] == "SIGNAL"]


# ── API ─────────────────────────────────────────────────────────────────────
def test_api_endpoints(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from trading_bot.api import main
    from trading_bot.core.store import Store
    st = Store(tmp_path / "api.db")
    monkeypatch.setattr(main, "_store", st)
    st.upsert_trade({"signal_id": "w1", "symbol": "EURUSD", "bias": "BUY", "status": "WIN", "r_net": 2.9,
                     "rr": 3.0, "signal_time": "2026-03-02T08:00:00+00:00", "exit_time": "2026-03-02T12:00:00+00:00"})
    c = TestClient(main.app)
    assert c.get("/").status_code == 200
    perf = c.get("/performance")                       # only wins -> used to crash on infinity
    assert perf.status_code == 200 and perf.json()["wins"] == 1 and perf.json()["profit_factor"] is None
    assert c.get("/watchlist").json()["symbols"] == []
    assert c.get("/journal").json()["summary"]["wins"] == 1
    assert c.get("/status").json()["status"] == "idle"
    for path in ("/alerts", "/strategy-lab", "/forward-test", "/digital-twin", "/broker-drafts",
                 "/execution-control", "/execution-scorecards", "/scan-report", "/backtest"):
        assert c.get(path).status_code == 200, path


def test_unvalidated_symbol_is_watch_only(m15, tmp_store, window):
    """Signals on symbols without a validated edge are labelled WATCH, paper-tracked, and never use risk slots."""
    start, end, sig = window
    _run_monitor(m15, tmp_store, start, end, trade_symbols=("XAUUSD",))
    al = tmp_store.alerts(500)
    assert [a["kind"] for a in al if a["kind"] in ("SIGNAL", "WATCH")] == ["WATCH"]
    assert "WATCH ONLY" in [a for a in al if a["kind"] == "WATCH"][0]["text"]
    t = tmp_store.trades()[0]
    assert t["tier"] == "WATCH" and t["strategy"].startswith("WATCH")
    assert not [a for a in al if a["kind"] in ("FILLED", "WIN", "LOSS", "R1", "EXPIRED", "MISSED")]


def test_trade_signals_capped_per_day():
    from trading_bot.core.risk import block_reason
    cfg = RiskConfig(max_signals_per_day=2)
    assert block_reason({"symbol": "XAUUSD", "bias": "BUY"}, [], 0.0, 2, cfg) == "daily signal cap"
