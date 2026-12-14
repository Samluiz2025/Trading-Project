# Trading Intelligence Platform v3

An automated Smart Money Concepts scanner for forex, gold, indices and crypto. It sends Telegram alerts with entry, stop, target and position size, tracks every alert until it is filled, cancelled, won or lost, and includes a backtester that runs **exactly the same code** on historical data.

> **Status (Dec 2026):**
> - **Gold:** on almost four years of spot gold (2023–2026), the `sweep_bos` model made **+0.61R per trade after costs** (63 trades, profit factor 1.99, worst drawdown −8.3R). It held up when settings changed, and it held up in a walk-forward test on unseen data.
> - **Everything else:** across 15 instruments in a 6-month sample it broke even. The old v2 engine lost 0.14R per trade on the same data.
> - **Strategy lab:** of 11 strategy families tested on gold, 4 passed every rule. Running `sweep_bos` + `sweep_bos_wide` + the Donchian trend breakout together made about **+0.6R a week** (≈2 trades a week, worst drawdown −17R).
> - **Tighter stops, same targets:** keeping the higher-timeframe target but using a smaller stop (SMC 50%, trend 25%) raised that to about **+1.5R a week**. The win rate drops to about 21% and losing streaks of up to 18 trades are normal. See [docs/tight-stops-2026-12.md](docs/tight-stops-2026-12.md).
> - **Recommendation:** trade gold with the tight A/B/T setups at 0.5% risk, check your real gold costs, and watch the other symbols until longer data confirms them.
>
> See [docs/strategy-lab-2026-12.md](docs/strategy-lab-2026-12.md), [docs/research-report-2026-12-gold-walkforward.md](docs/research-report-2026-12-gold-walkforward.md) and [docs/backtest-report-2026-12.md](docs/backtest-report-2026-12.md).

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

### Models (`trading_bot/core/models.py`)
Every model is a preset of the same engine, so they all share the same candle handling, costs and risk rules.

| Model | Liquidity swept | When | Gold 2023–26 |
|---|---|---|---|
| `sweep_bos` (default) | H1 swing / previous day high or low | London 07–12, New York 08–13 | **+0.61R/trade** |
| `ny_reversal` | London-session high/low | New York 08–11 | +0.44R |
| `sweep_bos_discount` | as sweep_bos, buys only in the discount of the 5-day range (sells only in premium) | as sweep_bos | +0.42R |
| `london_judas` | Asian-range high/low | London 07–10 | +0.10R |
| `sweep_bos_wide` | as sweep_bos plus Asian/London ranges, no H4 filter | as sweep_bos | +0.43R (its extra trades alone: +0.24R) |
| `sweep_bos_tight` / `sweep_bos_wide_tight` | as above with half the stop, same target (3R → 6R) | as above | +0.99R / +0.98R |
| `donchian` / `donchian_tight` (lab models) | H1 48h breakout with the daily trend; tight = a quarter of the stop, same target (2R → 8R) | any hour | +0.24R / +0.56R |

Running `ny_reversal` or `london_judas` together with `sweep_bos` made *less* money. The live default is `sweep_bos` + `sweep_bos_wide`, which feed the A and B tiers below. To choose models: `--models ...` or `SCANNER_MODELS=...`.

### Strategy lab
```powershell
python lab.py --data data\gold
```
Runs 11 strategy families through the same honest backtest:
- SMC variants
- Donchian breakout and EMA pullback (trend)
- London breakout and NY opening range (session breakouts)
- RSI(2) and Bollinger fade (mean reversion)

Each is judged with six pass/fail rules fixed in advance (`trading_bot/lab/run.py`). To test your own idea, add a function to `trading_bot/lab/strategies.py` and a line to `FAMILIES`.

### Alert tiers
| Tier | When | What it means |
|---|---|---|
| 🅰 A-setup | `sweep_bos_tight` on a validated symbol (`SCANNER_TRADE_SYMBOLS`, default `XAUUSD`) | gold 2023–26: +0.99R/trade, ~29% win rate |
| 🅱 B-setup | extra `sweep_bos_wide_tight` signals on a validated symbol | part of the +1.5R/week portfolio |
| 📈 Trend-setup | `donchian_tight`: H1 48h breakout with the daily trend, market order, 8R target | gold 2023–26: +0.56R/trade over 354 trades, ~18% win rate |

Want the calmer normal-stop versions (40% win rate, +0.6R a week)? Set `SCANNER_MODELS=sweep_bos,sweep_bos_wide,donchian`.
| 👀 Watch only | any setup on any other symbol | not validated: tracked as a paper trade, not counted in risk or performance |

- SMC trades and trend trades use separate slots, so one of each may be open on a symbol at the same time.
- At most 2 A/B/T setups a day (`RISK_MAX_TRADE_SIGNALS_PER_DAY`). Across 35 symbols, watch alerts come to about 5–10 a day; set `SCANNER_WATCH_ALERTS=false` to stop them.
- **Why not 5 tradeable signals a day?** On every dataset tested, more signals meant losing signals. See [docs/frequency-report-2026-12.md](docs/frequency-report-2026-12.md).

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
$env:RISK_RISK_PER_TRADE_PCT = "0.5"   # default; worst gold backtest stretch ≈ 8.6% at this size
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

