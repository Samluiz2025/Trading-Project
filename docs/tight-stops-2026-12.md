# Higher-timeframe target, lower-timeframe stop (14 Dec 2026)

**Idea (Samuel):** a move that's small in R on a higher-timeframe stop is a large R on a tight 15-minute stop. So keep the setup and the target, and shrink the stop.

**Test:** take every gold signal of the two families that work (`sweep_bos`, `donchian`), shrink the stop and either
- keep the **same target price**, so the RR multiple grows, or
- keep the **same R multiple**, so the target moves closer.

Same costs as before. A trade is skipped when spread and commission would be more than 15% of the tighter risk. Data: XAUUSD 2023-01 → 2026-12.

## Results

| Strategy | Stop | Target | Avg RR | Trades | Win % | R/trade | Total R | Max DD | Longest losing run |
|---|---|---|---|---|---|---|---|---|---|
| sweep_bos | 100% | – | 3 | 63 | 41 | +0.61 | +38 | −8.3 | 8 |
| sweep_bos | **50%** | **same price** | 6 | 58 | 29 | **+0.99** | **+57** | −7.5 | 7 |
| sweep_bos | 50% | same R | 3 | 50 | 40 | +0.54 | +27 | −6.7 | 6 |
| sweep_bos | 25% | same price | 12 | 37 | 11 | +0.32 | +12 | −21.1 | 19 |
| sweep_bos | 10% | same price | 30 | 11 | 9 | +1.72 | +19 | −9.8 | 9 |
| donchian | 100% | – | 2 | 286 | 42 | +0.24 | +67 | −19.4 | 11 |
| donchian | 50% | same price | 4 | 350 | 27 | +0.30 | +105 | −18.4 | 13 |
| donchian | **25%** | **same price** | 8 | 354 | 18 | **+0.56** | **+197** | −28.9 | 18 |
| donchian | 25% | same R | 2 | 452 | 37 | +0.04 | +19 | −19.4 | 9 |
| donchian | 10% | same price | 20 | 178 | 10 | +1.02 | +182 | −55.3 | 37 |
| donchian | 10% | same R | 2 | 205 | 26 | −0.33 | −67 | −70.8 | 11 |

- **Only "same target price" works.** Tightening the stop and keeping a small R target makes results worse.
- **Going too tight** (10% of the stop) produces huge losing streaks (37 in a row) and drawdowns.

**Checks:**
- **5-minute candles:** I replayed the trades on M5 candles, which settle whether a tight stop or the target was hit first inside a 15-minute candle. Not one of 487 trades changed outcome.
- **Every year positive:**
  - sweep_bos at 50% stop: +2.02, +1.07, +0.32, +0.97 R/trade
  - donchian at 25% stop: +0.83, +0.31, +0.87, +0.25 R/trade
- **Chosen in advance?** I picked these stop sizes after seeing the table. Choosing on 2023–24 alone would have picked the same sizes, and both stay positive in 2025–26.
- **Lab rules:** `sweep_bos_tight`, `sweep_bos_wide_tight` and `donchian_tight` pass all six lab rules (see `python lab.py`).

## As a portfolio (separate SMC and trend slots)

| Combination | Trades/week | Win % | R/trade | **R/week** | Max DD | Worst week | Losing streak | R by year 2023 / 24 / 25 / 26 |
|---|---|---|---|---|---|---|---|---|
| normal stops (previous default) | 2.1 | 40 | +0.30 | +0.62 | −17.2R | −4.1R | 14 | 9 / 11 / 61 / 41 |
| SMC 50% + trend 50% | 2.3 | 27 | +0.46 | +1.07 | −22.0R | −6.3R | 15 | 30 / 33 / 93 / 52 |
| **SMC 50% + trend 25% (new default)** | 2.4 | 21 | +0.65 | **+1.54** | −20.9R | −7.2R | 18 | 42 / 50 / 145 / 63 |

**Costs decide how much of this you keep:**

| Costs | Trades | R/trade | R/week | Max DD |
|---|---|---|---|---|
| as modelled (gold $0.35) | ~470 | +0.65 | +1.54 | −20.9R |
| ×2 | 253 | +0.48 | +0.63 | −21.6R |
| ×3 | 170 | +0.46 | +0.57 | −17.5R |

With higher costs the filter skips the tightest trades, so the result falls back to roughly the old default but stays positive. **Check your real gold spread and commission in MT5 and set `XAUUSD` in `COSTS` (`trading_bot/config.py`) to it.**

## What changed live
- **New default models:** `sweep_bos_tight` (🅰), `sweep_bos_wide_tight` (🅱) and `donchian_tight` (📈).
- **Alerts show each model's own evidence**, including its win rate, so you're not surprised by streaks.
- **Circuit breaker** at 25R. At the default 0.5% risk that's about 12.5% of the account, inside NairaTrader's reported 20% maximum drawdown.
- **To go back to normal stops:** `SCANNER_MODELS=sweep_bos,sweep_bos_wide,donchian`.

## What to expect
- **About 4 out of 5 trades lose.** Losing streaks of 10–18 trades are normal for this setup.
- **The profit comes from the wins:** each one is 6R (SMC) or 8R (trend).
- **Worst backtest week:** −7.2R, about −3.6% at 0.5% risk.
- **Average:** about +1.5R a week, roughly +40% a year at 0.5% risk. That's still a backtest; forward-test it for 4–8 weeks before trading real money.
