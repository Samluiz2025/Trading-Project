"""
prop_planner.py – turn the bot's backtest into money: what each account size and
risk level earns per week/month, and how likely a prop challenge is to pass.

  python tools/prop_planner.py --data data/gold
  python tools/prop_planner.py --data data/gold --target-pct 8 --max-dd-pct 10 --dd-mode trailing

How: runs the live default models (the same A/B/T setups and risk rules as the
scanner) on the history, then replays the real trades thousands of times in a
random order of 4-week blocks (so losing streaks stay realistic).
Backtests are not promises – use this to choose a SAFE risk size and account plan.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trading_bot.backtest.data import load_folder  # noqa: E402
from trading_bot.backtest.engine import simulate  # noqa: E402
from trading_bot.config import Settings  # noqa: E402
from trading_bot.core import strategy  # noqa: E402
from trading_bot.core.models import is_lab_model, lab_signals, model_config  # noqa: E402


def live_trades(bundles: dict, settings: Settings) -> pd.DataFrame:
    """Closed trades of the live default models under the live risk rules."""
    trade_syms = {s.upper() for s in settings.runtime.trade_symbols}
    sigs, seen = [], set()
    for name in [m.lower() for m in settings.runtime.models]:
        for sym, b in bundles.items():
            if sym not in trade_syms:
                continue
            got = lab_signals(name, b) if is_lab_model(name) else \
                [s.to_dict() for s in strategy.run(b, model_config(name, settings.strategy)).signals]
            for s in got:
                if s["signal_id"] not in seen:
                    seen.add(s["signal_id"])
                    sigs.append(s)
    sigs.sort(key=lambda s: (s["signal_time"], s["symbol"]))
    risk = replace(settings.risk, max_signals_per_day=settings.risk.max_trade_signals_per_day)
    t = simulate(sigs, bundles, replace(settings, risk=risk))
    if t.empty:
        return t
    t = t[t["status"].isin(["WIN", "LOSS", "BE"])].copy()
    t["exit_ts"] = pd.to_datetime(t["exit_time"], utc=True)
    return t.sort_values("exit_ts")


def weekly_trades(t: pd.DataFrame) -> list[list[float]]:
    """List of weeks, each the R results of the trades that closed that week (empty weeks kept)."""
    wk = t["exit_ts"].dt.tz_convert(None).dt.to_period("W")
    allw = pd.period_range(wk.min(), wk.max(), freq="W")
    by = t.groupby(wk)["r_net"].apply(list)
    return [by.get(w, []) for w in allw]


def bootstrap_paths(weeks: list, n_weeks: int, sims: int, block: int = 4, seed: int = 11):
    rng = np.random.default_rng(seed)
    starts = np.arange(0, max(1, len(weeks) - block + 1))
    for _ in range(sims):
        path = []
        while len(path) < n_weeks:
            s = int(rng.choice(starts))
            path.extend(weeks[s:s + block])
        yield path[:n_weeks]


def money(x: float) -> str:
    return f"-${-x:,.0f}" if x < 0 else f"${x:,.0f}"


def challenge(weeks, risk_pct, target_pct, max_dd_pct, dd_mode, horizon, sims):
    passed, failed, weeks_to_pass = 0, 0, []
    for path in bootstrap_paths(weeks, horizon, sims):
        eq = peak = 0.0
        outcome = None
        for wi, week in enumerate(path):
            for r in week:
                eq += r * risk_pct
                peak = max(peak, eq)
                floor = -max_dd_pct if dd_mode == "static" else peak - max_dd_pct
                if eq <= floor:
                    outcome = "fail"
                    break
                if eq >= target_pct:
                    outcome = "pass"
                    break
            if outcome:
                break
        if outcome == "pass":
            passed += 1
            weeks_to_pass.append(wi + 1)
        elif outcome == "fail":
            failed += 1
    return passed / sims, failed / sims, (float(np.median(weeks_to_pass)) if weeks_to_pass else None)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--risk", nargs="*", type=float, default=[0.25, 0.5, 0.75, 1.0])
    ap.add_argument("--accounts", nargs="*", type=float, default=[10_000, 25_000, 50_000, 100_000, 200_000])
    ap.add_argument("--target-pct", type=float, default=10.0, help="challenge profit target")
    ap.add_argument("--max-dd-pct", type=float, default=20.0, help="max loss allowed by the firm")
    ap.add_argument("--dd-mode", choices=["static", "trailing"], default="static",
                    help="static = measured from the starting balance; trailing = from the highest balance")
    ap.add_argument("--horizon-weeks", type=int, default=26)
    ap.add_argument("--split", type=float, default=80.0, help="your profit split on a funded account, %%")
    ap.add_argument("--sims", type=int, default=4000)
    ap.add_argument("--out", default="backtest_results/prop_plan.md")
    a = ap.parse_args(argv)

    s = Settings.from_env()
    bundles = load_folder(a.data)
    t = live_trades(bundles, s)
    if t.empty:
        sys.exit("No trades – check --data and SCANNER_TRADE_SYMBOLS")
    weeks = weekly_trades(t)
    wr = np.array([sum(w) for w in weeks])
    lines = [f"# Prop plan – {', '.join(sorted(set(t['symbol'])))} · models {', '.join(s.runtime.models).lower()}", "",
             f"Backtest: {len(t)} trades over {len(weeks)} weeks · **{wr.mean():+.2f}R per week on average** · "
             f"weeks: {(wr > 0).mean():.0%} up, {(wr < 0).mean():.0%} down, {(wr == 0).mean():.0%} without a closed trade · "
             f"worst week {wr.min():+.1f}R · best week {wr.max():+.1f}R", "",
             "## Money per week (average) and a bad month (1 in 10)", "",
             "| Risk per trade | " + " | ".join(f"${x:,.0f} account" for x in a.accounts) + " |",
             "|---|" + "---|" * len(a.accounts)]
    months = np.array([sum(sum(w) for w in p) for p in bootstrap_paths(weeks, 4, a.sims)])
    for r in a.risk:
        cells = []
        for acc in a.accounts:
            per_r = acc * r / 100
            cells.append(f"{money(wr.mean() * per_r)}/wk · bad month {money(np.percentile(months, 10) * per_r)}")
        lines.append(f"| {r}% | " + " | ".join(cells) + " |")
    lines += ["", f"## Challenge: +{a.target_pct}% before −{a.max_dd_pct}% ({a.dd_mode}), within {a.horizon_weeks} weeks", "",
              "| Risk per trade | Pass | Fail | Neither (time ran out) | Median weeks to pass | Funded: your monthly payout per $100k |",
              "|---|---|---|---|---|---|"]
    for r in a.risk:
        p, f, med = challenge(weeks, r, a.target_pct, a.max_dd_pct, a.dd_mode, a.horizon_weeks, a.sims)
        payout = wr.mean() * 52 / 12 * r / 100 * 100_000 * a.split / 100
        lines.append(f"| {r}% | {p:.0%} | {f:.0%} | {1 - p - f:.0%} | {med if med else '–'} | ${payout:,.0f} |")
    lines += ["", "*Replays of past trades in random order (4-week blocks). The real future can be worse; "
              "forward-test first and keep the risk where the fail rate is low.*"]
    md = "\n".join(lines) + "\n"
    print(md)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(md, encoding="utf-8")
    print(f"Saved {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
