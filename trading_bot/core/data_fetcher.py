"""
data_fetcher.py – market data for the live scanner.

* Batched: one yfinance request per timeframe for ALL symbols, then small
  incremental refreshes (instead of ~148 requests every 30 seconds).
* Only H1 and M15 are downloaded; H4 and Daily are built from H1 in broker
  "server time" so they match MT4/MT5 charts.
* Only CLOSED candles are returned. A symbol whose data is late is flagged
  stale and never alerts. Mock data is only used when you ask for it.

Sources
  auto     Binance for crypto, yfinance for everything else
  yfinance Yahoo Finance (free; gold/indices come from FUTURES tickers, so
           levels can differ from your broker's CFD prices)
  mt5      your broker's MetaTrader 5 terminal (Windows) – exact broker prices
  csv      replay files from a folder (TRADING_CSV_DIR) – for testing
  mock     random data, for UI testing only (never alerts)
"""
from __future__ import annotations

import logging
import os
import time
from typing import Callable, Optional

import numpy as np
import pandas as pd

from .instrument_universe import CRYPTO_SYMBOLS, trades_around_the_clock
from .strategy import Bundle
from .timeframes import closed_only, normalize_ohlcv

logger = logging.getLogger(__name__)

YFINANCE_MAP = {
    "EURUSD": "EURUSD=X", "GBPUSD": "GBPUSD=X", "AUDUSD": "AUDUSD=X", "NZDUSD": "NZDUSD=X",
    "USDCAD": "USDCAD=X", "USDCHF": "USDCHF=X", "USDJPY": "USDJPY=X",
    "EURGBP": "EURGBP=X", "EURCHF": "EURCHF=X", "EURAUD": "EURAUD=X", "EURCAD": "EURCAD=X",
    "EURJPY": "EURJPY=X", "EURNZD": "EURNZD=X", "GBPJPY": "GBPJPY=X", "GBPCHF": "GBPCHF=X",
    "GBPAUD": "GBPAUD=X", "GBPNZD": "GBPNZD=X", "GBPCAD": "GBPCAD=X", "AUDJPY": "AUDJPY=X",
    "AUDNZD": "AUDNZD=X", "AUDCAD": "AUDCAD=X", "AUDCHF": "AUDCHF=X", "CADJPY": "CADJPY=X",
    "CADCHF": "CADCHF=X", "CHFJPY": "CHFJPY=X", "NZDJPY": "NZDJPY=X", "NZDCAD": "NZDCAD=X",
    "NZDCHF": "NZDCHF=X",
    "XAUUSD": "GC=F", "XAGUSD": "SI=F", "USOIL": "CL=F",
    "NAS100": "NQ=F", "SP500": "ES=F", "US30": "YM=F", "GER40": "^GDAXI", "UK100": "^FTSE",
    "JPN225": "NKD=F",
    "BTCUSDT": "BTC-USD", "ETHUSDT": "ETH-USD", "SOLUSDT": "SOL-USD",
}

# Broker symbol names for MT5 (edit to match your broker, e.g. "XAUUSD.r" or "US30.cash")
MT5_MAP: dict[str, str] = {}


def market_open(symbol: str, now: pd.Timestamp) -> bool:
    """FX/CFD week: Sunday 17:00 to Friday 17:00 New York time."""
    if trades_around_the_clock(symbol):
        return True
    ny = now.tz_convert("America/New_York")
    wd, hr = ny.weekday(), ny.hour
    if wd == 5:
        return False
    if wd == 6:
        return hr >= 17
    if wd == 4:
        return hr < 17
    return True


# ── providers ───────────────────────────────────────────────────────────────

def _split_yf_frame(raw: pd.DataFrame, tickers: list[str]) -> dict[str, pd.DataFrame]:
    """yfinance returns different column layouts depending on version/arguments."""
    out = {}
    if raw is None or raw.empty:
        return out
    if isinstance(raw.columns, pd.MultiIndex):
        lvl = 0 if set(tickers) & set(raw.columns.get_level_values(0)) else 1
        for t in tickers:
            if t in raw.columns.get_level_values(lvl):
                sub = raw.xs(t, axis=1, level=lvl)
                out[t] = sub.dropna(how="all")
    elif len(tickers) == 1:
        out[tickers[0]] = raw.dropna(how="all")
    return out


