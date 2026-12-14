"""
strategy.py – the SMC model as ONE causal engine used by both the live
scanner and the backtester (so a backtest tests exactly what goes live).

Model (every step is a hard gate, not a score):
  1. Daily bias     EMA20 vs EMA50 on daily candles, daily swing structure not against it
  2. H4 alignment   H4 EMA20/50 not pointing against the daily bias
  3. Liquidity sweep  price trades beyond an H1 swing low/high or the previous
                      day's low/high and CLOSES back inside within a few M15 bars
  4. M15 BOS        after the sweep, an M15 close beyond the last confirmed M15 swing
  5. Entry          limit order at the order block (last opposite M15 candle before
                    the displacement); SL beyond the sweep extreme; TP at fixed RR or
                    the nearest opposing H1 liquidity
  6. Filters        active session, stop size sane vs ATR, costs <= 15% of risk

Only CLOSED candles are ever used. Higher-timeframe candles become visible
to an M15 bar only after they have closed.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..config import StrategyConfig, cost_for
from . import indicators as ind
from .timeframes import align_to, resample, to_ns

M15_NS = 15 * 60 * 10**9


@dataclass
class Bundle:
    """Closed candles for one symbol on all timeframes the model uses."""
    symbol: str
    m15: pd.DataFrame
    h1: pd.DataFrame
    h4: pd.DataFrame
    d: pd.DataFrame
    is_mock: bool = False
    is_stale: bool = False

    @staticmethod
    def from_m15(symbol: str, m15: pd.DataFrame) -> "Bundle":
        h1 = resample(m15, "1h")
        return Bundle(symbol, m15, h1, resample(m15, "4h"), resample(m15, "1D"))

    @staticmethod
    def from_base(symbol: str, base: pd.DataFrame, level_rule: str = "1h") -> "Bundle":
        """Generic: `base` = entry candles (e.g. M5), levels on `level_rule` (e.g. "15min")."""
        return Bundle(symbol, base, resample(base, level_rule), resample(base, "4h"), resample(base, "1D"))

    @staticmethod
    def from_m15_h1(symbol: str, m15: pd.DataFrame, h1: pd.DataFrame, **flags) -> "Bundle":
        return Bundle(symbol, m15, h1, resample(h1, "4h"), resample(h1, "1D"), **flags)


@dataclass
class Signal:
    symbol: str
    bias: str                 # BUY | SELL
    signal_time: str          # ISO UTC close time of the BOS candle
    entry: float
    sl: float
    tp: float
    rr: float
    risk: float
    cost: float
    expires_at: str
    score: int
    confidence: str
    confluences: list
    session: str
    sweep_kind: str
    sweep_level: float
    sweep_extreme: float
    bos_level: float
    ob_low: float
    ob_high: float
    daily_bias: str
    h4_bias: str
    atr_m15: float
    atr_h1: float
    adx: float
    rsi: float
    bar_index: int = -1
    signal_id: str = ""
    model: str = "sweep_bos"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class EngineState:
    symbol: str
    signals: list = field(default_factory=list)
    daily_bias: str = "NEUTRAL"
    h4_bias: str = "NEUTRAL"
    h1_bias: str = "RANGING"
    direction: Optional[str] = None
    waiting_setup: Optional[dict] = None     # sweep seen, waiting for BOS
    latest_price: Optional[float] = None
    last_bar_close: Optional[str] = None
    session: str = "Off-session"
    adx: float = 0.0
    rsi: float = 50.0
    atr_m15: float = 0.0
    atr_h1: float = 0.0
    reason: str = ""


_BIAS = {1: "BULLISH", -1: "BEARISH", 0: "NEUTRAL"}


def _iso(ns: int) -> str:
    return pd.Timestamp(ns, tz="UTC").isoformat()


def _label(score: int) -> str:
    if score >= 90:
        return "ELITE"
    if score >= 80:
        return "HIGH"
    if score >= 70:
        return "MEDIUM"
    return "LOW"


def session_flags(open_ns: np.ndarray, sessions) -> tuple[np.ndarray, np.ndarray]:
    """Per bar: in-session flag and session index (-1 = none). Uses each market's local clock."""
    idx = pd.DatetimeIndex(open_ns.astype("datetime64[ns]")).tz_localize("UTC")
    sess_id = np.full(len(open_ns), -1, dtype=np.int8)
    for s_i, (tz, start, end, _name) in enumerate(sessions):
        hours = idx.tz_convert(ZoneInfo(tz)).hour.to_numpy()
        hit = (hours >= start) & (hours < end) & (sess_id < 0)
        sess_id[hit] = s_i
    return sess_id >= 0, sess_id


