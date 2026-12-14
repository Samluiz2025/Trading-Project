# Can we get 5 signals a day and +10R a week? (14 Dec 2026)

**Goal asked for:** at least 5 signals a day, with at most 2 "good" ones, and about +10R a week.

**Data:**
- XAUUSD spot gold: 4 years of M15 and M5 candles built from Dukascopy ticks (196 weeks).
- 15 instruments: the Mar–Sep 2026 M15 sample (18 weeks).
- Same costs, fill rules and portfolio rules as the other reports. All figures are after costs.

## 1. Loosening the rules to get more signals
Each row keeps the changes of the rows above it.

**Gold, 2023–2026**

| Rules | Signals/day | Trades/day | R/trade | R/week | Max DD | P(edge>0) |
|---|---|---|---|---|---|---|
| v3 default | 0.11 | 0.06 | **+0.61** | +0.20 | −8.3R | 99% |
| + no H4 filter | 0.16 | 0.10 | +0.44 | +0.22 | −7.8R | 99% |
| + Asian/London ranges as liquidity | 0.22 | 0.13 | +0.43 | **+0.28** | −14.3R | 99% |
| + any hour of the day | 0.34 | 0.19 | +0.08 | +0.08 | −24.8R | 70% |
| + 12h window for the BOS | 0.36 | 0.20 | +0.06 | +0.06 | −26.9R | 70% |
| + no daily bias (both directions) | 0.90 | 0.42 | −0.08 | −0.16 | −47.6R | 18% |

**15 instruments, Mar–Sep 2026**

| Rules | Signals/day | Trades/day | R/trade | R/week |
|---|---|---|---|---|
| v3 default | 1.1 | 0.6 | −0.00 | −0.0 |
| + no H4 filter | 1.8 | 0.9 | +0.05 | +0.3 |
| + Asian/London ranges | 2.5 | 1.2 | −0.11 | −0.6 |
| + any hour | 4.3 | 1.8 | −0.17 | −1.6 |
| + no daily bias (**≈5 trades a day**) | 16.1 | 4.4 | **−0.23** | **−5.0** |

**Lower-timeframe entries (gold, M5 instead of M15)**

| Variant | Trades/day | R/trade |
|---|---|---|
| M5 entry, H1 liquidity | 0.07 | +0.31 |
| M5 entry, H1 liquidity, all pools, no H4 | 0.12 | +0.02 |
| M5 entry, M15 liquidity | 0.22 | −0.25 |
| M5 entry, M15 liquidity, all pools, no H4 | 0.31 | −0.18 |

**Conclusion:**
- Each step that adds signals removes edge.
- The only frequency gain that keeps a clear edge is the "wide" rule set on gold: no H4 filter, plus the Asian/London ranges as liquidity. It roughly doubles the trades, and the **extra** trades earned **+0.24R each** (65 trades).
- On the other 15 instruments the same extra trades lost **−0.19R** each.

## 2. What +10R a week would need

| Edge per trade | Trades a week for +10R |
|---|---|
| +0.61R (gold A-setups) | 16 |
| +0.43R (gold A+B) | 23 |
| +0.24R (gold B only) | 42 |
| +0.10R (trend entries without SMC) | 100 |

- Gold A+B produces about **0.65 trades a week, ≈ +0.28R a week** (≈ +14R a year).
- +10R a week is roughly **35×** what any tested edge delivers.
- At 1% risk, +10R a week is +10% a week. That's more than a typical prop challenge asks for in its entire phase.
- Raising the risk per trade raises the drawdown by the same factor. At 2% risk, gold's worst stretch would be about −17%, close to a 20% limit.

## 3. What was built instead
The scanner now labels every setup by **tier**:

| Tier | Where | Evidence (shown in the alert) |
|---|---|---|
| 🅰 **A-setup** | validated symbols (`trade_symbols`, default XAUUSD), `sweep_bos` | +0.61R/trade, 63 trades |
| 🅱 **B-setup** | validated symbols, extra signals of `sweep_bos_wide` | +0.24R/trade, 65 trades |
| 👀 **Watch only** | every other symbol, both models | not validated – paper-tracked |

- **Caps:** A/B setups are capped at **2 a day** (`RISK_MAX_TRADE_SIGNALS_PER_DAY`). A comes before B, and the usual risk rules apply.
- **Watch setups** don't use risk slots, don't trigger the daily stop or the circuit breaker, and are tracked silently to build a forward record for each symbol. Across all 35 symbols they come to roughly 5–10 a day (a 2-week replay of 3 watch symbols produced 8).
- **Telegram:** the daily summary shows **this week's R** for A/B trades and the paper result of watch setups. `/performance` reports A/B and watch-only separately.

## 4. How to get more good signals a week
1. **Validate more symbols.** Export 2–3 years per symbol from MT5 (`tools/export_mt5_history.py`), then run `backtest.py` and `walkforward.py`. Add a symbol to `trade_symbols` only if it is clearly positive out of sample.
2. **Let watch symbols prove themselves.** After 30+ paper trades with a clearly positive result that matches its backtest, a symbol can be considered for promotion.
3. **Keep the risk per trade fixed.** More validated symbols raises R a week safely; more risk per trade raises the drawdown just as fast.
