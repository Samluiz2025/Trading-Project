"""
forward.py – is the live (forward) test on track with the backtest?

Bands come from replaying the gold 2023-26 backtest of the live default
models (tight A/B/T, max 2 setups/day) thousands of times in 4-week blocks
(tools/prop_planner.py). After N weeks live, cumulative R below the 5th
percentile means "worse than 19 of 20 backtest outcomes – investigate".
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

# weeks -> (5th percentile, median, 95th percentile) of cumulative R
BANDS = {1: (-3.4, 0.0, 12.7), 2: (-5.3, 0.1, 17.4), 4: (-6.6, 3.6, 28.6), 8: (-8.8, 9.3, 41.5), 12: (-8.8, 14.4, 53.6)}
WEEKLY_MEAN_R = 1.46
SOURCE = "gold 2023-26 backtest, tight A/B/T, max 2 setups/day"


def band_for(weeks: float) -> tuple[float, float, float]:
    """Linear interpolation between the stored horizons (clamped; beyond 12 weeks the median scales)."""
    keys = sorted(BANDS)
    if weeks <= keys[0]:
        return BANDS[keys[0]]
    if weeks >= keys[-1]:
        lo, med, hi = BANDS[keys[-1]]
        f = weeks / keys[-1]
        return lo, med * f, hi * f
    for a, b in zip(keys, keys[1:]):
        if a <= weeks <= b:
            w = (weeks - a) / (b - a)
            return tuple(BANDS[a][i] + w * (BANDS[b][i] - BANDS[a][i]) for i in range(3))
    return BANDS[keys[-1]]


def status(trades: list[dict], start_iso: Optional[str], now: Optional[datetime] = None) -> dict:
    """Forward-test status from closed A/B/T trades since `start_iso`."""
    now = now or datetime.now(timezone.utc)
    if not start_iso:
        return {"weeks": 0, "trades": 0, "total_r": 0.0, "verdict": "not started"}
    start = datetime.fromisoformat(start_iso)
    weeks = max((now - start).total_seconds() / (7 * 86400), 0.0)
    closed = [t for t in trades if t.get("tier", "A") != "WATCH" and t.get("r_net") is not None
              and str(t.get("exit_time") or "") >= start_iso]
    total = round(sum(float(t["r_net"]) for t in closed), 2)
    lo, med, hi = band_for(max(weeks, 1))
    if weeks < 1:
        verdict = "too early – give it at least 4 weeks"
    elif total < lo:
        verdict = "BELOW the normal range – worse than 19 of 20 backtest outcomes; pause and investigate"
    elif total > hi:
        verdict = "ABOVE the normal range – unusually good; do not raise risk because of it"
    elif total >= med:
        verdict = "on track (at or above the typical backtest result)"
    else:
        verdict = "within the normal range, below typical – keep going, this happens"
    return {"weeks": round(weeks, 1), "trades": len(closed), "total_r": total, "per_week_r": round(total / max(weeks, 1), 2),
            "band_low": round(lo, 1), "band_typical": round(med, 1), "band_high": round(hi, 1), "verdict": verdict,
            "source": SOURCE}