def _daily_bias_series(d: pd.DataFrame, cfg: StrategyConfig) -> np.ndarray:
    if len(d) == 0:
        return np.zeros(0, dtype=np.int8)
    e20, e50 = ind.ema(d["close"], 20), ind.ema(d["close"], 50)
    st = ind.structure_from_swings(d["high"].to_numpy(), d["low"].to_numpy(), cfg.swing_strength)
    bias = np.where((e20 > e50) & (st >= 0), 1, np.where((e20 < e50) & (st <= 0), -1, 0)).astype(np.int8)
    bias[: max(cfg.min_daily_bars - 1, 0)] = 0
    return bias


def _ema_trend(df: pd.DataFrame) -> np.ndarray:
    if len(df) == 0:
        return np.zeros(0, dtype=np.int8)
    e20, e50 = ind.ema(df["close"], 20), ind.ema(df["close"], 50)
    return np.sign(e20 - e50).astype(np.int8)


def _confirmed_swings(df: pd.DataFrame, n: int):
    """[(confirm_close_ns, level, formed_ns)] for swing highs and swing lows."""
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    sh, sl = ind.swing_points(h, l, n)
    close_ns = to_ns(df["close_time"])
    open_ns = to_ns(df.index)
    highs = [(close_ns[i + n], float(h[i]), open_ns[i]) for i in np.flatnonzero(sh) if i + n < len(h)]
    lows = [(close_ns[i + n], float(l[i]), open_ns[i]) for i in np.flatnonzero(sl) if i + n < len(l)]
    return highs, lows


def _session_range_events(m15: pd.DataFrame, tz: str, start_h: int, end_h: int, label: str, ttl_ns: int):
    """High/low of a local-time window each day; usable from the window's end (local clock, DST-aware)."""
    local = m15.index.tz_convert(ZoneInfo(tz))
    mask = (local.hour >= start_h) & (local.hour < end_h)
    if not mask.any():
        return [], []
    sub = m15[mask]
    days = pd.Index(local[mask].date, name="day")
    agg = sub.groupby(days).agg(high=("high", "max"), low=("low", "min"), n=("close", "size"))
    lows, highs = [], []
    for day, r in agg.iterrows():
        if r["n"] < 4:                   # need at least an hour of candles to call it a range
            continue
        act = pd.Timestamp(day).tz_localize(ZoneInfo(tz)) + pd.Timedelta(hours=end_h)
        act_ns = act.tz_convert("UTC").value
        lows.append((act_ns, float(r["low"]), f"{label} low", act_ns + ttl_ns))
        highs.append((act_ns, float(r["high"]), f"{label} high", act_ns + ttl_ns))
    return lows, highs


def liquidity_events(m15, h1, d, cfg: StrategyConfig):
    """Liquidity pools as (activation_ns, level, kind, expiry_ns), sorted by activation."""
    max_age = cfg.level_max_age_hours * 3600 * 10**9
    ttl = cfg.session_level_ttl_hours * 3600 * 10**9
    lows, highs = [], []
    src = {x.lower() for x in cfg.liquidity}
    if "h1_swing" in src:
        h1_highs, h1_lows = _confirmed_swings(h1, cfg.swing_strength)
        lows += [(t, lv, "H1 swing low", t + max_age) for t, lv, _ in h1_lows]
        highs += [(t, lv, "H1 swing high", t + max_age) for t, lv, _ in h1_highs]
    if "prev_day" in src and cfg.use_previous_day_levels and len(d):
        d_close_ns = to_ns(d["close_time"])
        for k in range(len(d)):
            lows.append((d_close_ns[k], float(d["low"].iloc[k]), "Previous day low", d_close_ns[k] + max_age))
            highs.append((d_close_ns[k], float(d["high"].iloc[k]), "Previous day high", d_close_ns[k] + max_age))
    if "asian_range" in src:
        lo, hi = _session_range_events(m15, "Europe/London", 0, 7, "Asian range", ttl)
        lows += lo
        highs += hi
    if "london_range" in src:
        lo, hi = _session_range_events(m15, "Europe/London", 7, 12, "London range", ttl)
        lows += lo
        highs += hi
    lows.sort(key=lambda x: x[0])
    highs.sort(key=lambda x: x[0])
    return lows, highs


