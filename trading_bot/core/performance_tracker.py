"""performance_tracker.py – live performance from the trade store, in R, net of costs."""
from __future__ import annotations

from collections import defaultdict

from .lifecycle import outcome_label

_CLOSED = ("WIN", "LOSS", "BE")


def _r(t: dict) -> float:
    v = t.get("r_net")
    if v is None:
        v = t.get("rr_achieved")
    try:
        return float(v) if v is not None else (float(t.get("rr") or 0) if t.get("status") == "WIN" else -1.0)
    except (TypeError, ValueError):
        return 0.0


def compute_performance(trades: list[dict]) -> dict:
    closed = [t for t in trades if t.get("status") in _CLOSED]
    open_t = [t for t in trades if t.get("status") in ("PENDING", "FILLED")]
    rs = [_r(t) for t in closed]
    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x < 0]
    streak = 0
    for x in reversed(rs):
        if x > 0:
            streak += 1
        else:
            break
    peak = eq = dd = 0.0
    for x in rs:
        eq += x
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    return {
        "total_trades": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "open": len(open_t),
        "cancelled": sum(1 for t in trades if t.get("status") in ("EXPIRED", "MISSED")),
        "win_rate_pct": round(100 * len(wins) / len(closed), 1) if closed else 0,
        "avg_rr_win": round(sum(wins) / len(wins), 2) if wins else 0,
        "expectancy_r": round(sum(rs) / len(rs), 3) if rs else 0,
        "total_r": round(sum(rs), 2),
        # None (not infinity) when there are no losses – infinity broke the JSON response
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses else None,
        "max_drawdown_r": round(dd, 2),
        "current_streak": streak,
        "per_pair": _bucket(closed, "symbol"),
        "per_strategy": _bucket(closed, "strategy"),
        "per_session": _bucket(closed, "session"),
        "recent_trades": [_row(t) for t in closed[-20:]],
    }


def _bucket(closed: list[dict], key: str) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for t in closed:
        groups[str(t.get(key) or "SMC Sweep + BOS")].append(t)
    out = {}
    for k, ts in sorted(groups.items()):
        rs = [_r(t) for t in ts]
        w = sum(1 for x in rs if x > 0)
        out[k] = {"trades": len(ts), "wins": w, "losses": sum(1 for x in rs if x < 0),
                  "win_rate_pct": round(100 * w / len(ts), 1), "total_r": round(sum(rs), 2),
                  "avg_rr": round(sum(x for x in rs if x > 0) / w, 2) if w else 0}
    return out


def _row(t: dict) -> dict:
    return {"symbol": t.get("symbol"), "bias": t.get("bias"), "outcome": outcome_label(t.get("status", "")),
            "score": t.get("score"), "rr": t.get("rr"), "rr_achieved": _r(t), "strategy": t.get("strategy"),
            "timestamp": t.get("signal_time"), "closed_at": t.get("exit_time")}
