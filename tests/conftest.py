import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def synthetic_m15(days: int = 160, seed: int = 3, base: float = 1.10, drift: float = 0.0) -> pd.DataFrame:
    """Deterministic trending random walk with FX-like weekly sessions (no weekend bars)."""
    from trading_bot.core.timeframes import normalize_ohlcv

    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-05 00:00", periods=days * 96, freq="15min", tz="UTC")
    ny = idx.tz_convert("America/New_York")
    open_mkt = ~((ny.day_of_week == 5) | ((ny.day_of_week == 4) & (ny.hour >= 17)) | ((ny.day_of_week == 6) & (ny.hour < 17)))
    idx = idx[open_mkt]
    n = len(idx)
    regime = np.sin(np.arange(n) / 2500.0) * 0.00012 + drift
    ret = rng.normal(regime, 0.0006, n)
    c = base * np.exp(np.cumsum(ret))
    o = np.r_[c[0], c[:-1]]
    wick = np.abs(rng.normal(0, 0.0004, (2, n))) * c
    h = np.maximum(o, c) + wick[0]
    l = np.minimum(o, c) - wick[1]
    df = pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": 100.0}, index=idx)
    return normalize_ohlcv(df, "15m")


@pytest.fixture(scope="session")
def m15():
    return synthetic_m15()


@pytest.fixture()
def tmp_store(tmp_path):
    from trading_bot.core.store import Store
    return Store(tmp_path / "test.db")
