"""
download_sample_data.py – fetch the free 15-minute samples (MIT licence) from
github.com/getdata-finance that the v3 backtest report was produced with
(26 Mar – 25 Sep 2026). Good for reproducing the report; too short to trust
a strategy with – use tools/export_mt5_history.py for multi-year data.

  python tools/download_sample_data.py --out data/sample
"""
from __future__ import annotations

import argparse
from pathlib import Path
from urllib.request import urlopen

REPOS = {
    "EURUSD": "eurusd-15m-ohlcv-forex", "GBPUSD": "gbpusd-15m-ohlcv-forex", "AUDUSD": "audusd-15m-ohlcv-forex",
    "USDCAD": "usdcad-15m-ohlcv-forex", "USDCHF": "usdchf-15m-ohlcv-forex", "USDJPY": "usdjpy-15m-ohlcv-forex",
    "EURGBP": "eurgbp-15m-ohlcv-forex", "EURJPY": "eurjpy-15m-ohlcv-forex", "XAUUSD": "xauusd-15m-ohlcv-metals",
    "USOIL": "usoil-15m-ohlcv-commodities", "NAS100": "nas100-15m-ohlcv-index", "SPX500": "spx500-15m-ohlcv-index",
    "US30": "us30-15m-ohlcv-index", "GER30": "ger30-15m-ohlcv-index", "JPN225": "jpn225-15m-ohlcv-index",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/sample")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for sym, repo in REPOS.items():
        url = f"https://raw.githubusercontent.com/getdata-finance/{repo}-historical-data/main/{sym}_15m.csv"
        dest = out / f"{sym}_15m.csv"
        with urlopen(url, timeout=60) as r:
            dest.write_bytes(r.read())
        print(f"{sym}: {dest.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
