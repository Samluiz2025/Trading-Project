"""
download_dukascopy.py – free multi-year history from Dukascopy's public data feed,
saved as M15 CSVs the backtester and the strategy lab read.

  python tools/download_dukascopy.py --years 3
  python tools/download_dukascopy.py --symbols EURJPY USDJPY --from 2023-01-01

Default symbols: XAUUSD, EURJPY, USDJPY, US30, GER40. Output: data/history/<SYMBOL>_15m.csv
(bid prices, UTC). About 1 small request per symbol per day (~5 MB per symbol for 3 years).
Already-downloaded days are cached in data/history/.cache, so you can stop and restart it.

Dukascopy prices are not your broker's prices, but they are close enough to test whether
a strategy has an edge. For exact broker prices use tools/export_mt5_history.py.
"""
from __future__ import annotations

import argparse
import lzma
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pandas as pd

FEED = "https://datafeed.dukascopy.com/datafeed/{inst}/{y:04d}/{m:02d}/{d:02d}/BID_candles_min_1.bi5"

# our symbol -> (Dukascopy instrument, plausible price range used to detect the price scale)
INSTRUMENTS = {
    "XAUUSD": ("XAUUSD", (1000, 10000)),
    "EURJPY": ("EURJPY", (80, 300)),
    "USDJPY": ("USDJPY", (70, 250)),
    "GBPJPY": ("GBPJPY", (100, 300)),
    "EURUSD": ("EURUSD", (0.7, 1.7)),
    "GBPUSD": ("GBPUSD", (0.9, 2.0)),
    "AUDUSD": ("AUDUSD", (0.4, 1.1)),
    "USDCAD": ("USDCAD", (0.9, 1.7)),
    "USDCHF": ("USDCHF", (0.6, 1.3)),
    "US30": ("USA30IDXUSD", (15000, 80000)),
    "NAS100": ("USATECHIDXUSD", (5000, 40000)),
    "SP500": ("USA500IDXUSD", (2000, 12000)),
    "GER40": ("DEUIDXEUR", (8000, 40000)),
    "UK100": ("GBRIDXGBP", (5000, 15000)),
    "JPN225": ("JPNIDXJPY", (15000, 70000)),
}
DEFAULT = ["XAUUSD", "EURJPY", "USDJPY", "US30", "GER40"]
RECORD = struct.Struct(">5if")          # seconds from midnight, open, close, low, high (ints), volume


def decode_day(raw: bytes, day: date) -> pd.DataFrame:
    """One day of Dukascopy minute candles (LZMA 'alone' format) -> raw integer prices."""
    if not raw:
        return pd.DataFrame()
    data = lzma.decompress(raw, format=lzma.FORMAT_ALONE)
    n = len(data) // RECORD.size
    rows = [RECORD.unpack_from(data, i * RECORD.size) for i in range(n)]
    df = pd.DataFrame(rows, columns=["sec", "open", "close", "low", "high", "volume"])
    df.index = pd.Timestamp(day, tz="UTC") + pd.to_timedelta(df["sec"], unit="s")
    return df[["open", "high", "low", "close", "volume"]]


def detect_scale(raw_close: float, price_range: tuple) -> float:
    """Dukascopy stores prices as integers; find the power of ten that lands in the expected range."""
    for p in range(0, 7):
        v = raw_close / 10 ** p
        if price_range[0] <= v <= price_range[1]:
            return float(10 ** p)
    raise ValueError(f"cannot place raw price {raw_close} in range {price_range}")


def fetch(url: str, tries: int = 4) -> bytes:
    for i in range(tries):
        try:
            req = Request(url, headers={"User-Agent": "Mozilla/5.0 trading-bot"})
            with urlopen(req, timeout=30) as r:
                return r.read()
        except HTTPError as e:
            if e.code == 404:
                return b""
            time.sleep(2 * (i + 1))
        except (URLError, TimeoutError, ConnectionError):
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"download failed after {tries} tries: {url}")


def download_symbol(sym: str, start: date, end: date, out: Path, workers: int = 8) -> Path:
    inst, rng = INSTRUMENTS[sym]
    cache = out / ".cache" / sym
    cache.mkdir(parents=True, exist_ok=True)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() != 5]          # markets are closed on Saturdays

    def one(d: date) -> tuple[date, bytes]:
        f = cache / f"{d:%Y%m%d}.bi5"
        if f.exists():
            return d, f.read_bytes()
        raw = fetch(FEED.format(inst=inst, y=d.year, m=d.month - 1, d=d.day))   # month is 0-based
        f.write_bytes(raw)
        return d, raw

    frames, done = [], 0
    with ThreadPoolExecutor(workers) as ex:
        for fut in as_completed([ex.submit(one, d) for d in days]):
            d, raw = fut.result()
            df = decode_day(raw, d)
            if len(df):
                frames.append(df)
            done += 1
            if done % 100 == 0:
                print(f"  {sym}: {done}/{len(days)} days", flush=True)
    if not frames:
        raise RuntimeError(f"{sym}: no data downloaded")
    m1 = pd.concat(frames).sort_index()
    scale = detect_scale(float(m1["close"].median()), rng)
    for c in ("open", "high", "low", "close"):
        m1[c] = m1[c] / scale
    m1 = m1[(m1["high"] >= m1["low"]) & (m1["volume"] > 0)]
    m15 = m1.resample("15min").agg({"open": "first", "high": "max", "low": "min", "close": "last",
                                     "volume": "sum"}).dropna()
    dest = out / f"{sym}_15m.csv"
    m15.to_csv(dest, index_label="datetime")
    print(f"{sym}: {len(m15):,} candles {m15.index[0]:%Y-%m-%d} -> {m15.index[-1]:%Y-%m-%d} "
          f"(price scale 1/{scale:g}) -> {dest}")
    return dest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--symbols", nargs="*", default=DEFAULT, help=f"any of: {', '.join(INSTRUMENTS)}")
    ap.add_argument("--years", type=float, default=3)
    ap.add_argument("--from", dest="start", default=None, help="YYYY-MM-DD (overrides --years)")
    ap.add_argument("--out", default="data/history")
    a = ap.parse_args(argv)
    end = date.today() - timedelta(days=1)
    start = date.fromisoformat(a.start) if a.start else end - timedelta(days=int(365 * a.years))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    bad = [s for s in a.symbols if s.upper() not in INSTRUMENTS]
    if bad:
        sys.exit(f"Unknown symbols: {bad}. Supported: {', '.join(INSTRUMENTS)}")
    print(f"Downloading {', '.join(a.symbols)} from {start} to {end} into {out}/")
    for s in a.symbols:
        try:
            download_symbol(s.upper(), start, end, out)
        except Exception as e:
            print(f"{s}: FAILED – {e}")
    print("Done. Next: python lab.py --data data/history")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
