"""
walkforward.py – the honest answer to "the market changes".

Rolling re-selection:
  for each fold:  pick the best candidate (model x settings) on the TRAIN window
                  -> trade only that candidate on the following TEST window
  then report ONLY the test windows stitched together (out-of-sample).

If re-adapting to recent markets really works, the out-of-sample result shows
it. If the "best" candidate keeps changing and the out-of-sample result is
flat or negative, adapting was just chasing noise.

Selection uses a conservative score (mean R minus one standard error) and a
minimum number of trades, and it may decide to STAND ASIDE for a window when
no candidate has a positive score.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, replace
from typing import Optional

import numpy as np
import pandas as pd

from ..config import Settings
from ..core.models import MODELS, model_config
from .engine import run_backtest
from .report import summarize

_FILLED = ("WIN", "LOSS", "BE")


@dataclass
class Candidate:
    name: str
    settings: Settings


def default_candidates(base: Settings, models: Optional[list[str]] = None,
                       grid: Optional[dict] = None) -> list[Candidate]:
    # first combination = the v3 default, used as the "fixed default" baseline
    grid = grid or {"target_rr": [3.0, 2.0], "breakeven_at_r": [None, 1.0], "order_expiry_bars": [16, 32]}
    keys = list(grid)
    out = []
    for m in models or list(MODELS):
        for combo in itertools.product(*(grid[k] for k in keys)):
            kw = dict(zip(keys, combo))
            label = ",".join(f"{k.split('_')[0]}={v}" for k, v in kw.items())
            out.append(Candidate(f"{m}[{label}]", replace(base, strategy=model_config(m, base.strategy, **kw))))
    return out


def _score(r: pd.Series, min_trades: int, metric: str) -> float:
    if len(r) < min_trades:
        return -math.inf
    if metric == "mean":
        return float(r.mean())
    se = float(r.std(ddof=1) / math.sqrt(len(r))) if len(r) > 1 else math.inf
    return float(r.mean()) - se


def walk_forward(bundles: dict, base: Settings, train_months: int = 12, test_months: int = 3,
                 candidates: Optional[list[Candidate]] = None, min_trades: int = 15,
                 metric: str = "lower", symbol_filter: bool = False, allow_flat: bool = True,
                 progress=print) -> dict:
    cands = candidates or default_candidates(base)
    full: dict[str, pd.DataFrame] = {}
    for i, c in enumerate(cands, 1):
        t = run_backtest(bundles, c.settings)
        if not t.empty:
            t["ts"] = pd.to_datetime(t["signal_time"], utc=True)
        full[c.name] = t
        if progress:
            progress(f"  [{i}/{len(cands)}] {c.name}: {int(t['status'].isin(_FILLED).sum()) if not t.empty else 0} filled trades")

    all_ts = [t["ts"] for t in full.values() if not t.empty]
    if not all_ts:
        return {"folds": pd.DataFrame(), "oos": pd.DataFrame(), "summary": {}, "baselines": {}}
    first = min(s.min() for s in all_ts).normalize().replace(day=1)
    last = max(b.m15.index[-1] for b in bundles.values())

    def window(df, a, b):
        if df.empty:
            return df
        return df[(df["ts"] >= a) & (df["ts"] < b) & df["status"].isin(_FILLED)]

    folds, oos_parts = [], []
    default_name = cands[0].name
    base_parts: dict[str, list] = {c.name: [] for c in cands}
    t0 = first
    while True:
        t1 = t0 + pd.DateOffset(months=train_months)
        t2 = t1 + pd.DateOffset(months=test_months)
        if t1 >= last:
            break
        scores = {name: _score(window(df, t0, t1)["r_net"].astype(float), min_trades, metric)
                  for name, df in full.items()}
        best = max(scores, key=scores.get)
        flat = allow_flat and not (scores[best] > 0)
        test = window(full[best], t1, t2)
        kept_syms = None
        if symbol_filter and not flat:
            tr = window(full[best], t0, t1)
            per = tr.groupby("symbol")["r_net"].agg(["size", "mean"])
            kept_syms = set(per[(per["size"] >= 3) & (per["mean"] > 0)].index)
            test = test[test["symbol"].isin(kept_syms)]
        if not flat:
            oos_parts.append(test.assign(fold=len(folds) + 1, chosen=best))
        for name, df in full.items():
            base_parts[name].append(window(df, t1, t2))
        trn = window(full[best], t0, t1)["r_net"].astype(float)
        folds.append({
            "fold": len(folds) + 1, "train": f"{t0:%Y-%m}..{(t1 - pd.Timedelta(days=1)):%Y-%m}",
            "test": f"{t1:%Y-%m}..{(min(t2, last) - pd.Timedelta(days=1)):%Y-%m}",
            "chosen": "STAND ASIDE" if flat else best,
            "train_trades": len(trn), "train_exp_r": round(float(trn.mean()), 3) if len(trn) else None,
            "test_trades": 0 if flat else len(test),
            "test_exp_r": None if flat or test.empty else round(float(test["r_net"].mean()), 3),
            "test_total_r": 0.0 if flat or test.empty else round(float(test["r_net"].sum()), 2),
            "symbols_kept": None if kept_syms is None else len(kept_syms),
        })
        t0 = t0 + pd.DateOffset(months=test_months)
        if t2 >= last:
            break

    oos = pd.concat(oos_parts, ignore_index=True) if oos_parts else pd.DataFrame(columns=["status", "r_net"])
    risk_pct = base.risk.risk_per_trade_pct
    baselines = {}
    for name, parts in base_parts.items():
        df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        r = df["r_net"].astype(float) if not df.empty else pd.Series(dtype=float)
        baselines[name] = {"trades": len(r), "exp_r": round(float(r.mean()), 3) if len(r) else None,
                           "total_r": round(float(r.sum()), 2) if len(r) else 0.0}
    vals = [v["total_r"] for v in baselines.values()]
    return {
        "folds": pd.DataFrame(folds),
        "oos": oos,
        "summary": summarize(oos, risk_pct) if not oos.empty else {"signals": 0},
        "baselines": baselines,
        "default_candidate": default_name,
        "candidates_total_r_median": float(np.median(vals)) if vals else None,
        "candidates_positive_share": round(sum(v > 0 for v in vals) / len(vals), 2) if vals else None,
    }
