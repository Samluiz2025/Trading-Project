# Trading Intelligence Platform v3

An automated Smart Money Concepts scanner for forex, gold, indices and crypto. It sends Telegram alerts with entry, stop, target and position size, tracks every alert until it is filled, cancelled, won or lost, and includes a backtester that runs **exactly the same code** on historical data.

> **Status (Dec 2026):** in six months of real data the v3 model breaks even after costs (53 trades, −0.00R per trade). The old v2 engine lost 0.14R per trade on the same data. v3 is a sound base, **not yet a proven edge**. See [docs/backtest-report-2026-12.md](docs/backtest-report-2026-12.md) and the "Before risking money" section.

## The model
Every step is a hard rule. A setup is valid only when **all** of them pass:

1. **Daily bias:** EMA20 vs EMA50 on daily candles, with the daily swing structure not against it.
2. **H4 alignment:** H4 EMA20/50 not pointing against the daily bias.
3. **Liquidity sweep:** price trades through an H1 swing low/high (or the previous day's low/high) and closes back inside within 3 M15 candles.
4. **M15 break of structure:** within 6 hours of the sweep, an M15 candle closes beyond the last confirmed M15 swing.
5. **Entry:** a limit order at the order block, i.e. the last opposite M15 candle before the move that broke structure. The stop goes just beyond the sweep extreme; the target is fixed at 3R.
6. **Filters:**
   - only in the London or New York session
   - stop between 0.5× M15 ATR and 3× H1 ATR
   - spread + slippage no more than 15% of the risk
   - no high-impact news within 30 minutes
7. **Risk rules:**
   - at most 3 open trades
   - at most 2 USD-major trades on the same side
   - no new signals after a −3R day
   - one trade per symbol

The score (0–100) is only for ranking and display; it never turns a failed rule into a trade.

Every number is in `trading_bot/config.py` and can be overridden with environment variables (`STRATEGY_TARGET_RR=2.5`, `RISK_MAX_OPEN_TRADES=2`, ...).

## Quick start (Windows PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt

# 1. Backtest first
.venv\Scripts\python tools\download_sample_data.py --out data\sample
.venv\Scripts\python backtest.py --data data\sample --compare-legacy

# 2. Live scanner (Telegram optional)
$env:TELEGRAM_BOT_TOKEN = "123:ABC"
$env:TELEGRAM_CHAT_ID   = "123456"
$env:RISK_ACCOUNT_SIZE  = "10000"
.\start_scanner.ps1

# 3. Dashboard (second window) -> http://127.0.0.1:8000
.\start_api.ps1
```

## Live scanner
- **Runs right after each 15-minute candle closes**, using closed candles only, so nothing repaints. A full scan of 35 symbols takes about 2 seconds.
- **Downloads are batched and incremental:** one Yahoo request per timeframe for all symbols, instead of ~148 requests every 30 seconds.
- **Bad data never alerts:** a symbol whose data is late is marked *stale* and sends no alerts, and mock data never alerts.
- **Each signal is tracked through its whole life**, with an alert at each step: *pending → filled → +1R (consider moving the stop to breakeven) → +2R → win / loss*, or *expired / target reached before fill*.
- **Alerts go out reliably:** they are stored in the database first and sent with retries. Telegram's reply is checked, the same alert is never sent twice, and a restart never re-sends old signals.
- **Daily Telegram summary** at 21:00 UTC.
- **Storage:** everything lives in `trading_bot/data/engine.db` (SQLite). The dashboard only reads it.

### Data sources (`--source` or `SCANNER_SOURCE`)
| Source | Notes |
|---|---|
| `auto` (default) | Yahoo Finance + Binance for crypto. **Gold and the US indices come from futures** (GC=F, NQ=F, YM=F, ES=F), so their levels can be a few points or dollars away from your broker's CFD prices. |
| `mt5` | Your broker's MetaTrader 5 prices (Windows, `pip install MetaTrader5`, terminal logged in). Set `MT5_SERVER_UTC_OFFSET_H` (usually 2 or 3), and add your broker's symbol names to `MT5_MAP` in `data_fetcher.py` if they differ. **Best for prop-firm trading.** |
| `mock` | For testing the dashboard. Never alerts. |

### News filter
The high-impact calendar comes from the free Forex Factory weekly feed, cached for 6 hours. Add your own events in `trading_bot/data/economic_calendar.json`:
```json
[{"time": "2027-01-08T13:30:00Z", "currency": "USD", "event": "NFP", "impact": "high"}]
```
If no calendar is available, alerts say so instead of pretending there is no news. Set `SCANNER_NEWS_MODE` to `block` (default), `flag` or `off`.

## Backtesting
```powershell
python backtest.py --data data\history                       # all symbols in the folder
python backtest.py --data data\history --symbols EURUSD XAUUSD
python backtest.py --data data\history --set target_rr=2 --set breakeven_at_r=1
python backtest.py --data data\history --compare-legacy      # old v2 engine on the same data
```
- **Input:** one CSV per symbol (`EURUSD_15m.csv`, columns `datetime,open,high,low,close,volume`, UTC). `tools/export_mt5_history.py` writes years of your broker's history in this format.
- **Output:** expectancy in R after costs, win rate, profit factor, max drawdown, worst day, a bootstrap estimate of how likely the edge is real, and breakdowns by symbol, session, direction and month. Trades are saved to `backtest_results/`.

## Before risking money
1. Export **2–3 years** of your broker's data and backtest it.
2. **Walk-forward:** choose settings on the older data, then test once on the most recent 6–12 months without changing anything.
3. **Forward-test** with alerts only (or demo) for 4–8 weeks. Compare `/performance` with the backtest.
4. Go live only if the expectancy that held up on unseen data is clearly positive after costs, and the worst drawdown at your risk size fits your prop firm's daily and total limits.

## Project layout
```
run_bot.py                    live scanner
backtest.py                   backtester CLI
tools/                        MT5 history export, sample data download
trading_bot/config.py         every setting, trading costs
trading_bot/core/strategy.py  the model (used live AND in backtests)
trading_bot/core/lifecycle.py order -> fill -> win/loss (used live AND in backtests)
trading_bot/core/risk.py      portfolio rules + position size (live AND backtests)
trading_bot/core/timeframes.py closed-candle handling, broker server-time H4/D1
trading_bot/core/data_fetcher.py  Yahoo/Binance/MT5 data
trading_bot/core/market_monitor.py scanner loop
trading_bot/core/store.py     SQLite store
trading_bot/core/alert_system.py  Telegram outbox
trading_bot/core/news.py      economic calendar
trading_bot/api/main.py       read-only dashboard API
trading_bot/backtest/         backtest engine, report, frozen v2 strategy for comparison
tests/                        pytest suite (runs on every push via GitHub Actions)
```

## Upgrading from v2
- The old journal is imported once into the database and marked *legacy*. Its win/loss figures can't be trusted: v2 counted limit orders that never filled as wins. Legacy trades are left out of `/performance` unless you add `?include_legacy=true`.
- The challenge, calibration, digital-twin, weekly-outlook and LTF modules have been removed. They were not connected to the scanner and most of them no longer imported. They remain in git history (commit `da0c9e9`).

## Tests
```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

*Research and education software. Not financial advice. Past results, including backtests, do not guarantee future results.*