def fetch_yfinance(symbols: list[str], interval: str, period_days: int) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    tick = {YFINANCE_MAP.get(s, s): s for s in symbols}
    tickers = list(tick)
    raw = yf.download(tickers, interval=interval, period=f"{period_days}d", group_by="ticker",
                      auto_adjust=False, progress=False, threads=True)
    frames = _split_yf_frame(raw, tickers)
    out = {}
    for t, df in frames.items():
        try:
            out[tick[t]] = normalize_ohlcv(df, interval)
        except Exception as e:
            logger.warning("yfinance %s %s unusable: %s", t, interval, e)
    return out


def fetch_binance(symbol: str, interval: str, days: int) -> Optional[pd.DataFrame]:
    import requests

    step = {"15m": 15, "1h": 60}[interval] * 60_000
    end = int(time.time() * 1000)
    start = end - days * 86_400_000
    rows = []
    while start < end:
        r = requests.get("https://api.binance.com/api/v3/klines", timeout=10,
                         params={"symbol": symbol, "interval": interval, "startTime": start, "limit": 1000})
        r.raise_for_status()
        batch = r.json()
        if not batch:
            break
        rows += batch
        start = batch[-1][0] + step
        if len(batch) < 1000:
            break
    if not rows:
        return None
    df = pd.DataFrame([x[:6] for x in rows], columns=["t", "open", "high", "low", "close", "volume"])
    df.index = pd.to_datetime(df["t"], unit="ms", utc=True)
    return normalize_ohlcv(df.drop(columns=["t"]).astype(float), interval)


def fetch_mt5(symbol: str, interval: str, bars: int) -> Optional[pd.DataFrame]:  # pragma: no cover - Windows only
    import MetaTrader5 as mt5

    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    tf = {"15m": mt5.TIMEFRAME_M15, "1h": mt5.TIMEFRAME_H1}[interval]
    name = MT5_MAP.get(symbol, symbol)
    mt5.symbol_select(name, True)
    rates = mt5.copy_rates_from_pos(name, tf, 0, bars)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"MT5 returned no data for {name}: {mt5.last_error()}")
    df = pd.DataFrame(rates)
    # MT5 times are broker server time; MT5_SERVER_UTC_OFFSET_H converts them to UTC (e.g. 2 or 3)
    off = float(os.getenv("MT5_SERVER_UTC_OFFSET_H", "0"))
    df.index = pd.to_datetime(df["time"], unit="s", utc=True) - pd.Timedelta(hours=off)
    df = df.rename(columns={"tick_volume": "volume"})
    return normalize_ohlcv(df[["open", "high", "low", "close", "volume"]], interval)


def mock_frame(symbol: str, interval: str, n: int, now: pd.Timestamp) -> pd.DataFrame:
    rng = np.random.default_rng(abs(hash((symbol, interval))) % 2**32)
    base = {"XAUUSD": 2400, "NAS100": 20000, "US30": 42000, "USDJPY": 150, "BTCUSDT": 60000}.get(symbol, 1.1)
    step = pd.Timedelta(interval.replace("m", "min"))
    idx = pd.date_range(end=now.floor(step) - step, periods=n, freq=step)
    c = base + np.cumsum(rng.normal(0, base * 0.001, n))
    o = np.roll(c, 1)
    o[0] = c[0]
    h = np.maximum(o, c) + abs(rng.normal(0, base * 0.0005, n))
    l = np.minimum(o, c) - abs(rng.normal(0, base * 0.0005, n))
    df = pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": 0.0}, index=idx)
    return normalize_ohlcv(df, interval)


# ── cache + bundles ─────────────────────────────────────────────────────────

