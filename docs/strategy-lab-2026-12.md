# Strategy lab – gold 2023–2026 (14 Dec 2026)

**Why:** you aren't up to date with which strategies currently work, so the bot has to find out. The lab runs very different, well-known strategy families through the same honest backtest:
- the shared order lifecycle (no wins without a fill; if a candle hits both stop and target, the stop counts)
- per-instrument costs (gold $0.35 per trade)
- closed candles only, checked by a no-look-ahead test for every family

Every family uses **textbook settings chosen before testing**. Its small parameter grid is used only to check robustness.

**Data:** XAUUSD spot (Dukascopy), 2 Jan 2023 – 4 Dec 2026, M15, 196 weeks. Rebuild it with `tools/build_gold_history.py`, then run `python lab.py --data data/gold`.

## Pass rules (fixed in `trading_bot/lab/run.py` before running)
All six must hold, using the family's default settings:
1. ≥ 40 filled trades
2. ≥ +0.15R per trade after costs
3. bootstrap P(true expectancy > 0) ≥ 90%
4. positive in ≥ 3 of the 4 years
5. positive in the most recent year
6. median over the parameter grid > 0

**WATCH** = positive but fails a rule. **FAIL** = zero or negative.

## Results
| Verdict | Strategy | Type | Trades | Trades/week | Win % | R/trade | R/week | Max DD (R) | P(edge>0) | Grid median R | Grid positive |
|---|---|---|---|---|---|---|---|---|---|---|---|
| PASS | sweep_bos | SMC | 63 | 0.33 | 41.3 | 0.607 | 0.2 | -8.34 | 99.2 | 0.398 | 4/4 |
| PASS | sweep_bos_fvg | SMC | 43 | 0.22 | 37.2 | 0.447 | 0.1 | -5.83 | 92.8 | 0.38 | 4/4 |
| PASS | sweep_bos_wide | SMC | 127 | 0.65 | 37.0 | 0.431 | 0.28 | -14.33 | 99.3 | 0.293 | 4/4 |
| PASS | donchian | Trend | 286 | 1.47 | 42.0 | 0.235 | 0.34 | -19.44 | 99.7 | 0.328 | 6/6 |
| WATCH | ny_reversal | SMC | 35 | 0.18 | 37.1 | 0.438 | 0.08 | -6.35 | 89.2 | 0.256 | 4/4 |
| WATCH | london_judas | SMC | 17 | 0.09 | 29.4 | 0.101 | 0.01 | -6.62 | 58.1 | 0.117 | 3/4 |
| WATCH | london_breakout | Session breakout | 608 | 2.97 | 41.4 | 0.016 | 0.05 | -38.33 | 61.5 | 0.045 | 8/8 |
| WATCH | ema_pullback | Trend | 184 | 0.94 | 34.8 | 0.012 | 0.01 | -15.65 | 53.3 | 0.046 | 5/6 |
| FAIL | ny_orb | Session breakout | 741 | 3.62 | 46.7 | -0.002 | -0.01 | -21.5 | 47.2 | -0.001 | 3/8 |
| FAIL | rsi2 | Mean reversion | 761 | 3.87 | 51.1 | -0.011 | -0.04 | -37.95 | 37.7 | -0.037 | 1/6 |
| FAIL | bb_fade | Mean reversion | 449 | 2.21 | 44.8 | -0.069 | -0.15 | -46.96 | 8.8 | -0.006 | 3/6 |

| Strategy | What it does | R/trade by year (trades) | Failed rules |
|---|---|---|---|
| sweep_bos | H1/PD liquidity sweep -> M15 BOS -> order-block limit, 3R | 2023: +1.33 (15) · 2024: -0.11 (17) · 2025: +0.81 (13) · 2026: +0.54 (18) | – |
| sweep_bos_fvg | as sweep_bos, entry in the displacement's fair-value gap | 2023: +1.93 (8) · 2024: +0.04 (11) · 2025: -0.23 (10) · 2026: +0.41 (14) | – |
| sweep_bos_wide | sweep_bos + Asian/London ranges, no H4 filter | 2023: +0.58 (29) · 2024: -0.01 (42) · 2025: +0.74 (27) · 2026: +0.64 (29) | – |
| donchian | H1 close breaks the 48h high/low with the daily trend, 2xATR stop | 2023: -0.16 (51) · 2024: +0.18 (67) · 2025: +0.41 (101) · 2026: +0.33 (67) | – |
| ny_reversal | London range swept at the NY open -> M15 BOS | 2023: +0.64 (7) · 2024: -0.17 (9) · 2025: +0.29 (9) · 2026: +0.98 (10) | >=40 trades, P(edge>0)>=90% |
| london_judas | Asian range swept at the London open -> M15 BOS | 2023: +1.58 (3) · 2024: -1.10 (5) · 2025: +0.93 (6) · 2026: -1.03 (3) | >=40 trades, >=+0.15R/trade, P(edge>0)>=90%, >=3 of 4 years positive, 2026 positive |
| london_breakout | Asian range broken 07-10 London, flat at 17:00 | 2023: -0.13 (173) · 2024: +0.04 (162) · 2025: -0.10 (161) · 2026: +0.37 (112) | >=+0.15R/trade, P(edge>0)>=90%, >=3 of 4 years positive |
| ema_pullback | trend up, dip to H1 EMA50, bullish close back over EMA20 | 2023: +0.12 (38) · 2024: -0.15 (47) · 2025: +0.04 (54) · 2026: +0.06 (45) | >=+0.15R/trade, P(edge>0)>=90% |
| ny_orb | 09:30-10:30 NY range broken until 13:00, flat at 16:00 | 2023: +0.03 (183) · 2024: -0.06 (187) · 2025: +0.01 (199) · 2026: +0.02 (172) | >=+0.15R/trade, P(edge>0)>=90%, grid median > 0 |
| rsi2 | RSI(2) extreme against the daily trend's pullback, 24h stop | 2023: -0.19 (165) · 2024: -0.01 (189) · 2025: +0.14 (208) · 2026: -0.02 (199) | >=+0.15R/trade, P(edge>0)>=90%, >=3 of 4 years positive, 2026 positive, grid median > 0 |
| bb_fade | ranging market (ADX<20): fade a close outside the 2SD band to the mean | 2023: +0.09 (126) · 2024: -0.11 (115) · 2025: +0.00 (115) · 2026: -0.32 (93) | >=+0.15R/trade, P(edge>0)>=90%, >=3 of 4 years positive, 2026 positive, grid median > 0 |

