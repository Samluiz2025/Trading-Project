"""report.py – R-based statistics and a prop-firm view of a backtest."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def summarize(trades: pd.DataFrame, risk_pct: float = 1.0) -> dict:
    if trades is None or trades.empty:
        return {"signals": 0}
    st = trades["status"]
    taken = trades[st != "SKIPPED"]
    filled = trades[trades["status"].isin(["WIN", "LOSS", "BE"])].copy()
    out = {
        "signals": int(len(trades)),
        "skipped_by_risk_rules": int((st == "SKIPPED").sum()),
        "orders_placed": int(len(taken)),
        "filled": int(len(filled)),
        "missed_tp_before_fill": int((st == "MISSED").sum()),
        "expired_unfilled": int((st == "EXPIRED").sum()),
        "still_open": int(taken["status"].isin(["PENDING", "FILLED"]).sum()),
    }
    if filled.empty:
        return out
    r = filled["r_net"].astype(float)
    filled["exit_ts"] = pd.to_datetime(filled["exit_time"], utc=True)
    filled = filled.sort_values("exit_ts")
    curve = filled["r_net"].astype(float).cumsum()
    dd = curve - curve.cummax().clip(lower=0)
    wins, losses = r[r > 0], r[r < 0]
    streak = longest = 0
    for x in filled["r_net"]:
        streak = streak + 1 if x < 0 else 0
        longest = max(longest, streak)
    daily = filled.groupby(filled["exit_ts"].dt.strftime("%Y-%m-%d"))["r_net"].sum()
    out.update({
        "fill_rate_pct": round(100 * len(filled) / max(len(taken), 1), 1),
        "wins": int((filled["status"] == "WIN").sum()),
        "losses": int((filled["status"] == "LOSS").sum()),
        "breakeven": int((filled["status"] == "BE").sum()),
        "win_rate_pct": round(100 * (r > 0).mean(), 1),
        "avg_win_r": round(float(wins.mean()), 2) if len(wins) else 0.0,
        "avg_loss_r": round(float(losses.mean()), 2) if len(losses) else 0.0,
        "expectancy_r": round(float(r.mean()), 3),
        "expectancy_gross_r": round(float(filled["r_gross"].astype(float).mean()), 3),
        "total_r": round(float(r.sum()), 2),
        "profit_factor": round(float(wins.sum() / -losses.sum()), 2) if len(losses) else None,
        "max_drawdown_r": round(float(dd.min()), 2),
        "longest_losing_streak": int(longest),
        "worst_day_r": round(float(daily.min()), 2),
        "best_day_r": round(float(daily.max()), 2),
        "risk_pct_per_trade": risk_pct,
        "return_pct": round(float(r.sum()) * risk_pct, 2),
        "max_drawdown_pct": round(float(dd.min()) * risk_pct, 2),
        "worst_day_pct": round(float(daily.min()) * risk_pct, 2),
        "t_stat": round(float(r.mean() / (r.std(ddof=1) / math.sqrt(len(r)))), 2) if len(r) > 2 and r.std() > 0 else None,
    })
    return out


def breakdown(trades: pd.DataFrame, by: str) -> pd.DataFrame:
    f = trades[trades["status"].isin(["WIN", "LOSS", "BE"])].copy()
    if f.empty:
        return pd.DataFrame()
    if by == "month":
        f["month"] = pd.to_datetime(f["signal_time"], utc=True).dt.strftime("%Y-%m")
    g = f.groupby(by)["r_net"]
    out = pd.DataFrame({
        "trades": g.size(),
        "win_rate_pct": g.apply(lambda x: round(100 * (x > 0).mean(), 1)),
        "expectancy_r": g.mean().round(3),
        "total_r": g.sum().round(2),
    })
    return out.sort_values("total_r", ascending=False)


def bootstrap_expectancy(trades: pd.DataFrame, n: int = 5000, seed: int = 7) -> dict:
    """How sure can we be the edge is real? Resample trades with replacement."""
    f = trades[trades["status"].isin(["WIN", "LOSS", "BE"])]
    r = f["r_net"].astype(float).to_numpy()
    if len(r) < 10:
        return {}
    rng = np.random.default_rng(seed)
    means = rng.choice(r, size=(n, len(r)), replace=True).mean(axis=1)
    return {
        "expectancy_5th_pct": round(float(np.percentile(means, 5)), 3),
        "expectancy_95th_pct": round(float(np.percentile(means, 95)), 3),
        "prob_expectancy_positive_pct": round(float((means > 0).mean() * 100), 1),
    }


def format_text(name: str, s: dict, boot: dict | None = None) -> str:
    lines = [f"== {name} =="]
    for k, v in s.items():
        lines.append(f"  {k:<28} {v}")
    for k, v in (boot or {}).items():
        lines.append(f"  {k:<28} {v}")
    return "\n".join(lines)