class MarketData:
    """Keeps M15 + H1 history per symbol in memory and refreshes incrementally."""

    def __init__(self, symbols: list[str], source: str = "auto", m15_days: int = 30, h1_days: int = 365,
                 stale_after_minutes: int = 50, clock: Callable[[], pd.Timestamp] | None = None):
        self.symbols = [s.upper() for s in symbols]
        self.source = source
        self.m15_days = min(m15_days, 59)          # Yahoo limit for 15m is 60 days
        self.h1_days = min(h1_days, 729)           # Yahoo limit for 1h is 730 days
        self.stale_after = pd.Timedelta(minutes=stale_after_minutes)
        self.clock = clock or (lambda: pd.Timestamp.now(tz="UTC"))
        self.m15: dict[str, pd.DataFrame] = {}
        self.h1: dict[str, pd.DataFrame] = {}
        self.errors: dict[str, str] = {}
        self._last_h1_refresh: Optional[pd.Timestamp] = None

    def _merge(self, store: dict, sym: str, new: Optional[pd.DataFrame]) -> None:
        if new is None or new.empty:
            return
        old = store.get(sym)
        df = new if old is None else pd.concat([old[~old.index.isin(new.index)], new]).sort_index()
        keep_from = df.index[-1] - pd.Timedelta(days=self.h1_days if store is self.h1 else self.m15_days)
        store[sym] = df[df.index >= keep_from]

    def refresh(self) -> None:
        now = self.clock()
        self.errors = {}
        first = not self.m15
        need_h1 = first or self._last_h1_refresh is None or now.floor("1h") > self._last_h1_refresh.floor("1h")
        crypto = [s for s in self.symbols if s in CRYPTO_SYMBOLS and self.source in ("auto", "binance")]
        others = [s for s in self.symbols if s not in crypto]

        if self.source == "mock":
            for s in self.symbols:
                self.m15[s] = mock_frame(s, "15m", 96 * 20, now)
                self.h1[s] = mock_frame(s, "1h", 24 * 200, now)
            return
        if self.source == "csv":
            self._refresh_csv(now)
            return

        if others and self.source in ("auto", "yfinance"):
            self._yf_batch(others, "15m", self.m15_days if first else 3, self.m15)
            if need_h1:
                self._yf_batch(others, "1h", self.h1_days if first else 5, self.h1)
        elif others and self.source == "mt5":
            for s in others:
                try:
                    self._merge(self.m15, s, fetch_mt5(s, "15m", 96 * self.m15_days if first else 40))
                    if need_h1:
                        self._merge(self.h1, s, fetch_mt5(s, "1h", 24 * self.h1_days if first else 30))
                except Exception as e:
                    self.errors[s] = str(e)
        for s in crypto:
            try:
                self._merge(self.m15, s, fetch_binance(s, "15m", self.m15_days if first else 1))
                if need_h1:
                    self._merge(self.h1, s, fetch_binance(s, "1h", self.h1_days if first else 2))
            except Exception as e:
                self.errors[s] = f"binance: {e}"
        if need_h1:
            self._last_h1_refresh = now

    def _yf_batch(self, syms, interval, days, store):
        for attempt in range(3):
            try:
                got = fetch_yfinance(syms, interval, days)
                for s, df in got.items():
                    self._merge(store, s, df)
                for s in syms:
                    if s not in got:
                        self.errors[s] = f"yfinance returned no {interval} data"
                return
            except Exception as e:
                logger.warning("yfinance %s batch failed (attempt %d): %s", interval, attempt + 1, e)
                time.sleep(5 * (attempt + 1))
        for s in syms:
            self.errors[s] = f"yfinance {interval} download failed"

    def _refresh_csv(self, now):
        if self.m15:
            return                                   # files do not change – load once
        from ..backtest.data import load_folder
        folder = os.getenv("TRADING_CSV_DIR", "data/history")
        for s, b in load_folder(folder, self.symbols).items():   # handles aliases like GER30 -> GER40
            self.m15[s], self.h1[s] = b.m15, b.h1

    def bundle(self, symbol: str) -> Optional[Bundle]:
        s = symbol.upper()
        now = self.clock()
        m15, h1 = closed_only(self.m15.get(s), now), closed_only(self.h1.get(s), now)
        if m15 is None or h1 is None or m15.empty or h1.empty:
            return None
        m15 = m15[m15.index >= now - pd.Timedelta(days=self.m15_days)]
        h1 = h1[h1.index >= now - pd.Timedelta(days=self.h1_days)]
        if m15.empty or h1.empty:
            return None
        stale = market_open(s, now) and (now - m15["close_time"].iloc[-1]) > self.stale_after
        return Bundle.from_m15_h1(s, m15, h1, is_mock=self.source == "mock", is_stale=bool(stale))

    def latest_prices(self) -> dict[str, float]:
        return {s: float(df["close"].iloc[-1]) for s, df in self.m15.items() if df is not None and len(df)}
