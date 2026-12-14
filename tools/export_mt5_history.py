"""
export_mt5_history.py – download years of M15 candles from YOUR broker's
MetaTrader 5 terminal into CSV files the backtester reads.

Requirements: Windows, MetaTrader 5 installed and logged in (demo is fine),
`pip install MetaTrader5`.

  python tools/export_mt5_history.py --years 3 --out data/history
  python tools/export_mt5_history.py --symbols EURUSD XAUUSD US30 --broker-names US30=US30.cash

MT5 stores times in broker server time. Pass --server-utc-offset with your
broker's offset (most use 2 in winter / 3 in summer: use --server-utc-offset auto
to follow New York DST like most brokers do).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

DEFAULT = ["EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF", "USDJPY", "EURGBP", "EURJPY",
           "GBPJPY", "AUDJPY", "XAUUSD", "USOIL", "NAS100", "US30", "SP500", "GER40", "UK100", "JPN225"]


def server_to_utc(times: pd.Series, offset: str) -> pd.DatetimeIndex:
    naive = pd.to_datetime(times, unit="s")
    if offset == "auto":       # server = New York time + 7h (the common "NY close" broker convention)
        ny = (naive - pd.Timedelta(hours=7)).dt.tz_localize("America/New_York", ambiguous="NaT",
                                                            nonexistent="shift_forward")
        return pd.DatetimeIndex(ny.dt.tz_convert("UTC"))
    return pd.DatetimeIndex((naive - pd.Timedelta(hours=float(offset))).dt.tz_localize("UTC"))


def main() -> int:
    import MetaTrader5 as mt5

    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="*", default=DEFAULT)
    ap.add_argument("--broker-names", nargs="*", default=[], help="SYMBOL=BROKERNAME pairs")
    ap.add_argument("--years", type=float, default=3)
    ap.add_argument("--server-utc-offset", default="auto")
    ap.add_argument("--out", default="data/history")
    a = ap.parse_args()

    names = dict(x.split("=", 1) for x in a.broker_names)
    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=365 * a.years)
    for sym in a.symbols:
        name = names.get(sym, sym)
        if not mt5.symbol_select(name, True):
            print(f"skip {sym}: broker has no symbol {name!r} (use --broker-names {sym}=<name>)")
            continue
        rates = mt5.copy_rates_range(name, mt5.TIMEFRAME_M15, start, end)
        if rates is None or len(rates) == 0:
            print(f"skip {sym}: no data ({mt5.last_error()}) – scroll the M15 chart back in MT5 to load history")
            continue
        df = pd.DataFrame(rates)
        df.index = server_to_utc(df["time"], a.server_utc_offset)
        df = df[df.index.notna()].rename(columns={"tick_volume": "volume"})
        df[["open", "high", "low", "close", "volume"]].to_csv(out / f"{sym}_15m.csv", index_label="datetime")
        print(f"{sym}: {len(df):,} candles {df.index[0]:%Y-%m-%d} -> {df.index[-1]:%Y-%m-%d}")
    mt5.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
