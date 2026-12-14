"""
lifecycle.py – what happens to a signal after it fires. Shared by the
backtester and the live outcome tracker so both count trades identically.

  PENDING  --price reaches entry-->           FILLED
  PENDING  --target reached first-->          MISSED     (never filled: not a win)
  PENDING  --expiry passes-->                 EXPIRED
  FILLED   --stop-->                          LOSS  (or BE if the stop was moved to entry)
  FILLED   --target-->                        WIN

Order types: "limit" (default, fills when price trades at the entry) or "market"
(fills at the open of the first candle after the signal). An optional
`exit_by` (ISO time) closes a filled trade at that candle's close – used by
intraday strategies that must be flat by the end of the session.

Conservative rules on 15-minute candles:
  * on the candle that fills the order only the stop is checked (we cannot
    know whether the high came before or after the fill)
  * if stop and target are both inside one candle, the stop wins
  * results are in R net of spread/commission/slippage
"""
from __future__ import annotations

from typing import Iterable, Optional

import pandas as pd

OPEN_STATES = ("PENDING", "FILLED")
CLOSED_STATES = ("WIN", "LOSS", "BE", "EXPIRED", "MISSED")


def new_trade(sig: dict, breakeven_at_r: Optional[float] = None) -> dict:
    return {
        **sig,
        "status": "PENDING",
        "fill_time": None, "fill_price": None,
        "exit_time": None, "exit_price": None,
        "sl_current": sig["sl"],
        "be_at_r": breakeven_at_r, "be_moved": False,
        "milestones": [],
        "r_gross": None, "r_net": None,
        "last_bar_ns": None,
    }


def outcome_label(status: str) -> str:
    if status in OPEN_STATES:
        return "OPEN"
    if status in ("EXPIRED", "MISSED"):
        return "CANCELLED"
    return status


def _ts(ns) -> str:
    return pd.Timestamp(int(ns), tz="UTC").isoformat()


def advance(trade: dict, bars: Iterable[tuple]) -> list[dict]:
    """
    Feed candles (open_ns, close_ns, open, high, low, close) that closed AFTER
    the signal, in order. Mutates `trade`, returns the events that happened.
    """
    events: list[dict] = []
    buy = trade["bias"] == "BUY"
    entry, tp = float(trade["entry"]), float(trade["tp"])
    risk = abs(entry - float(trade["sl"]))
    cost = float(trade.get("cost") or 0.0)
    expires_ns = pd.Timestamp(trade["expires_at"]).value
    sig_ns = pd.Timestamp(trade["signal_time"]).value
    exit_by_ns = pd.Timestamp(trade["exit_by"]).value if trade.get("exit_by") else None
    market = trade.get("order") == "market"

    for open_ns, close_ns, o, h, l, c in bars:
        if open_ns < sig_ns or (trade["last_bar_ns"] is not None and close_ns <= trade["last_bar_ns"]):
            continue
        trade["last_bar_ns"] = int(close_ns)
        st = trade["status"]
        if st not in OPEN_STATES:
            break

        if st == "PENDING":
            if open_ns >= expires_ns:
                trade["status"] = "EXPIRED"
                trade["exit_time"] = _ts(open_ns)
                events.append({"type": "EXPIRED", "time": _ts(open_ns)})
                break
            touched = market or (l <= entry if buy else h >= entry)
            if touched:
                fill = o if market else (min(entry, o) if buy else max(entry, o))
                trade.update(status="FILLED", fill_time=_ts(close_ns), fill_price=float(fill))
                events.append({"type": "FILLED", "time": _ts(close_ns), "price": float(fill)})
                stop_hit = l <= trade["sl_current"] if buy else h >= trade["sl_current"]
                if stop_hit:
                    _close(trade, "LOSS", trade["sl_current"], close_ns, risk, cost, buy, events)
                    break
                continue
            beyond_tp = h >= tp if buy else l <= tp
            if beyond_tp:
                trade["status"] = "MISSED"
                trade["exit_time"] = _ts(close_ns)
                events.append({"type": "MISSED", "time": _ts(close_ns)})
                break
            continue

        # FILLED
        sl_now = trade["sl_current"]
        stop_hit = l <= sl_now if buy else h >= sl_now
        tp_hit = h >= tp if buy else l <= tp
        if stop_hit:
            label = "BE" if trade["be_moved"] else "LOSS"
            _close(trade, label, sl_now, close_ns, risk, cost, buy, events)
            break
        if tp_hit:
            _close(trade, "WIN", tp, close_ns, risk, cost, buy, events)
            break
        if exit_by_ns is not None and close_ns >= exit_by_ns:
            r_now = ((c - float(trade["fill_price"])) if buy else (float(trade["fill_price"]) - c)) / risk
            _close(trade, "WIN" if r_now - cost / risk > 0 else "LOSS", c, close_ns, risk, cost, buy, events)
            trade["exit_reason"] = "time"
            break
        best = (h - entry) if buy else (entry - l)
        for m in (1, 2):
            if best >= m * risk and m not in trade["milestones"]:
                trade["milestones"].append(m)
                events.append({"type": f"R{m}", "time": _ts(close_ns)})
        be = trade.get("be_at_r")
        if be and not trade["be_moved"] and best >= be * risk:
            trade["be_moved"] = True
            trade["sl_current"] = float(trade["fill_price"])
            events.append({"type": "BE_MOVED", "time": _ts(close_ns)})
    return events


def _close(trade, label, price, close_ns, risk, cost, buy, events):
    fill = float(trade["fill_price"])
    gross = ((price - fill) if buy else (fill - price)) / risk if risk else 0.0
    net = gross - (cost / risk if risk else 0.0)
    trade.update(status=label, exit_time=_ts(close_ns), exit_price=float(price),
                 r_gross=round(gross, 3), r_net=round(net, 3))
    events.append({"type": label, "time": _ts(close_ns), "price": float(price), "r": round(net, 3)})


def bars_from_frame(df: pd.DataFrame):
    """Iterator of (open_ns, close_ns, o, h, l, c) from an OHLC frame with close_time."""
    from .timeframes import to_ns
    on, cn = to_ns(df.index), to_ns(df["close_time"])
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    for i in range(len(df)):
        yield on[i], cn[i], float(o[i]), float(h[i]), float(l[i]), float(c[i])
