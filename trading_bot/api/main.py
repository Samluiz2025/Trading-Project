"""
main.py – dashboard API (READ-ONLY).

The API never sends alerts and never writes trades: the scanner (run_bot.py)
is the only process that does. The dashboard shows the scanner's latest
snapshot from the database, so page loads are instant and cost no API calls.

Run:  python -m uvicorn trading_bot.api.main:app --port 8000
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from trading_bot.config import Settings
from trading_bot.core import dashboard, strategy
from trading_bot.core.data_fetcher import MarketData
from trading_bot.core.instrument_universe import APPROVED_SYMBOLS, normalize_instrument_symbol
from trading_bot.core.lifecycle import OPEN_STATES, outcome_label
from trading_bot.core.news import NewsCalendar
from trading_bot.core.performance_tracker import compute_performance
from trading_bot.core.store import Store

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Trading Intelligence Platform", version="3.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
                   allow_methods=["GET"], allow_headers=["*"])

BASE_DIR = Path(__file__).resolve().parent.parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
BACKTEST_SUMMARY = BASE_DIR / "backtest_results" / "summary.json"
SETTINGS = Settings.from_env()

_store: Store | None = None


def store() -> Store:
    global _store
    if _store is None:
        _store = Store()
    return _store


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


def _snapshot() -> dict:
    return store().get("snapshot") or {"symbols": [], "updated_at": None}


def _journal_row(t: dict) -> dict:
    return {**t, "timestamp": t.get("signal_time"), "outcome": outcome_label(t.get("status", "")),
            "result": outcome_label(t.get("status", "")), "rr_achieved": t.get("r_net"),
            "closed_at": t.get("exit_time"), "strategy": t.get("strategy") or "SMC Sweep + BOS"}


@app.get("/", response_class=HTMLResponse)
def root():
    idx = FRONTEND_DIR / "index.html"
    return HTMLResponse(idx.read_text(encoding="utf-8") if idx.exists() else "<h2>frontend/index.html missing</h2>")


@app.get("/data")
def get_data(symbol: str = Query("EURUSD"), source: str = Query("auto"),
             interval: str = Query("1h"), lite: str = Query("false")):
    """On-demand analysis of one symbol for the chart panel. Never alerts."""
    sym = normalize_instrument_symbol(symbol)
    try:
        md = MarketData([sym], source, SETTINGS.runtime.history_days_m15, SETTINGS.runtime.history_days_h1)
        md.refresh()
        b = md.bundle(sym)
        if b is None:
            return JSONResponse({"status": "ERROR", "symbol": sym, "message": md.errors.get(sym, "no data"),
                                 "final_bias": "NEUTRAL", "stalker": {"state": "error", "score": 0},
                                 "analysis_context": {"checklist": []}})
        st = strategy.run(b, SETTINGS.strategy)
        active = next(iter(store().trades(statuses=OPEN_STATES, symbol=sym)), None)
        return JSONResponse(dashboard.row(st, active, source, b.is_stale, b.is_mock))
    except Exception as e:
        logger.exception("analysis failed for %s", sym)
        return JSONResponse({"status": "ERROR", "symbol": sym, "message": str(e), "final_bias": "NEUTRAL",
                             "stalker": {"state": "error", "score": 0}, "analysis_context": {"checklist": []}})


@app.get("/watchlist")
def get_watchlist(source: str = Query("auto"), fast: str = Query("false")):
    snap = _snapshot()
    if not snap["symbols"]:
        snap = {**snap, "message": "Scanner not running yet – start run_bot.py"}
    return JSONResponse(snap)


@app.get("/scan-report")
def get_scan_report(source: str = Query("auto"), broader: str = Query("false"), fast: str = Query("false")):
    syms = _snapshot()["symbols"]
    pick = lambda st: [s for s in syms if s.get("stalker", {}).get("state") == st]
    return JSONResponse({"valid": pick("valid"), "near_valid": pick("near_valid"), "developing": pick("developing")})


@app.get("/journal")
def get_journal(limit: int = Query(50), pair: str = Query(""), strategy_: str = Query("", alias="strategy"),
                result: str = Query(""), include_legacy: bool = Query(False),
                quality: str = Query(""), month: str = Query("")):
    entries = [_journal_row(t) for t in store().trades(include_legacy=include_legacy)
               if t.get("status") != "SKIPPED"]
    if pair:
        entries = [e for e in entries if e.get("symbol", "").upper() == pair.upper()]
    if result:
        entries = [e for e in entries if e["outcome"] == result.upper()]
    wins = sum(1 for e in entries if e["outcome"] == "WIN")
    losses = sum(1 for e in entries if e["outcome"] == "LOSS")
    return JSONResponse({
        "entries": entries[-limit:],
        "summary": {"count": len(entries), "closed": wins + losses, "wins": wins, "losses": losses,
                    "win_rate": round(100 * wins / (wins + losses), 1) if wins + losses else 0},
        "filters": {"pair": pair, "strategy": strategy_, "result": result},
    })


@app.get("/alerts")
def get_alerts(limit: int = Query(30)):
    rows = store().alerts(limit)
    entries = [{**a["payload"], "type": a["kind"], "pair": a["symbol"], "text": a["text"],
                "sent": bool(a["sent"]), "timestamp": a["created_at"]} for a in rows]
    return JSONResponse({"entries": entries})


@app.get("/performance")
def get_performance(include_legacy: bool = Query(False)):
    everything = [t for t in store().trades(include_legacy=include_legacy) if t.get("status") != "SKIPPED"]
    trades = [t for t in everything if t.get("tier", "A") != "WATCH"]          # A/B setups = real trades
    watch = compute_performance([t for t in everything if t.get("tier") == "WATCH"])
    perf = compute_performance(trades)
    snap, health = _snapshot(), store().get("health") or {}
    valid = [s for s in snap["symbols"] if s.get("status") == "VALID_TRADE"]
    return JSONResponse({
        "total_trades": len(trades), "closed_trades": perf["total_trades"], "open_trades": perf["open"],
        "wins": perf["wins"], "losses": perf["losses"], "win_rate": perf["win_rate_pct"],
        "profit_factor": perf["profit_factor"], "avg_rr_win": perf["avg_rr_win"],
        "expectancy_r": perf["expectancy_r"], "total_r": perf["total_r"], "max_drawdown_r": perf["max_drawdown_r"],
        "current_streak": perf["current_streak"], "per_pair": perf["per_pair"],
        "per_strategy": compute_performance(everything)["per_strategy"], "per_session": perf["per_session"],
        "watch_only": {"closed_trades": watch["total_trades"], "win_rate": watch["win_rate_pct"],
                       "expectancy_r": watch["expectancy_r"], "total_r": watch["total_r"],
                       "per_pair": watch["per_pair"]},
        "recent_trades": perf["recent_trades"],
        "scan_diagnostics": {"evaluated_symbols": len(snap["symbols"]), "valid_candidates": len(valid),
                             "selected_candidates": valid},
        "scanner_health": {"status": "healthy" if health else "idle",
                           "last_successful_scan": health.get("last_cycle_at", "-"),
                           "total_symbols": health.get("symbols", 0),
                           "completed_symbols": health.get("evaluated", 0)},
        "backtest": _backtest_summary(),
    })


def _backtest_summary():
    try:
        return json.loads(BACKTEST_SUMMARY.read_text())
    except Exception:
        return None


@app.get("/backtest")
def get_backtest():
    return JSONResponse(_backtest_summary() or {"message": "Run: python backtest.py --data <folder>"})


@app.get("/status")
def get_status():
    h = store().get("health") or {}
    last = h.get("last_cycle_at")
    age = None
    if last:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds() / 60
    healthy = age is not None and age < 35
    return JSONResponse({
        "status": "ok" if healthy else ("stale" if last else "idle"),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "forward_test": {"enabled": False, "name": "Live Monitoring", "mode_label": "OFF"},
        "scanner_health": {"status": "healthy" if healthy else ("stale" if last else "idle"),
                           "total_symbols": h.get("symbols", 0), "completed_symbols": h.get("evaluated", 0),
                           "last_progress_at": last or "-", "minutes_since_scan": round(age, 1) if age else None,
                           "stale_symbols": h.get("stale", []), "data_errors": h.get("data_errors", {}),
                           "telegram": h.get("telegram"), "news": h.get("news"),
                           "paused": h.get("paused"), "models": h.get("models")},
    })


@app.get("/health")
def health():
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/news")
def get_news(symbol: str = Query("EURUSD")):
    cal = NewsCalendar()
    events = cal.upcoming(symbol)
    now = datetime.now(timezone.utc)
    near = cal.events_near(symbol, now, SETTINGS.runtime.news_window_minutes)
    return JSONResponse({"symbol": symbol, "configured": cal.status() == "ok", "pair_news_bias": "NEUTRAL",
                         "news_lock": {"locked": bool(near), "events": near},
                         "events": [{**e, "event_name": e["event"], "market_moving": True} for e in events],
                         "headlines": []})


@app.get("/chart_data")
def get_chart_data(symbol: str = Query("EURUSD"), interval: str = Query("1h"),
                   source: str = Query("auto"), limit: int = Query(100)):
    sym = normalize_instrument_symbol(symbol)
    md = MarketData([sym], source)
    md.refresh()
    b = md.bundle(sym)
    if b is None:
        return JSONResponse({"error": "No data", "candles": []})
    df = {"15m": b.m15, "1h": b.h1, "4h": b.h4, "1d": b.d}.get(interval, b.h1).tail(limit)
    candles = [{"time": ts.isoformat(), "open": float(r.open), "high": float(r.high),
                "low": float(r.low), "close": float(r.close)} for ts, r in df.iterrows()]
    return JSONResponse({"symbol": sym, "interval": interval, "candles": candles})


# ── panels of the old dashboard whose v2 back-ends were removed ─────────────
@app.get("/forward-test")
def get_forward_test(limit: int = Query(25), week_only: str = Query("false")):
    from trading_bot.core import forward
    st = forward.status(store().trades(), store().get("forward_start"))
    return JSONResponse({"status": st, "entries": [], "summary": {"count": st.get("trades", 0),
                                                                    "total_r": st.get("total_r", 0)}})


@app.get("/strategy-lab")
def get_strategy_lab():
    return JSONResponse({"strategies": [], "summary": {}, "promotion_table": []})


@app.get("/broker-drafts")
def get_broker_drafts(limit: int = Query(25)):
    return JSONResponse({"entries": [], "summary": {"count": 0, "active": 0, "closed": 0}})


@app.get("/execution-control")
def get_execution_control():
    r = SETTINGS.risk
    return JSONResponse({"enabled": False, "draft_only": True, "kill_switch": False, "strategy_freeze": False,
                         "max_open_positions": r.max_open_trades,
                         "current_open_positions": len(store().trades(statuses=OPEN_STATES)),
                         "daily_closed_r": 0, "max_daily_loss_r": r.max_daily_loss_r, "hard_block_reasons": []})


@app.get("/execution-scorecards")
def get_execution_scorecards(days: int = Query(7)):
    return JSONResponse({"daily": [], "promotion_history": [], "summary": {}})


@app.get("/digital-twin")
def get_digital_twin():
    return JSONResponse({"digital_twin": {}})


@app.get("/symbols")
def get_symbols():
    return JSONResponse({"symbols": APPROVED_SYMBOLS})
