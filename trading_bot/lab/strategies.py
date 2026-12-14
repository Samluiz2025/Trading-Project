"""
strategies.py – a library of very different, well-known strategy families,
each written as a causal signal generator: generator(bundle, **params) ->
list of signal dicts that the shared order lifecycle can trade.

Every default below is a textbook value chosen BEFORE testing – they are
not tuned. The parameter grids exist only to check robustness.
"""
from __future__ import annotations

import hashlib
from typing import Callable, Optional
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..config import Settings, cost_for
from ..core import indicators as ind
from ..core import strategy as engine
from ..core.models import model_config
from ..core.strategy import Bundle
from ..core.timeframes import align_to, to_ns

H = 3600 * 10**9
M15 = 15 * 60 * 10**9
MAX_COST_FRACTION = 0.15


def _iso(ns: int) -> str:
    return pd.Timestamp(int(ns), tz="UTC").isoformat()


def _sig(sym: str, bias: str, close_ns: int, entry: float, sl: float, rr: float, model: str,
         order: str = "market", expiry_ns: Optional[int] = None, exit_by_ns: Optional[int] = None,
         tp: Optional[float] = None, note: str = "") -> Optional[dict]:
    buy = bias == "BUY"
    risk = (entry - sl) if buy else (sl - entry)
    if not np.isfinite(risk) or risk <= 0:
        return None
    cost = cost_for(sym, entry)
    if cost / risk > MAX_COST_FRACTION:
        return None
    if tp is None:
        tp = entry + rr * risk if buy else entry - rr * risk
    rr_eff = abs(tp - entry) / risk
    d = 5 if abs(entry) < 50 else (3 if abs(entry) < 1000 else 2)
    entry, sl, tp = round(float(entry), d), round(float(sl), d), round(float(tp), d)
    sid = hashlib.sha1(f"{model}|{sym}|{bias}|{close_ns}".encode()).hexdigest()[:16]
    return {
        "symbol": sym, "bias": bias, "signal_time": _iso(close_ns), "entry": float(entry), "sl": float(sl),
        "tp": float(tp), "rr": round(rr_eff, 2), "risk": float(risk), "cost": cost, "order": order,
        "expires_at": _iso(expiry_ns if expiry_ns else close_ns + M15),
        "exit_by": _iso(exit_by_ns) if exit_by_ns else None,
        "signal_id": sid, "model": model, "score": 70, "confidence": "MEDIUM",
        "confluences": [note] if note else [], "session": "",
    }


def _daily_bias_for(frame: pd.DataFrame, b: Bundle) -> np.ndarray:
    """Daily bias (+1/-1/0) known at each candle's close of `frame`."""
    bias = engine._daily_bias_series(b.d, Settings().strategy)
    idx = align_to(to_ns(frame["close_time"]), to_ns(b.d["close_time"]))
    return np.where(idx >= 0, bias[np.clip(idx, 0, None)], 0)


# ── 1. Donchian channel breakout (trend-following) ─────────────────────────
def donchian(b: Bundle, n: int = 48, rr: float = 2.0, atr_mult: float = 2.0, trend: bool = True,
             stop_frac: float = 1.0, model: str = "donchian") -> list:
    """H1 close breaks the highest high / lowest low of the previous n hours.
    stop_frac < 1 tightens the stop but keeps the target price (rr x the full ATR stop)."""
    f = b.h1
    c, h, l = f["close"], f["high"], f["low"]
    hh, ll = h.rolling(n).max().shift(1), l.rolling(n).min().shift(1)
    atr, bias, t = ind.atr(f), _daily_bias_for(f, b), to_ns(f["close_time"])
    out = []
    cv, hhv, llv = c.to_numpy(), hh.to_numpy(), ll.to_numpy()
    for k in range(n + 1, len(f)):
        long_ = cv[k] > hhv[k] and cv[k - 1] <= hhv[k - 1]
        short = cv[k] < llv[k] and cv[k - 1] >= llv[k - 1]
        full = atr_mult * atr[k]
        if long_ and (not trend or bias[k] == 1):
            out.append(_sig(b.symbol, "BUY", t[k], cv[k], cv[k] - full * stop_frac, rr, model, tp=cv[k] + rr * full))
        elif short and (not trend or bias[k] == -1):
            out.append(_sig(b.symbol, "SELL", t[k], cv[k], cv[k] + full * stop_frac, rr, model, tp=cv[k] - rr * full))
    return [x for x in out if x]