def _dealing_range_mid(d: pd.DataFrame, n: int = 20) -> np.ndarray:
    """Middle of the last n CLOSED daily candles' range (premium above, discount below)."""
    if len(d) == 0:
        return np.zeros(0)
    hi = d["high"].rolling(n, min_periods=min(5, n)).max()
    lo = d["low"].rolling(n, min_periods=min(5, n)).min()
    return ((hi + lo) / 2).to_numpy()


def _make_id(symbol: str, bias: str, ns: int) -> str:
    return hashlib.sha1(f"{symbol}|{bias}|{ns}".encode()).hexdigest()[:16]


def run(bundle: Bundle, cfg: StrategyConfig, start_ns: Optional[int] = None) -> EngineState:
    """
    Walk every closed M15 bar in order and return all signals plus the state
    at the last bar. `start_ns`: only emit signals for bars closing after it
    (history before it is still used to build state).
    """
    sym = bundle.symbol.upper()
    m15, h1, h4, d = bundle.m15, bundle.h1, bundle.h4, bundle.d
    state = EngineState(symbol=sym)
    if m15 is None or len(m15) < 60 or h1 is None or len(h1) < 60 or d is None or len(d) < 5:
        state.reason = "Insufficient history"
        return state

    o, h, l, c = (m15[k].to_numpy() for k in ("open", "high", "low", "close"))
    m_close = to_ns(m15["close_time"])
    m_open = to_ns(m15.index)
    n_bars = len(m15)

    # ── higher-timeframe features, aligned by CLOSE time ────────────────────
    d_bias = _daily_bias_series(d, cfg)
    d_idx = align_to(m_close, to_ns(d["close_time"]))
    h4_tr = _ema_trend(h4)
    h4_idx = align_to(m_close, to_ns(h4["close_time"])) if len(h4) else np.full(n_bars, -1)
    h1_idx = align_to(m_close, to_ns(h1["close_time"]))
    h1_atr = ind.atr(h1)
    h1_adx = ind.adx(h1)
    h1_rsi = ind.rsi(h1["close"])
    h1_struct = ind.structure_from_swings(h1["high"].to_numpy(), h1["low"].to_numpy(), cfg.swing_strength)
    h1_hi_arr, h1_lo_arr = h1["high"].to_numpy(), h1["low"].to_numpy()
    m_atr = ind.atr(m15)
    if cfg.sessions:
        in_sess, sess_id = session_flags(m_open, cfg.sessions)
    else:                                     # no session filter: every hour counts
        in_sess, sess_id = np.ones(n_bars, dtype=bool), np.full(n_bars, -1, dtype=np.int8)

    low_events, high_events = liquidity_events(m15, h1, d, cfg)
    d_mid = _dealing_range_mid(d, cfg.discount_lookback_days)

    h1_highs, h1_lows = _confirmed_swings(h1, cfg.swing_strength)
    m_highs, m_lows = _confirmed_swings(m15, cfg.swing_strength)

    ptr = {"lo": 0, "hi": 0, "mh": 0, "ml": 0, "h1h": 0, "h1l": 0}
    active_lo: list[dict] = []
    active_hi: list[dict] = []
    last_m_high = last_m_low = None
    h1_high_levels: list[tuple] = []   # (formed_ns, level) confirmed so far – for structure TP
    h1_low_levels: list[tuple] = []
    setup = {"BUY": None, "SELL": None}
    signals: list[Signal] = []

    for k in range(n_bars):
        t_open, t_close = m_open[k], m_close[k]

        # activate liquidity confirmed before this bar opened
        while ptr["lo"] < len(low_events) and low_events[ptr["lo"]][0] <= t_open:
            t, lv, kind, exp = low_events[ptr["lo"]]
            active_lo.append({"level": lv, "kind": kind, "t": t, "exp": exp, "breach": -1, "ext": lv})
            ptr["lo"] += 1
        while ptr["hi"] < len(high_events) and high_events[ptr["hi"]][0] <= t_open:
            t, lv, kind, exp = high_events[ptr["hi"]]
            active_hi.append({"level": lv, "kind": kind, "t": t, "exp": exp, "breach": -1, "ext": lv})
            ptr["hi"] += 1
        # M15 swings confirmed up to and including this bar's close
        while ptr["mh"] < len(m_highs) and m_highs[ptr["mh"]][0] <= t_close:
            last_m_high = m_highs[ptr["mh"]][1]
            ptr["mh"] += 1
        while ptr["ml"] < len(m_lows) and m_lows[ptr["ml"]][0] <= t_close:
            last_m_low = m_lows[ptr["ml"]][1]
            ptr["ml"] += 1
        while ptr["h1h"] < len(h1_highs) and h1_highs[ptr["h1h"]][0] <= t_close:
            h1_high_levels.append((h1_highs[ptr["h1h"]][2], h1_highs[ptr["h1h"]][1]))
            ptr["h1h"] += 1
        while ptr["h1l"] < len(h1_lows) and h1_lows[ptr["h1l"]][0] <= t_close:
            h1_low_levels.append((h1_lows[ptr["h1l"]][2], h1_lows[ptr["h1l"]][1]))
            ptr["h1l"] += 1

        di, hi4, hi1 = d_idx[k], h4_idx[k], h1_idx[k]
        bias = int(d_bias[di]) if di >= 0 else 0
        h4t = int(h4_tr[hi4]) if hi4 >= 0 else 0
        want = None
        if bias == 1 and (not cfg.require_h4_alignment or h4t != -1):
            want = "BUY"
        elif bias == -1 and (not cfg.require_h4_alignment or h4t != 1):
            want = "SELL"
        allowed = {"BUY", "SELL"} if not cfg.require_bias else ({want} if want else set())

        # ── sweeps: update every level, both sides ─────────────────────────
        swept_lo = _update_levels(active_lo, k, l[k], c[k], "low", cfg.sweep_reclaim_bars, t_open)
        swept_hi = _update_levels(active_hi, k, h[k], c[k], "high", cfg.sweep_reclaim_bars, t_open)

        if swept_lo and "BUY" in allowed and last_m_high is not None:
            best = min(swept_lo, key=lambda s: s["ext"])
            setup["BUY"] = {"bar": k, "ext": best["ext"], "level": best["level"], "kind": best["kind"],
                            "bos": last_m_high, "deadline": k + cfg.bos_window_bars,
                            "start": max(best["breach"], 0) if best["breach"] >= 0 else k}
        if swept_hi and "SELL" in allowed and last_m_low is not None:
            best = max(swept_hi, key=lambda s: s["ext"])
            setup["SELL"] = {"bar": k, "ext": best["ext"], "level": best["level"], "kind": best["kind"],
                             "bos": last_m_low, "deadline": k + cfg.bos_window_bars,
                             "start": max(best["breach"], 0) if best["breach"] >= 0 else k}

        for side in ("BUY", "SELL"):
            s = setup[side]
            if s is None:
                continue
            if side not in allowed:
                setup[side] = None
                continue
            if k > s["bar"]:
                if (side == "BUY" and l[k] < s["ext"]) or (side == "SELL" and h[k] > s["ext"]):
                    setup[side] = None          # sweep extreme taken out – liquidity grab failed
                    continue
            bos = c[k] > s["bos"] if side == "BUY" else c[k] < s["bos"]
            if bos:
                setup[side] = None
                if start_ns is not None and t_close <= start_ns:
                    continue
                if not in_sess[k]:
                    continue
                mid = float(d_mid[di]) if di >= 0 and not np.isnan(d_mid[di]) else None
                sig = _build_signal(sym, side, k, s, o, h, l, c, m_close, m_atr, h1_atr, h1_adx, h1_rsi,
                                    hi1, bias, h4t, sess_id, cfg, h1_high_levels, h1_low_levels,
                                    h1_hi_arr, h1_lo_arr, mid)
                if sig is not None and sig.score >= cfg.min_score:
                    signals.append(sig)
            elif k >= s["deadline"]:
                setup[side] = None

    # ── state at the last closed bar (dashboard) ───────────────────────────
    k = n_bars - 1
    di, hi4, hi1 = d_idx[k], h4_idx[k], h1_idx[k]
    state.signals = signals
    state.daily_bias = _BIAS[int(d_bias[di])] if di >= 0 else "NEUTRAL"
    state.h4_bias = _BIAS[int(h4_tr[hi4])] if hi4 >= 0 else "NEUTRAL"
    state.h1_bias = _BIAS[int(h1_struct[hi1])] if hi1 >= 0 else "NEUTRAL"
    state.direction = want
    ws = setup.get(want) if want else None
    if ws:
        state.waiting_setup = {"bias": want, "sweep_kind": ws["kind"], "sweep_level": ws["level"],
                               "sweep_extreme": ws["ext"], "bos_level": ws["bos"],
                               "bars_left": int(ws["deadline"] - k)}
    state.latest_price = float(c[k])
    state.last_bar_close = _iso(m_close[k])
    state.session = cfg.sessions[sess_id[k]][3] if sess_id[k] >= 0 else "Off-session"
    if hi1 >= 0:
        state.adx, state.rsi, state.atr_h1 = float(h1_adx[hi1]), float(h1_rsi[hi1]), float(h1_atr[hi1])
    state.atr_m15 = float(m_atr[k])
    if want is None:
        state.reason = "Daily bias neutral or H4 against it"
    elif ws:
        state.reason = f"{ws['kind']} swept – waiting for M15 break of structure"
    else:
        state.reason = "Bias set – waiting for a liquidity sweep"
    return state


