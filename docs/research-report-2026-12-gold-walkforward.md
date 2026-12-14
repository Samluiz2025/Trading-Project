# Research report: models, gold 2023–2026, walk-forward (14 Dec 2026)

## Questions
1. Can we do better than the breakeven result of the 6-month, 15-symbol test?
2. Should the strategy keep changing because "the market changes"?

## Data
- **XAUUSD spot gold, 2 Jan 2023 – 4 Dec 2026:** 92,902 fifteen-minute candles built from Dukascopy bid ticks (MIT-licensed GitHub repos; rebuild with `tools/build_gold_history.py`).
  - Gold rose from 1,839 to 3,793 (+106%) over this period.
  - Checked against the second gold source: the timing matches exactly (return correlation 0.985). Its prices sit about $13 higher because that file behaves like futures.
- **15 instruments, Mar–Sep 2026:** the sample from the first report.
- Same costs, fill rules and portfolio rules as before (see `backtest-report-2026-12.md`). All results are in R after costs.

## 1. The `sweep_bos` model on four years of gold
The settings were fixed in advance (OB-top entry, 3R target, no breakeven, 4-hour order expiry) and never tuned on this data.

| | Value |
|---|---|
| Filled trades | 63 (about 16 a year) |
| Win rate | 41.3% |
| **Expectancy (net)** | **+0.61R per trade** |
| Profit factor | 1.99 |
| Total | +38.2R |
| Max drawdown | −8.3R |
| Chance the edge is > 0 (bootstrap) | 99% |

- **By year:** 2023 +1.33R (15 trades) · 2024 −0.11R (17) · 2025 +0.81R (13) · 2026 +0.54R (18).
- **By direction:** buys +0.65R (45 trades), sells +0.51R (18 trades). It made money short as well, so it isn't just riding the bull market.

**Robustness.** Every nearby setting is still positive:

| Change | Trades | R/trade |
|---|---|---|
| target 2R | 61 | +0.29 |
| target 4R | 62 | +0.65 |
| breakeven at +1R | 68 | +0.38 |
| order expiry 8h | 67 | +0.51 |
| entry at OB middle | 41 | +0.62 |
| no H4 filter | 97 | +0.44 |
| reclaim within 2 bars | 61 | +0.66 |
| BOS window 4h | 59 | +0.72 |

**Is it just the trend?** As a baseline, take every day the daily and H4 bias agree and enter at the 08:00 London candle in the bias direction. Use the same stop size (2.6× M15 ATR), the same 3R target and the same costs, with no SMC conditions.
- Baseline: 559 trades, **+0.10R per trade**.
- A random set of 63 baseline trades matches `sweep_bos`'s +0.61R only **1.9%** of the time.
- So the sweep, BOS and order-block entry add a real edge on top of the trend.

## 2. Other models (same engine, same rules)

| Model | Gold 2023–26: trades, R/trade | 15 symbols Mar–Sep 2026: trades, R/trade |
|---|---|---|
| **sweep_bos** | 63, **+0.61** | 53, −0.00 |
| ny_reversal (London range swept at the NY open) | 35, +0.44 | 27, +0.14 |
| sweep_bos_discount (5-day premium/discount) | 19, +0.42 | 11, −0.69 |
| london_judas (Asian range swept at the London open) | 17, +0.10 | 14, −0.21 |

**Running models together doesn't help.** On gold, `sweep_bos` alone made +38.2R. Adding `ny_reversal` gave +34.4R, and adding `london_judas` as well gave +35.9R with a deeper drawdown. Only one trade per symbol can be open at a time, so the weaker models' trades take the place of `sweep_bos` trades.

## 3. Walk-forward: does adapting to the recent market help?
- Every 3 months, pick the best of 32 candidates (4 models × target 2R/3R × breakeven on/off × 4h/8h expiry) on the previous 12 months, then trade it on the next 3 unseen months.
- The score is mean R minus one standard error, with at least 10 trades. If no candidate scores above zero, it stands aside.
- Test windows run from March 2024 to December 2026.

| Approach (same test windows) | Trades | R/trade | Total |
|---|---|---|---|
| **Fixed v3 rules, never changed** | 45 | **+0.48** | **+21.5R** |
| Re-select the best candidate every 3 months | 34 | +0.24 | +8.0R |
| Typical (median) of all 32 candidates | – | – | +2.2R |

- The re-selection almost always kept `sweep_bos` and stood aside for 3 of the 12 windows. It still earned less than half of what the fixed rules made.
- On this data, chasing what worked recently costs money.
- **Markets do change, but the answer is a robust rule set plus a drawdown circuit breaker, not constant re-tuning.**

## What this means for live trading
1. **Focus on XAUUSD with `sweep_bos`.** It's the only instrument with enough history behind it, and it's your main market.
2. **Watch the other symbols without trading them** until 2–3 years of your broker's data confirm them (`tools/export_mt5_history.py`). In the 6-month sample the indices (NAS100, SP500, JPN225) and oil lost money.
3. **Risk size.** At 1% risk per trade the gold backtest's worst drawdown was about 8%. NairaTrader reportedly allows a 20% maximum drawdown. Expect roughly 1–2 gold trades a month. The backtest averaged +8R to +10R a year, but 2024 was slightly negative. That's modest, so profit will come from steady execution, not from trading more often.
4. **Forward-test for 4–8 weeks** with alerts only, and compare `/performance` with the numbers above.
5. **Circuit breaker:** new signals stop after a 12R drawdown (`RISK_PAUSE_DRAWDOWN_R`). That's about 1.5× the worst drawdown in the backtest. Resume only after reviewing the trades.

## Limits of this evidence
- One instrument, four years, 63 trades. Strong evidence for a retail system, but far from certain.
- It was a strong bull market in gold. Sells were profitable too, but there's no history from a long gold bear market.
- Dukascopy spot prices aren't your broker's prices. Spread and slippage around news and stop-outs can be worse than modelled ($0.35 per trade).
- The backtest has no news filter; the live scanner does.
