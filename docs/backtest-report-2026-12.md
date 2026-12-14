# Backtest report – engine v3 vs v2 (14 Dec 2026)

## Data and method
- **Data:** 15-minute candles, 26 Mar – 25 Sep 2026, 15 instruments: EURUSD, GBPUSD, AUDUSD, USDCAD, USDCHF, USDJPY, EURGBP, EURJPY, XAUUSD, USOIL, NAS100, SP500, US30, GER40, JPN225. Free MIT-licensed samples from github.com/getdata-finance (`tools/download_sample_data.py`). The first ~40 trading days are warm-up for the daily bias, so signals start mid-May.
- **Same rules live and in the test:** the backtest calls the live `strategy.run()` and the live order lifecycle. A month of live-scanner replay (June 2026, 2,112 scan cycles) produced the identical 12 trades with identical outcomes.
- **No look-ahead:** every signal was re-generated with all later candles removed and came out identical (48/48 checked, plus a unit test).
- **Honest fills:**
  - A limit order only counts once price actually trades at the entry.
  - If the target is reached first, the trade is `MISSED`, not a win.
  - If a candle hits both the stop and the target, the stop counts.
  - On the candle that fills the order, only the stop is checked.
- **Costs:** spread, commission and slippage per instrument (e.g. EURUSD 1.0 pip, XAUUSD $0.35, US30 3 points). Results are in R after costs. The figures are in `trading_bot/config.py`.
- **Portfolio rules:** at most 3 open trades, at most 2 USD-major trades on the same side, a daily stop at −3R, and one trade per symbol.

## Old v2 engine vs new v3 engine (same data, same costs)

| | v2 (old scoring engine) | v3 (rebuilt SMC model) |
|---|---|---|
| Signals | 5,315 (44 per day) | 100 (about 1 per day) |
| Filled trades | 4,799 | 53 |
| Win rate | 22.2% | 26.4% |
| Avg win / avg loss | +3.01R / −1.03R | +2.93R / −1.05R |
| **Expectancy per trade (net)** | **−0.138R** | **−0.001R** |
| Expectancy before costs | −0.072R | +0.057R |
| Profit factor | 0.83 | 1.00 |
| Max drawdown | −861R | −15.9R |
| Chance the true expectancy is > 0 (bootstrap) | 0% | 48% |

**Reading it:**
- **v2 has a negative edge, and it isn't bad luck** (t-stat −5.3). At 1% risk per trade it would have lost 663% of the account over these six months. This matches the live journal (9 wins / 18 losses).
- **v3 breaks even after costs.** That's a large improvement, but it is **not yet a proven edge**: 53 trades is far too few to tell a small edge from zero.

## Sensitivity (decided in advance, not tuned)

| Variant | Filled | Win % | Exp. R | Total R | PF | Max DD R | P(edge>0) | 1st half R | 2nd half R |
|---|---|---|---|---|---|---|---|---|---|
| default (OB top, 3R, no BE) | 53 | 26.4 | −0.00 | −0.0 | 1.00 | −15.9 | 48% | +0.17 | −0.17 |
| entry at OB middle | 33 | 18.2 | −0.33 | −10.8 | 0.62 | −17.1 | 13% | −0.06 | −0.58 |
| target 2R | 52 | 34.6 | −0.02 | −0.9 | 0.97 | −16.1 | 43% | +0.33 | −0.36 |
| target 4R | 50 | 16.0 | −0.26 | −12.9 | 0.71 | −27.0 | 17% | +0.14 | −0.65 |
| breakeven at +1R | 54 | 20.4 | +0.09 | +5.0 | 1.18 | −9.9 | 65% | +0.16 | +0.02 |
| TP at nearest H1 liquidity | 4 | – | – | – | – | – | – | – | – |
| no H4 filter | 83 | 27.7 | +0.05 | +4.4 | 1.07 | −15.4 | 62% | +0.01 | +0.09 |
| order expiry 2h | 47 | 23.4 | −0.12 | −5.6 | 0.85 | −20.6 | 29% | +0.16 | −0.38 |
| order expiry 8h | 60 | 30.0 | +0.14 | +8.6 | 1.19 | −9.1 | 75% | +0.14 | +0.14 |
| London session only | 24 | 16.7 | −0.40 | −9.6 | 0.55 | −18.2 | 9% | −0.72 | −0.07 |
| New York session only | 31 | 32.3 | +0.24 | +7.5 | 1.34 | −9.5 | 71% | +0.81 | −0.29 |

**Every difference here is within noise.** The bootstrap 90% range for any of these expectancies is roughly ±0.4R. Picking the best row would be curve-fitting, so the defaults stay as they were set before testing. A few variants are worth re-testing on longer data because they are positive in both halves: **breakeven at +1R**, **8-hour order expiry** and **no H4 filter**.

## What would make this trustworthy
1. **2–3 years of data from your own broker.** Run `python tools/export_mt5_history.py --years 3`, then `python backtest.py --data data/history`.
2. **Walk-forward test:** choose the settings on the first ~2 years, then run once on the last 6–12 months without changing anything. Only trust a result that holds on data it never saw.
3. **Forward test:** run the scanner with Telegram for 4–8 weeks without trading it (or on demo), then compare the live results in `/performance` with the backtest.
4. **Go live on the prop account only if** the out-of-sample expectancy is clearly positive after costs (roughly ≥ +0.15R over ≥ 150 trades) and the worst drawdown at your risk size fits inside the firm's daily and total limits.