def donchian_tight(b: Bundle, stop_frac: float = 0.25, **kw) -> list:
    """Donchian breakout with a quarter of the stop and the same target (2R -> 8R)."""
    return donchian(b, stop_frac=stop_frac, model="donchian_tight", **kw)


# ── 2. EMA pullback in a trend ─────────────────────────────────────────────
def ema_pullback(b: Bundle, rr: float = 2.0, touch: int = 50) -> list:
    """Daily + H1 trend up, price dips to the H1 EMA, then a bullish candle closes back above EMA20."""
    f = b.h1
    o, h, l, c = (f[x].to_numpy() for x in ("open", "high", "low", "close"))
    e20, e50 = ind.ema(f["close"], 20), ind.ema(f["close"], 50)
    et = e20 if touch == 20 else e50
    atr, bias, t = ind.atr(f), _daily_bias_for(f, b), to_ns(f["close_time"])
    out = []
    for k in range(60, len(f)):
        lo4, hi4 = l[k - 3:k + 1].min(), h[k - 3:k + 1].max()
        if bias[k] == 1 and e20[k] > e50[k] and lo4 <= et[k] and c[k] > e20[k] and c[k] > o[k] and c[k - 1] <= e20[k - 1]:
            sl = l[k - 5:k + 1].min() - 0.2 * atr[k]
            if 0.5 * atr[k] <= c[k] - sl <= 3 * atr[k]:
                out.append(_sig(b.symbol, "BUY", t[k], c[k], sl, rr, "ema_pullback"))
        elif bias[k] == -1 and e20[k] < e50[k] and hi4 >= et[k] and c[k] < e20[k] and c[k] < o[k] and c[k - 1] >= e20[k - 1]:
            sl = h[k - 5:k + 1].max() + 0.2 * atr[k]
            if 0.5 * atr[k] <= sl - c[k] <= 3 * atr[k]:
                out.append(_sig(b.symbol, "SELL", t[k], c[k], sl, rr, "ema_pullback"))
    return [x for x in out if x]


def _local(frame: pd.DataFrame, tz: str):
    idx = frame.index.tz_convert(ZoneInfo(tz))
    return idx, idx.hour * 60 + idx.minute, np.asarray(idx.date)


def _day_breakout(b: Bundle, tz: str, rng: tuple, window: tuple, exit_min: int, model: str,
                  rr: float, stop: str, bias_filter: bool) -> list:
    """Generic 'range then breakout' for one session per local day (minutes after local midnight)."""
    f = b.m15
    idx, mins, days = _local(f, tz)
    o, h, l, c = (f[x].to_numpy() for x in ("open", "high", "low", "close"))
    t = to_ns(f["close_time"])
    bias = _daily_bias_for(f, b) if bias_filter else None
    out = []
    for day in np.unique(days):
        sel = np.flatnonzero(days == day)
        r_idx = sel[(mins[sel] >= rng[0]) & (mins[sel] < rng[1])]
        w_idx = sel[(mins[sel] >= window[0]) & (mins[sel] < window[1])]
        if len(r_idx) < (rng[1] - rng[0]) // 15 * 0.75 or not len(w_idx):
            continue
        hi, lo = h[r_idx].max(), l[r_idx].min()
        mid = (hi + lo) / 2
        exit_ns = pd.Timestamp(day).tz_localize(ZoneInfo(tz)).value + exit_min * 60 * 10**9
        for k in w_idx:
            if c[k] > hi and (not bias_filter or bias[k] == 1):
                sl = mid if stop == "mid" else lo
                out.append(_sig(b.symbol, "BUY", t[k], c[k], sl, rr, model, exit_by_ns=exit_ns))
                break
            if c[k] < lo and (not bias_filter or bias[k] == -1):
                sl = mid if stop == "mid" else hi
                out.append(_sig(b.symbol, "SELL", t[k], c[k], sl, rr, model, exit_by_ns=exit_ns))
                break
    return [x for x in out if x]