### Walk-forward test (does adapting to recent markets help?)
```powershell
python walkforward.py --data data\gold --train-months 12 --test-months 3
```
Every 3 months it picks the best model and settings on the previous 12 months, trades them on the next 3 unseen months, and reports only those unseen months. On gold, re-picking every 3 months made **+8R**, while keeping the fixed v3 rules made **+21.5R**. Chasing what worked recently cost money.

### Data tools
| Tool | What you get |
|---|---|
| `tools/build_gold_history.py` | XAUUSD 2023–2026 M15 candles from free Dukascopy ticks (~2 GB download, keeps ~6 MB) |
| `tools/export_mt5_history.py` | Years of M15 history for every symbol from your broker's MT5 (best) |
| `tools/download_sample_data.py` | 6-month sample, 15 instruments |
| `tools/download_dukascopy.py` | Years of free M15 history for gold, FX and indices (Dukascopy) |

### Circuit breaker
New signals stop automatically once the drawdown reaches `RISK_PAUSE_DRAWDOWN_R` (default 25R, about 1.2× the worst drawdown of the live default tight A+B+T combination in the gold backtest; ≈12.5% of the account at 0.5% risk). You get a Telegram message, and open trades are still tracked. Review what went wrong, then run `python run_bot.py --resume`.

## Growing the money (prop planner)
```powershell
python tools\prop_planner.py --data data\gold                              # NairaTrader-style: +10% before -20%
python tools\prop_planner.py --data data\gold --max-dd-pct 10 --dd-mode trailing
```
It replays the backtest trades of the live setups thousands of times and shows:
- money per week for each account size and risk level
- a bad month (1 in 10)
- the chance of passing or failing a challenge, and how many weeks it takes
- the monthly payout on a funded account

Gold at 0.5% risk: about **$731 a week per $100k on average**, 81% of 10% challenges passed with none failed (20% static limit). See [docs/prop-plan-2026-12.md](docs/prop-plan-2026-12.md).

**Safety cap:** the scanner refuses to start above 1% risk per trade (`RISK_ALLOW_HIGH_RISK=true` overrides) and warns above 0.75%.

## Forward test
- **It starts automatically:** the day the scanner first runs is "week 1".
- **Every Friday's Telegram summary compares your live result with the backtest's normal range**, for example "week 5: +11.8R, normal range −7 to +31R, on track". Only a result *below* the normal range means something needs investigating.
- **Daily summaries** show this week's R and dollars against the 1–2R weekly target.
- **Check any time:** `python run_bot.py --forward-report`.

## More history for more symbols
```powershell
python tools\download_dukascopy.py --years 3                  # XAUUSD, EURJPY, USDJPY, US30, GER40
python lab.py --data data\history
```
Free Dukascopy data (close to, but not exactly, your broker's prices). With MT5 installed, `tools\export_mt5_history.py` gives your broker's exact prices. Add a symbol to `SCANNER_TRADE_SYMBOLS` only if it passes the lab.

## Before risking money
1. Start with **gold only**: `.\start_scanner.ps1` with `SCANNER_SYMBOLS=XAUUSD`. Export **2–3 years** of your broker's data before adding other symbols.
2. **Walk-forward:** choose settings on the older data, then test once on the most recent 6–12 months without changing anything.
3. **Forward-test** with alerts only (or demo) for 4–8 weeks. Compare `/performance` with the backtest.
4. Go live only if the expectancy that held up on unseen data is clearly positive after costs, and the worst drawdown at your risk size fits your prop firm's daily and total limits.

## Project layout
```
run_bot.py                    live scanner
backtest.py                   backtester CLI (--models to combine models)
walkforward.py                walk-forward test CLI
tools/                        MT5 history export, sample data download
trading_bot/config.py         every setting, trading costs
trading_bot/core/strategy.py  the engine (used live AND in backtests)
trading_bot/core/models.py    named SMC models (presets of the engine)
trading_bot/core/lifecycle.py order -> fill -> win/loss (used live AND in backtests)
trading_bot/core/risk.py      portfolio rules + position size (live AND backtests)
trading_bot/core/timeframes.py closed-candle handling, broker server-time H4/D1
trading_bot/core/data_fetcher.py  Yahoo/Binance/MT5 data
trading_bot/core/market_monitor.py scanner loop
trading_bot/core/store.py     SQLite store
trading_bot/core/alert_system.py  Telegram outbox
trading_bot/core/news.py      economic calendar
trading_bot/api/main.py       read-only dashboard API
trading_bot/backtest/         backtest engine, report, walk-forward, frozen v2 strategy for comparison
trading_bot/lab/              strategy lab: strategy families + pass/fail runner (lab.py)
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
