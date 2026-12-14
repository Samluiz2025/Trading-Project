"""
lab.py – the strategy lab: test every strategy family with the same honest
backtest and fixed pass/fail rules (see trading_bot/lab/run.py).

  python lab.py --data data/gold                 # writes backtest_results/lab/ + a markdown report
  python lab.py --data data/history --symbols EURUSD GBPUSD

Add your own family to trading_bot/lab/strategies.py and FAMILIES in run.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from trading_bot.backtest.data import load_folder
from trading_bot.lab.run import run_lab


def to_markdown(res: list[dict], span: str) -> str:
    lines = [f"# Strategy lab results ({span})", "",
             "| Verdict | Strategy | Type | Trades | Trades/week | Win % | R/trade | R/week | Max DD (R) | P(edge>0) | Grid median R | Grid positive |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res:
        lines.append(f"| {r['verdict']} | {r['family']} | {r['type']} | {r['trades']} | {r['trades_per_week']} | "
                     f"{r['win_rate']} | {r['r_per_trade']} | {r['r_per_week']} | {r['max_dd_r']} | {r['p_edge']} | "
                     f"{r['grid_median_r']} | {r['grid_positive']} |")
    lines += ["", "| Strategy | What it does | R/trade by year (trades) | Failed rules |", "|---|---|---|---|"]
    for r in res:
        yrs = " · ".join(f"{y}: {m:+.2f} ({n})" for y, (n, m) in r["years"].items())
        lines.append(f"| {r['family']} | {r['about']} | {yrs} | {', '.join(r['failed_checks']) or '–'} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--symbols", nargs="*", default=None)
    ap.add_argument("--out", default="backtest_results/lab")
    a = ap.parse_args(argv)
    bundles = load_folder(a.data, a.symbols)
    if not bundles:
        sys.exit(f"No CSV files in {a.data}")
    first = min(b.m15.index[0] for b in bundles.values()).date()
    last = max(b.m15.index[-1] for b in bundles.values()).date()
    span = f"{', '.join(bundles)} · {first} to {last}"
    print(f"Strategy lab on {span}")
    res = run_lab(bundles)
    md = to_markdown(res, span)
    print("\n" + md)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "lab_report.md").write_text(md, encoding="utf-8")
    (out / "lab_summary.json").write_text(json.dumps([{k: v for k, v in r.items() if k != "trades_df"} for r in res],
                                                     indent=2, default=str))
    for r in res:
        if not r["trades_df"].empty:
            r["trades_df"].to_csv(out / f"trades_{r['family']}.csv", index=False)
    print(f"Saved to {out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
