"""Load historical candles from CSV files (one file per symbol)."""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from ..core.instrument_universe import normalize_instrument_symbol
from ..core.strategy import Bundle
from ..core.timeframes import normalize_ohlcv

_INTERVAL_FROM_NAME = re.compile(r"_(1m|5m|15m|1h)\b", re.I)


def load_csv(path: str | Path, interval: str = "15m") -> pd.DataFrame:
    """
    Accepts `datetime|time|date,open,high,low,close[,volume|tick_volume]`.
    Timestamps without a timezone are treated as UTC.
    """
    raw = pd.read_csv(path)
    cols = {c.lower(): c for c in raw.columns}
    tcol = next((cols[c] for c in ("datetime", "time", "date", "timestamp") if c in cols), raw.columns[0])
    raw = raw.rename(columns={tcol: "t"})
    if "tick_volume" in [c.lower() for c in raw.columns] and "volume" not in [c.lower() for c in raw.columns]:
        raw = raw.rename(columns={cols["tick_volume"]: "volume"})
    raw.index = pd.to_datetime(raw["t"], utc=True)
    df = normalize_ohlcv(raw.drop(columns=["t"]), interval)
    if interval != "15m":
        from ..core.timeframes import OHLCV
        df = (df[OHLCV].resample("15min", label="left", closed="left")
              .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
              .dropna())
        df = normalize_ohlcv(df, "15m")
    return df


def load_folder(folder: str | Path, symbols: list[str] | None = None) -> dict[str, Bundle]:
    """Every `<SYMBOL>_15m.csv` / `<SYMBOL>_1m.csv` / `<SYMBOL>.csv` in a folder -> Bundles."""
    out: dict[str, Bundle] = {}
    wanted = {normalize_instrument_symbol(s) for s in symbols} if symbols else None
    for p in sorted(Path(folder).glob("*.csv")):
        sym = normalize_instrument_symbol(p.stem.split("_")[0])
        if wanted and sym not in wanted:
            continue
        m = _INTERVAL_FROM_NAME.search(p.stem)
        interval = m.group(1).lower() if m else "15m"
        if interval == "1h":
            continue
        m15 = load_csv(p, interval)
        out[sym] = Bundle.from_m15(sym, m15)
    return out