**Reading it:**
- **Four strategies pass**: three SMC variants and the **Donchian 48-hour breakout** (trend-following).
- Session breakouts (London, NY opening range) and EMA pullbacks come out at about zero after costs.
- Mean reversion (RSI(2), Bollinger fade) loses on gold.
- The SMC models' edge isn't a fluke of the settings: every setting in their grids is positive.

## Stress tests on the winners
| Strategy | Normal: trades, R/trade | **Double costs** | Buys | Sells |
|---|---|---|---|---|
| sweep_bos | 63, +0.61 | 53, +0.67 | 45, +0.65 | 18, +0.51 |
| sweep_bos_wide | 127, +0.43 | 97, +0.54 | 93, +0.42 | 34, +0.48 |
| sweep_bos_fvg | 43, +0.45 | 39, +0.37 | 31, +0.38 | 12, +0.62 |
| donchian | 286, +0.24 | 285, +0.21 | 218, +0.28 | 68, **+0.08** |

- **Costs aren't what makes these work.** With double costs the cost filter skips the tightest-stop SMC trades, so their R per trade even rises.
- **Donchian's edge is mostly on buys**, which is typical of trend-following in a rising market. Expect weaker results if gold enters a long downtrend.

## Running them together
Each strategy has its own trade slot: one SMC trade and one trend trade may be open on gold at the same time.

| Combination | Trades | R/trade | Total R | **R/week** | Max DD | Worst week |
|---|---|---|---|---|---|---|
| sweep_bos alone | 63 | +0.61 | +38.2 | +0.20 | −8.3R | −2.0R |
| donchian alone | 286 | +0.24 | +67.3 | +0.35 | −19.4R | −3.2R |
| sweep_bos + donchian | 349 | +0.30 | +105.5 | **+0.54** | −15.7R | −4.1R |
| sweep_bos_wide + donchian (A+B+T, the live default) | 413 | +0.30 | +122.0 | **+0.62** | −17.2R | −4.1R |

The two families' losing streaks rarely overlap, so the combined drawdown is *smaller* than Donchian's alone.

## What changed live
- **Default models:** `sweep_bos` (🅰 A), `sweep_bos_wide` (🅱 B, extra signals) and `donchian` (📈 **TREND**, market orders) on `XAUUSD`. Every other symbol is watch-only.
- **Separate slots:** SMC trades and trend trades don't block each other. Two SMC trades or two trend trades on one symbol still do.
- **Risk defaults:** `RISK_RISK_PER_TRADE_PCT` = **0.5%**. At that size the worst backtest stretch (−17R) is about −8.6%, inside NairaTrader's reported 20% limit; at 1% it would be −17%.
- **Circuit breaker:** `RISK_PAUSE_DRAWDOWN_R` = 20R, about 1.2× the worst backtest drawdown.
- **Expectation from the backtest:** about 2 trades a week and **+0.6R a week**, roughly +30R a year, or about +15% at 0.5% risk. Expect losing weeks: about half of all weeks with trades were negative.

## Limits
- One instrument. Four years that included a strong gold bull market.
- 11 families were tested, so one of them passing by luck is possible. The strict rules, all six at once, make that unlikely, but forward-testing is still the final check.
- Dukascopy spot prices aren't your broker's prices.
- On the 6-month, 15-symbol sample Donchian was only +0.03R per trade (206 trades), so it isn't validated anywhere except gold.

## Next
Export 2–3 years per symbol from MT5 and run `python lab.py --data data/history`. Every symbol where a family passes can join `SCANNER_TRADE_SYMBOLS`. That's the safe way to more trades per week.
