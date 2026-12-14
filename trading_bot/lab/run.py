"""
run.py – the strategy lab: run every family through the same honest
backtest and judge it with rules fixed in advance.

PASS rules (all must hold, judged on the DEFAULT parameters only):
  1. at least 40 filled trades
  2. expectancy >= +0.15R per trade after costs
  3. bootstrap probability that the true expectancy is > 0  >= 90%
  4. positive in at least 3 of the calendar years tested
  5. positive in the final, most recent year (hold-out check)
  6. robust: the median expectancy over its parameter grid is > 0
WATCH = positive expectancy but fails a rule. FAIL = negative.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

from ..backtest.engine import simulate
from ..backtest.report import bootstrap_expectancy, summarize
from ..config import Settings
from . import strategies as S

_FILLED = ("WIN", "LOSS", "BE")


@dataclass
class Family:
    name: str
    kind: str
    gen: Callable
    defaults: dict
    grid: dict = field(default_factory=dict)
    about: str = ""


FAMILIES = [
    Family("sweep_bos", "SMC", S.smc("sweep_bos"), {}, {"target_rr": [2.0, 3.0], "order_expiry_bars": [16, 32]},
           "H1/PD liquidity sweep -> M15 BOS -> order-block limit, 3R"),
    Family("sweep_bos_fvg", "SMC", S.smc("sweep_bos_fvg"), {}, {"target_rr": [2.0, 3.0], "order_expiry_bars": [16, 32]},
           "as sweep_bos, entry in the displacement's fair-value gap"),
    Family("sweep_bos_wide", "SMC", S.smc("sweep_bos_wide"), {}, {"target_rr": [2.0, 3.0], "order_expiry_bars": [16, 32]},
           "sweep_bos + Asian/London ranges, no H4 filter"),
    Family("sweep_bos_tight", "SMC", S.smc("sweep_bos_tight"), {},
           {"stop_fraction": [0.25, 0.5, 0.75], "target_rr": [2.0, 3.0]},
           "sweep_bos with half the stop, same target (3R -> 6R)"),
    Family("sweep_bos_wide_tight", "SMC", S.smc("sweep_bos_wide_tight"), {},
           {"stop_fraction": [0.25, 0.5, 0.75], "target_rr": [2.0, 3.0]},
           "sweep_bos_wide with half the stop, same target"),
    Family("ny_reversal", "SMC", S.smc("ny_reversal"), {}, {"target_rr": [2.0, 3.0], "order_expiry_bars": [16, 32]},
           "London range swept at the NY open -> M15 BOS"),
    Family("london_judas", "SMC", S.smc("london_judas"), {}, {"target_rr": [2.0, 3.0], "order_expiry_bars": [16, 32]},
           "Asian range swept at the London open -> M15 BOS"),
    Family("donchian", "Trend", S.donchian, {"n": 48, "rr": 2.0, "atr_mult": 2.0, "trend": True},
           {"n": [24, 48, 96], "rr": [2.0, 3.0]}, "H1 close breaks the 48h high/low with the daily trend, 2xATR stop"),
    Family("donchian_tight", "Trend", S.donchian_tight, {"n": 48, "rr": 2.0, "atr_mult": 2.0, "trend": True, "stop_frac": 0.25},
           {"stop_frac": [0.25, 0.5], "n": [24, 48, 96]}, "Donchian with a quarter of the stop, same target (2R -> 8R)"),
    Family("ema_pullback", "Trend", S.ema_pullback, {"rr": 2.0, "touch": 50}, {"rr": [1.5, 2.0, 3.0], "touch": [20, 50]},
           "trend up, dip to H1 EMA50, bullish close back over EMA20"),
    Family("london_breakout", "Session breakout", S.london_breakout, {"rr": 2.0, "stop": "mid", "bias": False},
           {"rr": [1.0, 2.0], "stop": ["mid", "opposite"], "bias": [False, True]},
           "Asian range broken 07-10 London, flat at 17:00"),
    Family("ny_orb", "Session breakout", S.ny_orb, {"rr": 2.0, "stop": "opposite", "bias": False},
           {"rr": [1.0, 2.0], "stop": ["mid", "opposite"], "bias": [False, True]},
           "09:30-10:30 NY range broken until 13:00, flat at 16:00"),
    Family("rsi2", "Mean reversion", S.rsi2, {"threshold": 10, "rr": 1.0, "atr_mult": 2.0},
           {"threshold": [5, 10, 20], "rr": [0.5, 1.0]}, "RSI(2) extreme against the daily trend's pullback, 24h stop"),
    Family("bb_fade", "Mean reversion", S.bb_fade, {"adx_max": 20, "sd": 2.0},
           {"adx_max": [15, 20, 25], "sd": [2.0, 2.5]}, "ranging market (ADX<20): fade a close outside the 2SD band to the mean"),
]


def _trades(fam: Family, bundles: dict, settings: Settings, params: dict) -> pd.DataFrame:
    sigs = []
    for b in bundles.values():
        sigs += fam.gen(b, **params)
    sigs.sort(key=lambda s: (s["signal_time"], s["symbol"]))
    return simulate(sigs, bundles, settings, portfolio=True)


def evaluate(fam: Family, bundles: dict, settings: Settings) -> dict:
    t = _trades(fam, bundles, settings, fam.defaults)
    s = summarize(t, settings.risk.risk_per_trade_pct)
    boot = bootstrap_expectancy(t) if not t.empty else {}
    f = t[t["status"].isin(_FILLED)].copy() if not t.empty else pd.DataFrame(columns=["signal_time", "r_net"])
    f["year"] = f["signal_time"].astype(str).str[:4]
    yearly = f.groupby("year")["r_net"].agg(["size", "mean", "sum"]) if len(f) else pd.DataFrame()
    grid_exp = []
    keys = list(fam.grid)
    for combo in itertools.product(*(fam.grid[k] for k in keys)):
        params = {**fam.defaults, **dict(zip(keys, combo))}
        gt = _trades(fam, bundles, settings, params)
        gf = gt[gt["status"].isin(_FILLED)] if not gt.empty else gt
        if len(gf) >= 10:
            grid_exp.append(float(gf["r_net"].mean()))
    exp = s.get("expectancy_r")
    years_pos = int((yearly["mean"] > 0).sum()) if len(yearly) else 0
    last_year = yearly.index.max() if len(yearly) else None
    last_ok = bool(len(yearly) and yearly.loc[last_year, "mean"] > 0)
    grid_med = float(np.median(grid_exp)) if grid_exp else None
    checks = {
        ">=40 trades": s.get("filled", 0) >= 40,
        ">=+0.15R/trade": exp is not None and exp >= 0.15,
        "P(edge>0)>=90%": (boot.get("prob_expectancy_positive_pct") or 0) >= 90,
        f">=3 of {len(yearly)} years positive": years_pos >= 3,
        f"{last_year} positive": last_ok,
        "grid median > 0": grid_med is not None and grid_med > 0,
    }
    verdict = "PASS" if all(checks.values()) else ("WATCH" if exp is not None and exp > 0 else "FAIL")
    weeks = max((f["signal_time"].astype(str).str[:10].map(pd.Timestamp).agg(["min", "max"]).diff().iloc[-1].days / 7), 1) if len(f) > 1 else 1
    return {
        "family": fam.name, "type": fam.kind, "verdict": verdict, "about": fam.about,
        "trades": s.get("filled", 0), "win_rate": s.get("win_rate_pct"), "r_per_trade": exp,
        "total_r": s.get("total_r"), "r_per_week": round((s.get("total_r") or 0) / weeks, 2),
        "trades_per_week": round(s.get("filled", 0) / weeks, 2),
        "max_dd_r": s.get("max_drawdown_r"), "p_edge": boot.get("prob_expectancy_positive_pct"),
        "years": {y: (int(r["size"]), round(float(r["mean"]), 2)) for y, r in yearly.iterrows()},
        "grid_median_r": None if grid_med is None else round(grid_med, 3),
        "grid_positive": f"{sum(e > 0 for e in grid_exp)}/{len(grid_exp)}",
        "failed_checks": [k for k, v in checks.items() if not v],
        "trades_df": t,
    }


def run_lab(bundles: dict, settings: Settings | None = None, families=None, progress=print) -> list[dict]:
    settings = settings or Settings()
    out = []
    for fam in families or FAMILIES:
        if progress:
            progress(f"  testing {fam.name} ...")
        out.append(evaluate(fam, bundles, settings))
    order = {"PASS": 0, "WATCH": 1, "FAIL": 2}
    out.sort(key=lambda r: (order[r["verdict"]], -(r["r_per_trade"] or -math.inf)))
    return out
