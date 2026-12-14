"""dashboard.py – turn engine state into the row format the existing frontend expects."""
from __future__ import annotations

from typing import Optional

from .strategy import EngineState


def _tier(score: int) -> str:
    return "A" if score >= 80 else "B" if score >= 65 else "C" if score >= 45 else "D"


def row(state: EngineState, active: Optional[dict], source: str, stale: bool = False,
        mock: bool = False) -> dict:
    """`active` = the symbol's open trade (PENDING/FILLED) from the store, if any."""
    ws = state.waiting_setup
    checklist = [
        {"name": f"Daily bias {state.daily_bias}", "ok": state.daily_bias != "NEUTRAL", "detail": ""},
        {"name": f"H4 {state.h4_bias}", "ok": state.direction is not None, "detail": ""},
        {"name": "Liquidity sweep", "ok": bool(ws) or bool(active), "detail": ws["sweep_kind"] if ws else ""},
        {"name": "M15 break of structure", "ok": bool(active), "detail": f"needs close beyond {ws['bos_level']:.5g}" if ws else ""},
        {"name": f"Session ({state.session})", "ok": state.session != "Off-session", "detail": ""},
    ]
    if active:
        status, stalk = "VALID_TRADE", "valid"
        score = int(active.get("score", 0))
        tier = active.get("tier", "A")
        label = {"A": "A-setup", "B": "B-setup", "T": "Trend-setup",
                 "WATCH": "WATCH ONLY (not validated – paper)"}.get(tier, tier)
        msg = (f"{label}: {active['status']} {active['bias']} – {active.get('entry')} / SL {active.get('sl')}"
               f" / TP {active.get('tp')}")
    else:
        status = "NO TRADE"
        score = (20 if state.direction else 0) + (10 if state.direction else 0) + (20 if ws else 0)
        stalk = "near_valid" if ws else ("developing" if state.direction else "watching")
        msg = state.reason
    if stale:
        msg = "DATA STALE – no alerts. " + msg
    if mock:
        msg = "MOCK DATA – no alerts. " + msg
    a = active or {}
    return {
        "symbol": state.symbol, "status": status, "message": msg, "source": source,
        "bias": a.get("bias"), "final_bias": a.get("bias") or state.daily_bias,
        "entry": a.get("entry"), "sl": a.get("sl"), "tp": a.get("tp"), "rr": a.get("rr"),
        "risk_reward_ratio": a.get("rr"), "quality_score": score, "ranking_score": score,
        "confidence": a.get("confidence", "LOW"), "confluences": a.get("confluences", []),
        "missing": [c["name"] for c in checklist if not c["ok"]],
        "daily_bias": state.daily_bias, "h4_bias": state.h4_bias, "h1_bias": state.h1_bias,
        "latest_price": state.latest_price, "session": state.session,
        "adx": round(state.adx, 1), "rsi": round(state.rsi, 1), "atr": state.atr_h1,
        "timestamp": state.last_bar_close, "trade_status": a.get("status"), "tier": a.get("tier"),
        "stalker": {"state": stalk, "score": score}, "tier": _tier(score), "rank": "-",
        "analysis_context": {"checklist": checklist, "session": {"session": state.session},
                             "regime": {"regime": "trending" if state.adx >= 20 else "ranging"},
                             "order_block": {"confirmed": bool(active)}, "fvg": {"confirmed": False},
                             "inducement": {"confirmed": bool(ws)}},
        "timeframes": {"daily": {"bias": state.daily_bias, "latest_price": state.latest_price},
                       "h4": {"bias": state.h4_bias}, "h1": {"bias": state.h1_bias}},
        "chart_overlays": {}, "data_stale": stale, "mock": mock,
    }
