# Prop plan (14 Dec 2026) – XAUUSD · models sweep_bos_tight, sweep_bos_wide_tight, donchian_tight

Backtest: 421 trades over 196 weeks · **+1.46R per week on average** · weeks: 34% up, 43% down, 23% without a closed trade · worst week -7.2R · best week +26.8R

## Money per week (average) and a bad month (1 in 10)

| Risk per trade | $10,000 account | $25,000 account | $50,000 account | $100,000 account | $200,000 account |
|---|---|---|---|---|---|
| 0.25% | $37/wk · bad month -$131 | $91/wk · bad month -$327 | $183/wk · bad month -$654 | $366/wk · bad month -$1,309 | $731/wk · bad month -$2,618 |
| 0.5% | $73/wk · bad month -$262 | $183/wk · bad month -$654 | $366/wk · bad month -$1,309 | $731/wk · bad month -$2,618 | $1,462/wk · bad month -$5,236 |
| 0.75% | $110/wk · bad month -$393 | $274/wk · bad month -$982 | $548/wk · bad month -$1,964 | $1,097/wk · bad month -$3,927 | $2,194/wk · bad month -$7,854 |
| 1.0% | $146/wk · bad month -$524 | $366/wk · bad month -$1,309 | $731/wk · bad month -$2,618 | $1,462/wk · bad month -$5,236 | $2,925/wk · bad month -$10,472 |

## Challenge: +10.0% before −20.0% (static), within 26 weeks

| Risk per trade | Pass | Fail | Neither (time ran out) | Median weeks to pass | Funded: your monthly payout per $100k |
|---|---|---|---|---|---|
| 0.25% | 50% | 0% | 50% | 16.0 | $1,267 |
| 0.5% | 81% | 0% | 19% | 10.0 | $2,535 |
| 0.75% | 90% | 0% | 10% | 7.0 | $3,802 |
| 1.0% | 92% | 2% | 6% | 6.0 | $5,070 |

## Challenge: +8.0% before −10.0% (trailing), within 26 weeks

| Risk per trade | Pass | Fail | Neither (time ran out) | Median weeks to pass | Funded: your monthly payout per $100k |
|---|---|---|---|---|---|
| 0.25% | 63% | 0% | 37% | 15.0 | $1,267 |
| 0.5% | 85% | 6% | 9% | 9.0 | $2,535 |
| 0.75% | 84% | 15% | 1% | 5.0 | $3,802 |
| 1.0% | 77% | 23% | 0% | 4.0 | $5,070 |

*Replays of past trades in random order (4-week blocks). The real future can be worse; forward-test first and keep the risk where the fail rate is low.*

## How to read this
- **Money grows with account size, not with more trades.** The same +1.5R a week is about $73 a week on $10k and $731 a week on $100k at 0.5% risk. Passing a bigger challenge, or getting scaled up after consistent months, is how income grows safely.
- **0.5% per trade is the best balance.** Under NairaTrader-style rules (20% max loss, no daily limit) almost nothing fails at 0.5–0.75%. Under stricter rules (10% trailing), 1% risk fails about 1 time in 4.
- **Weeks are lumpy.** About a third of weeks are up (34%), more are down (43%), and about a quarter have no closed trade (23%). The money comes from a few big weeks (best +27R). That's why the forward test is judged over 4–12 weeks, not day by day.

Re-run with your firm's exact rules:
```powershell
python tools\prop_planner.py --data data\gold --target-pct 10 --max-dd-pct 20 --dd-mode static
```