# ── 3. London breakout of the Asian range ──────────────────────────────────
def london_breakout(b: Bundle, rr: float = 2.0, stop: str = "mid", bias: bool = False) -> list:
    """Asian range 00:00-07:00 London; first M15 close beyond it 07:00-10:00; flat by 17:00 London."""
    return _day_breakout(b, "Europe/London", (0, 7 * 60), (7 * 60, 10 * 60), 17 * 60, "london_breakout", rr, stop, bias)


# ── 4. New York opening-range breakout ─────────────────────────────────────
def ny_orb(b: Bundle, rr: float = 2.0, stop: str = "opposite", bias: bool = False) -> list:
    """Range 09:30-10:30 New York; first M15 close beyond it until 13:00; flat by 16:00 New York."""
    return _day_breakout(b, "America/New_York", (9 * 60 + 30, 10 * 60 + 30), (10 * 60 + 30, 13 * 60), 16 * 60,
                         "ny_orb", rr, stop, bias)


# ── 5. RSI(2) pullback (short-term mean reversion inside a trend) ──────────
def rsi2(b: Bundle, threshold: float = 10, rr: float = 1.0, atr_mult: float = 2.0) -> list:
    """Daily trend up and H1 RSI(2) < threshold -> buy; mirror for shorts; 24h time stop."""
    f = b.h1
    c = f["close"].to_numpy()
    r2 = ind.rsi(f["close"], 2)
    atr, bias, t = ind.atr(f), _daily_bias_for(f, b), to_ns(f["close_time"])
    out = []
    for k in range(20, len(f)):
        if bias[k] == 1 and r2[k] < threshold and r2[k - 1] >= threshold:
            out.append(_sig(b.symbol, "BUY", t[k], c[k], c[k] - atr_mult * atr[k], rr, "rsi2", exit_by_ns=t[k] + 24 * H))
        elif bias[k] == -1 and r2[k] > 100 - threshold and r2[k - 1] <= 100 - threshold:
            out.append(_sig(b.symbol, "SELL", t[k], c[k], c[k] + atr_mult * atr[k], rr, "rsi2", exit_by_ns=t[k] + 24 * H))
    return [x for x in out if x]


# ── 6. Bollinger-band fade in a range ──────────────────────────────────────
def bb_fade(b: Bundle, adx_max: float = 20, sd: float = 2.0) -> list:
    """H1 ADX below adx_max (no trend); close outside the band -> fade back to the 20-period mean."""
    f = b.h1
    c = f["close"]
    mean, std = c.rolling(20).mean(), c.rolling(20).std()
    adx, atr, t = ind.adx(f), ind.atr(f), to_ns(f["close_time"])
    cv, mv, sv = c.to_numpy(), mean.to_numpy(), std.to_numpy()
    out = []
    for k in range(40, len(f)):
        if adx[k] >= adx_max or not np.isfinite(sv[k]):
            continue
        if cv[k] < mv[k] - sd * sv[k] and cv[k - 1] >= mv[k - 1] - sd * sv[k - 1]:
            s = _sig(b.symbol, "BUY", t[k], cv[k], cv[k] - 1.5 * atr[k], 0, "bb_fade", tp=mv[k], exit_by_ns=t[k] + 24 * H)
        elif cv[k] > mv[k] + sd * sv[k] and cv[k - 1] <= mv[k - 1] + sd * sv[k - 1]:
            s = _sig(b.symbol, "SELL", t[k], cv[k], cv[k] + 1.5 * atr[k], 0, "bb_fade", tp=mv[k], exit_by_ns=t[k] + 24 * H)
        else:
            continue
        if s and s["rr"] >= 0.5:
            out.append(s)
    return out


# ── 7. SMC models of the main engine ───────────────────────────────────────
def smc(model: str) -> Callable:
    def gen(b: Bundle, **overrides) -> list:
        cfg = model_config(model, **overrides)
        return [s.to_dict() for s in engine.run(b, cfg).signals]
    gen.__name__ = model
    return gen
