"""
engine.py – portfolio backtest that uses the live strategy and the live
order lifecycle unchanged, plus the live risk rules (max open trades,
correlated-USD cap, daily loss stop, one position per symbol).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from ..config import Settings
from ..core import strategy
from ..core.risk import block_reason
from ..core.lifecycle import CLOSED_STATES, advance, new_trade
from ..core.timeframes import to_ns


@dataclass
class _Series:
    open_ns: np.ndarray
    close_ns: np.ndarray
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray

    @staticmethod
    def of(df: pd.DataFrame) -> "_Series":
        return _Series(to_ns(df.index), to_ns(df["close_time"]),
                       *(df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")))

    def bars(self, start: int, stop_ns: Optional[int]):
        end = len(self.close_ns) if stop_ns is None else int(np.searchsorted(self.close_ns, stop_ns, side="right"))
        for i in range(start, end):
            yield (self.open_ns[i], self.close_ns[i], self.o[i], self.h[i], self.l[i], self.c[i])
        return end


def generate_signals(bundles: dict, settings: Settings, start_ns: Optional[int] = None,
                     configs: Optional[list] = None) -> list[dict]:
    """Signals of one strategy config, or of several models merged (same signal id = one trade)."""
    out, seen = [], set()
    for cfg in configs or [settings.strategy]:
        for sym, b in bundles.items():
            for s in strategy.run(b, cfg, start_ns=start_ns).signals:
                if s.signal_id not in seen:
                    seen.add(s.signal_id)
                    out.append(s.to_dict())
    out.sort(key=lambda s: (s["signal_time"], s["symbol"]))
    return out


def simulate(signals: list[dict], bundles: dict, settings: Settings, portfolio: bool = True) -> pd.DataFrame:
    """Run signals through the order lifecycle with the risk rules. Returns one row per signal."""
    risk = settings.risk
    series = {s: _Series.of(b.m15) for s, b in bundles.items()}
    open_trades: list[dict] = []
    done: list[dict] = []
    day_r: dict[str, float] = {}
    day_count: dict[str, int] = {}

    def step_all(until_ns: Optional[int]):
        for t in list(open_trades):
            ser = series[t["symbol"]]
            start = t.setdefault("_ptr", int(np.searchsorted(ser.open_ns, pd.Timestamp(t["signal_time"]).value)))
            gen = ser.bars(start, until_ns)
            consumed = start
            for bar in gen:
                consumed += 1
                advance(t, [bar])
                if t["status"] in CLOSED_STATES:
                    break
            t["_ptr"] = consumed
            if t["status"] in CLOSED_STATES:
                open_trades.remove(t)
                done.append(t)
                if t.get("r_net") is not None:
                    d = str(t["exit_time"])[:10]
                    day_r[d] = day_r.get(d, 0.0) + t["r_net"]

    for sig in signals:
        t_ns = pd.Timestamp(sig["signal_time"]).value
        step_all(t_ns)
        day = sig["signal_time"][:10]
        reason = block_reason(sig, open_trades, day_r.get(day, 0.0), day_count.get(day, 0), risk, portfolio)
        if reason:
            done.append({**sig, "status": "SKIPPED", "skip_reason": reason})
            continue
        day_count[day] = day_count.get(day, 0) + 1
        open_trades.append(new_trade(sig, settings.strategy.breakeven_at_r))

    step_all(None)
    for t in open_trades:            # still open at the end of the data
        done.append(t)
    df = pd.DataFrame(done)
    if not df.empty:
        df = df.drop(columns=[c for c in ("_ptr", "last_bar_ns") if c in df.columns])
        df = df.sort_values("signal_time").reset_index(drop=True)
    return df


def run_backtest(bundles: dict, settings: Settings, portfolio: bool = True,
                 start: Optional[str] = None, models: Optional[list[str]] = None) -> pd.DataFrame:
    start_ns = pd.Timestamp(start, tz="UTC").value if start else None
    configs = None
    if models:
        from ..core.models import model_config
        configs = [model_config(m, settings.strategy) for m in models]
    sigs = generate_signals(bundles, settings, start_ns, configs)
    return simulate(sigs, bundles, settings, portfolio=portfolio)