def _update_levels(levels: list, k: int, extreme: float, close: float, side: str,
                   reclaim_bars: int, t_open: int) -> list:
    """Advance sweep state of each level; return the levels swept (reclaimed) on this bar."""
    swept, keep = [], []
    for lv in levels:
        if t_open > lv["exp"]:
            continue
        beyond = extreme < lv["level"] if side == "low" else extreme > lv["level"]
        back_inside = close > lv["level"] if side == "low" else close < lv["level"]
        if lv["breach"] < 0:
            if beyond:
                if back_inside:
                    lv["ext"] = extreme
                    lv["breach"] = k
                    swept.append(lv)
                    continue
                lv["breach"], lv["ext"] = k, extreme
            keep.append(lv)
        else:
            lv["ext"] = min(lv["ext"], extreme) if side == "low" else max(lv["ext"], extreme)
            if back_inside:
                swept.append(lv)
            elif k - lv["breach"] < reclaim_bars:
                keep.append(lv)
            # else: price accepted beyond the level – it is gone, no sweep
    levels[:] = keep
    return swept


def _build_signal(sym, side, k, s, o, h, l, c, m_close, m_atr, h1_atr, h1_adx, h1_rsi, hi1,
                  bias, h4t, sess_id, cfg: StrategyConfig, h1_high_levels, h1_low_levels,
                  h1_hi_arr, h1_lo_arr, d_mid: Optional[float] = None) -> Optional[Signal]:
    buy = side == "BUY"
    lo_j = max(s["start"] - 2, 0)
    ob = None
    for j in range(k - 1, lo_j - 1, -1):           # last opposite candle before the displacement
        if (buy and c[j] < o[j]) or (not buy and c[j] > o[j]):
            ob = j
            break
    real_ob = ob is not None
    if ob is None:
        ob = s["bar"]
    ob_low, ob_high = float(l[ob]), float(h[ob])
    if cfg.entry_mode == "fvg":
        # middle of the most recent fair-value gap left by the displacement
        gap = None
        for j in range(k - 1, max(s["bar"], 1) - 1, -1):
            if buy and l[j + 1] > h[j - 1]:
                gap = (h[j - 1], l[j + 1])
                break
            if not buy and h[j + 1] < l[j - 1]:
                gap = (h[j + 1], l[j - 1])
                break
        if gap is None:
            return None
        entry = (gap[0] + gap[1]) / 2
    elif cfg.entry_mode == "ob_mid":
        entry = (ob_low + ob_high) / 2
    else:
        entry = ob_high if buy else ob_low
    atr15 = float(m_atr[k])
    atr1 = float(h1_atr[hi1]) if hi1 >= 0 else atr15 * 4
    if buy:
        if entry >= c[k]:
            entry = float(c[k])
        sl = s["ext"] - cfg.sl_buffer_atr * atr15
        risk = entry - sl
    else:
        if entry <= c[k]:
            entry = float(c[k])
        sl = s["ext"] + cfg.sl_buffer_atr * atr15
        risk = sl - entry
    if risk <= 0 or risk < cfg.min_risk_atr * atr15 or risk > cfg.max_risk_atr_h1 * atr1:
        return None
    cost = cost_for(sym, entry)
    if cost / risk > cfg.max_cost_fraction:
        return None
    if cfg.require_discount:
        if d_mid is None or (buy and entry > d_mid) or (not buy and entry < d_mid):
            return None

    if cfg.tp_mode == "structure":
        recent = m_close[k] - 10 * 86400 * 10**9
        if buy:
            cands = [lv for t, lv in h1_high_levels if t >= recent and lv > c[k]]
            tp = min(cands) if cands else None
        else:
            cands = [lv for t, lv in h1_low_levels if t >= recent and lv < c[k]]
            tp = max(cands) if cands else None
        if tp is None:
            return None
        rr = abs(tp - entry) / risk
        if rr < cfg.target_rr:
            return None
    else:
        tp = entry + cfg.target_rr * risk if buy else entry - cfg.target_rr * risk
        rr = cfg.target_rr

    # tighter stop, same target: the higher-timeframe move is worth more R on a smaller stop
    if cfg.stop_fraction < 1.0:
        risk = risk * cfg.stop_fraction
        sl = entry - risk if buy else entry + risk
        if cost / risk > cfg.max_cost_fraction:
            return None
        rr = abs(tp - entry) / risk

    # ── score: ranking/display only ─────────────────────────────────────────
    conf = ["Daily Bias Aligned"]
    score = 20 + 20 + 20                     # bias, sweep, BOS are mandatory
    if (buy and h4t == 1) or (not buy and h4t == -1):
        score += 10
        conf.append("H4 Bias Aligned")
    else:
        score += 5
        conf.append("H4 Neutral")
    conf += [f"Liquidity Sweep ({s['kind']})", "M15 BOS Confirmed"]
    if real_ob:
        score += 10
        conf.append("Order Block Entry")
    fvg = any((buy and l[j + 1] > h[j - 1]) or (not buy and h[j + 1] < l[j - 1])
              for j in range(max(s["bar"], 1), k))
    if fvg:
        score += 5
        conf.append("FVG in Displacement")
    adx = float(h1_adx[hi1]) if hi1 >= 0 else 0.0
    if adx >= 20:
        score += 5
        conf.append(f"ADX {adx:.0f}")
    if hi1 >= 0:
        lo24 = float(np.min(h1_lo_arr[max(0, hi1 - 23): hi1 + 1]))
        hi24 = float(np.max(h1_hi_arr[max(0, hi1 - 23): hi1 + 1]))
        mid = (lo24 + hi24) / 2
        if (buy and entry <= mid) or (not buy and entry >= mid):
            score += 5
            conf.append("Discount Entry" if buy else "Premium Entry")
    score += 5
    session = cfg.sessions[sess_id[k]][3] if sess_id[k] >= 0 else ("Any" if not cfg.sessions else "Off-session")
    conf += [f"Session: {session}", f"RR 1:{rr:.1f}"]

    t = int(m_close[k])
    expires = t + cfg.order_expiry_bars * cfg.base_minutes * 60 * 10**9
    digits = 5 if abs(entry) < 50 else (3 if abs(entry) < 1000 else 2)
    return Signal(
        symbol=sym, bias=side, signal_time=_iso(t),
        entry=round(entry, digits), sl=round(sl, digits), tp=round(tp, digits), rr=round(rr, 2),
        risk=risk, cost=cost, expires_at=_iso(expires), score=min(score, 100),
        confidence=_label(min(score, 100)), confluences=conf, session=session,
        sweep_kind=s["kind"], sweep_level=s["level"], sweep_extreme=s["ext"], bos_level=s["bos"],
        ob_low=ob_low, ob_high=ob_high, daily_bias=_BIAS[bias], h4_bias=_BIAS[h4t],
        atr_m15=atr15, atr_h1=atr1, adx=adx, rsi=float(h1_rsi[hi1]) if hi1 >= 0 else 50.0,
        bar_index=k, signal_id=_make_id(sym, side, t), model=cfg.model,
    )


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
