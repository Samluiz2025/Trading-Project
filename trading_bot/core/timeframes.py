"""
timeframes.py – candle handling shared by live trading and backtesting.

* All frames are indexed by the candle OPEN time in UTC and carry a
  `close_time` column (UTC). A candle may only be used once `close_time`
  has passed – this is what stops the engine from repainting.
* H4 and Daily candles are built in "server time" (New York 17:00 = 00:00),
  the convention used by MT4/MT5 brokers, so the levels match the charts you
  trade on. DST is handled automatically.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

OHLCV = ["open", "high", "low", "close", "volume"]
_NY = "America/New_York"
_SERVER_SHIFT = pd.Timedelta(hours=7)

INTERVAL_DELTA = {
    "1m": pd.Timedelta(minutes=1),
    "5m": pd.Timedelta(minutes=5),
    "15m": pd.Timedelta(minutes=15),
    "30m": pd.Timedelta(minutes=30),
    "1h": pd.Timedelta(hours=1),
    "4h": pd.Timedelta(hours=4),
    "1d": pd.Timedelta(days=1),
}


def normalize_ohlcv(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """Lower-case columns, UTC index, sorted, de-duplicated, with close_time."""
    out = df.copy()
    out.columns = [str(c).lower() for c in out.columns]
    if "volume" not in out.columns:
        out["volume"] = 0.0
    out = out[OHLCV].astype(float)
    idx = pd.to_datetime(out.index, utc=True)
    out.index = idx
    out = out[~out.index.duplicated(keep="last")].sort_index()
    out = out.dropna(subset=["open", "high", "low", "close"])
    out["close_time"] = out.index + INTERVAL_DELTA[interval]
    return out


def closed_only(df: Optional[pd.DataFrame], now: pd.Timestamp) -> Optional[pd.DataFrame]:
    """Drop candles that have not closed yet at `now` (UTC)."""
    if df is None or df.empty:
        return df
    return df[df["close_time"] <= now]


def _server_naive(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return idx.tz_convert(_NY).tz_localize(None) + _SERVER_SHIFT


def _server_to_utc(naive: pd.DatetimeIndex) -> pd.DatetimeIndex:
    ny = (naive - _SERVER_SHIFT).tz_localize(_NY, ambiguous="NaT", nonexistent="shift_forward")
    return ny.tz_convert("UTC")


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """
    Aggregate a lower-timeframe frame (with close_time) into `rule`
    ("1h", "4h" or "1D") using server-time buckets.
    The returned close_time is the bucket's nominal end, so the last bucket
    is only usable once it has really closed.
    """
    if df is None or df.empty:
        return pd.DataFrame(columns=OHLCV + ["close_time"])
    srv = _server_naive(df.index)
    bucket = srv.floor(rule)
    g = df[OHLCV].groupby(bucket)
    out = g.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    starts = pd.DatetimeIndex(out.index)
    open_utc = _server_to_utc(starts)
    close_utc = _server_to_utc(starts + pd.Timedelta(rule))
    out.index = open_utc
    out["close_time"] = close_utc
    out = out[~out.index.isna() & out["close_time"].notna()]
    # a bucket is complete only if the source data reaches its end
    last_src_close = df["close_time"].iloc[-1]
    out = out[out["close_time"] <= last_src_close]
    # drop weekend stubs (e.g. a 15-minute Sunday-open bucket that has no range)
    return out[out["high"] > out["low"]] if len(out) else out


def align_to(base_close: np.ndarray, htf_close: np.ndarray) -> np.ndarray:
    """
    For every base candle (by close time) return the index of the latest
    higher-timeframe candle that had CLOSED by then, or -1.
    """
    return np.searchsorted(htf_close, base_close, side="right") - 1


def to_ns(series_or_index) -> np.ndarray:
    """datetime64[ns] UTC values as int64 nanoseconds."""
    vals = pd.DatetimeIndex(series_or_index)
    if vals.tz is not None:
        vals = vals.tz_convert("UTC")
    # pandas 3 may infer us/s resolution from strings – pin to ns so arrays compare correctly
    return vals.as_unit("ns").asi8
