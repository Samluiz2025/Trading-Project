"""
build_gold_history.py – build multi-year XAUUSD 15-minute candles from free
Dukascopy spot-gold tick data published on GitHub (MIT licence,
github.com/Touhid-HZ/xauusd-tick-data-<year>). This is the data the
walk-forward report uses.

  python tools/build_gold_history.py --years 2023 2024 2025 2026 --out data/gold

Downloads ~10 MB per week of ticks (about 500 MB per year) and keeps only the
candles. Bid prices, UTC.
"""
from __future__ import annotations

import argparse
import io
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

import pandas as pd

RAW = "https://raw.githubusercontent.com/Touhid-HZ/xauusd-tick-data-{y}/main/data/tick/XAUUSD_{y}_w{w:02d}.csv.gz"


def week_to_m15(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), compression="gzip", usecols=["timestamp", "bid"])
    ts = pd.to_datetime(df["timestamp"], format="%Y-%m-%d %H:%M:%S.%f", utc=True)
    g = pd.Series(df["bid"].to_numpy(), index=ts).resample("15min")
    return pd.DataFrame({"open": g.first(), "high": g.max(), "low": g.min(),
                         "close": g.last(), "volume": g.count()}).dropna()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="+", type=int, default=[2023, 2024, 2025, 2026])
    ap.add_argument("--out", default="data/gold")
    a = ap.parse_args()
    frames = []
    for y in a.years:
        for w in range(1, 54):
            try:
                with urlopen(RAW.format(y=y, w=w), timeout=120) as r:
                    frames.append(week_to_m15(r.read()))
                print(f"{y} week {w:02d}: ok", flush=True)
            except HTTPError as e:
                if e.code == 404:
                    continue          # week not published (yet)
                raise
    out = pd.concat(frames).sort_index()
    out = out[~out.index.duplicated(keep="last")]
    Path(a.out).mkdir(parents=True, exist_ok=True)
    dest = Path(a.out) / "XAUUSD_15m.csv"
    out.to_csv(dest, index_label="datetime")
    print(f"{dest}: {len(out):,} candles {out.index[0]} -> {out.index[-1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
