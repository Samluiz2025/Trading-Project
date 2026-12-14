"""Causal indicators (value at bar i uses bars <= i only). Vectorised, return numpy arrays."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(close: pd.Series, span: int) -> np.ndarray:
    return close.ewm(span=span, adjust=False).mean().to_numpy()


def true_range(df: pd.DataFrame) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    pc = c.shift()
    return pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, period: int = 14) -> np.ndarray:
    return true_range(df).ewm(alpha=1 / period, adjust=False).mean().to_numpy()


def rsi(close: pd.Series, period: int = 14) -> np.ndarray:
    d = close.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50).to_numpy()


def adx(df: pd.DataFrame, period: int = 14) -> np.ndarray:
    h, l = df["high"], df["low"]
    up, down = h.diff(), -l.diff()
    pdm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    mdm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    tr = true_range(df).ewm(alpha=1 / period, adjust=False).mean()
    pdi = 100 * pdm.ewm(alpha=1 / period, adjust=False).mean() / tr.replace(0, np.nan)
    mdi = 100 * mdm.ewm(alpha=1 / period, adjust=False).mean() / tr.replace(0, np.nan)
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / period, adjust=False).mean().fillna(0).to_numpy()


def swing_points(high: np.ndarray, low: np.ndarray, n: int):
    """
    Fractal swing highs/lows with `n` bars on each side.
    Returns (is_swing_high, is_swing_low) boolean arrays indexed by the swing
    bar. A swing at bar i is only KNOWN after bar i+n closes – callers must
    respect that confirmation delay.
    """
    size = len(high)
    sh = np.zeros(size, dtype=bool)
    sl = np.zeros(size, dtype=bool)
    if size < 2 * n + 1:
        return sh, sl
    for i in range(n, size - n):
        hw = high[i - n:i + n + 1]
        lw = low[i - n:i + n + 1]
        if high[i] == hw.max() and (hw[:n] < high[i]).all():
            sh[i] = True
        if low[i] == lw.min() and (lw[:n] > low[i]).all():
            sl[i] = True
    return sh, sl


def structure_from_swings(high: np.ndarray, low: np.ndarray, n: int) -> np.ndarray:
    """
    Market structure known at each bar (causal): +1 = higher highs & higher
    lows, -1 = lower highs & lower lows, 0 = mixed. Uses the last two
    CONFIRMED swing highs and lows.
    """
    sh, sl = swing_points(high, low, n)
    out = np.zeros(len(high), dtype=np.int8)
    highs: list[float] = []
    lows: list[float] = []
    for i in range(len(high)):
        j = i - n                    # swing at j is confirmed when bar i closes
        if j >= 0:
            if sh[j]:
                highs.append(high[j])
            if sl[j]:
                lows.append(low[j])
        if len(highs) >= 2 and len(lows) >= 2:
            if highs[-1] > highs[-2] and lows[-1] > lows[-2]:
                out[i] = 1
            elif highs[-1] < highs[-2] and lows[-1] < lows[-2]:
                out[i] = -1
    return out
