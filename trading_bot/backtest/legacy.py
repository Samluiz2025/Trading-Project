"""
legacy.py – replays the OLD v2 scoring strategy (frozen copy in legacy_v2.py)
through the same honest order lifecycle, so old and new can be compared on
identical data and costs.

Replication choices (matching how v2 ran live):
  * evaluated at every H1 close on closed candles only
  * a VALID result is journaled at most once per symbol+direction per 4h
  * "Order Block Present" -> limit order at the given entry (24h expiry);
    otherwise a market order filled at the next M15 open
  * trades may overlap (v2 had no position limit)
"""
from __future__ import annotations

import logging
from datetime import timedelta

import numpy as np
import pandas as pd

from ..config import cost_for
from ..core.lifecycle import CLOSED_STATES, advance, bars_from_frame, new_trade
from ..core.strategy import Bundle
from ..core.timeframes import to_ns
from . import legacy_v2

logging.getLogger("trading_bot.backtest.legacy_v2").setLevel(logging.WARNING)


def legacy_signals(b: Bundle, warmup_days: int = 45) -> list[dict]:
    d_c, h4_c, h1_c, m_c = (to_ns(x["close_time"]) for x in (b.d, b.h4, b.h1, b.m15))
    start = b.m15.index[0] + pd.Timedelta(days=warmup_days)
    last_logged: dict[str, pd.Timestamp] = {}
    out = []
    for i in range(len(b.h1)):
        t = b.h1["close_time"].iloc[i]
        if t < start:
            continue
        tn = t.value
        di = int(np.searchsorted(d_c, tn, side="right"))
        h4i = int(np.searchsorted(h4_c, tn, side="right"))
        mi = int(np.searchsorted(m_c, tn, side="right"))
        r = legacy_v2.analyze(
            b.symbol, b.d.iloc[:di], b.h4.iloc[max(0, h4i - 360):h4i],
            b.h1.iloc[max(0, i + 1 - 1000):i + 1], b.m15.iloc[max(0, mi - 770):mi],
            now_utc=t.to_pydatetime(),
        )
        if r.status != "VALID_TRADE":
            continue
        key = f"{r.bias}"
        if key in last_logged and t - last_logged[key] < timedelta(hours=4):
            continue
        last_logged[key] = t
        market = "Order Block Present" not in r.confluences
        if market:
            if mi >= len(b.m15):
                continue
            entry = float(b.m15["open"].iloc[mi])
            sl, tp = float(r.sl), float(r.tp)
            if (r.bias == "BUY" and not (sl < entry < tp)) or (r.bias == "SELL" and not (tp < entry < sl)):
                continue
        else:
            entry, sl, tp = float(r.entry), float(r.sl), float(r.tp)
        out.append({
            "symbol": b.symbol, "bias": r.bias, "signal_time": t.isoformat(),
            "entry": entry, "sl": sl, "tp": tp, "rr": abs(tp - entry) / abs(entry - sl),
            "cost": cost_for(b.symbol, entry), "score": r.quality_score,
            "expires_at": (t + (pd.Timedelta(minutes=16) if market else pd.Timedelta(hours=24))).isoformat(),
            "order": "market" if market else "limit",
        })
    return out


def legacy_backtest(b: Bundle) -> pd.DataFrame:
    rows = []
    for sig in legacy_signals(b):
        tr = new_trade(sig)
        if sig["order"] == "market":
            # filled at the next bar open by construction
            tr["entry"] = sig["entry"]
        sub = b.m15[b.m15.index >= pd.Timestamp(sig["signal_time"])]
        for bar in bars_from_frame(sub):
            advance(tr, [bar])
            if tr["status"] in CLOSED_STATES:
                break
        tr.pop("last_bar_ns", None)
        rows.append(tr)
    return pd.DataFrame(rows)
