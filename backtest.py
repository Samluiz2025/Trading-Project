"""
backtest.py – test the live strategy on historical candles.

Examples
  python backtest.py --data data/history
  python backtest.py --data data/history --symbols EURUSD GBPUSD XAUUSD
  python backtest.py --data data/history --set target_rr=2 --set entry_mode=ob_mid
  python backtest.py --data data/history --compare-legacy        # old v2 engine vs new

CSV files: one per symbol, named <SYMBOL>_15m.csv or <SYMBOL>_1m.csv with
columns datetime,open,high,low,close[,volume] (UTC). tools/export_mt5_history.py
writes exactly this format from your broker's MT5 terminal.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import fields
from pathlib import Path

import pandas as pd

from trading_bot.backtest import report
from trading_bot.backtest.data import load_folder
from trading_bot.backtest.engine import run_backtest
from trading_bot.config import Settings, StrategyConfig


def parse_overrides(pairs: list[str]) -> dict:
    types = {f.name: type(f.default) for f in fields(StrategyConfig)}
    out = {}
    for p in pairs or []:
        k, _, v = p.partition("=")
        if k not in types:
            sys.exit(f"Unknown strategy setting: {k}. Options: {', '.join(sorted(types))}")
        t = types[k]
        if v.lower() in ("none", "null", "off"):
            out[k] = None
        elif t is bool:
            out[k] = v.lower() in ("1", "true", "yes", "on")
        elif t in (int, float, str):
            out[k] = t(v)
        else:
            out[k] = float(v)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, help="folder with <SYMBOL>_15m.csv files")
    ap.add_argument("--symbols", nargs="*", default=None)
    ap.add_argument("--start", default=None, help="only count signals after this date (YYYY-MM-DD)")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override a strategy setting")
    ap.add_argument("--no-portfolio", action="store_true", help="ignore portfolio risk caps")
    ap.add_argument("--models", nargs="*", default=None,
                    help="run these models together (sweep_bos london_judas ny_reversal sweep_bos_discount)")
    ap.add_argument("--compare-legacy", action="store_true", help="also replay the old v2 engine")
    ap.add_argument("--out", default="backtest_results", help="output folder")
    a = ap.parse_args(argv)

    settings = Settings().with_strategy(**parse_overrides(a.set))
    bundles = load_folder(a.data, a.symbols)
    if not bundles:
        sys.exit(f"No CSV files found in {a.data}")
    print(f"Loaded {len(bundles)} symbols: {', '.join(bundles)}")

    trades = run_backtest(bundles, settings, portfolio=not a.no_portfolio, start=a.start, models=a.models)
    summary = report.summarize(trades, settings.risk.risk_per_trade_pct)
    boot = report.bootstrap_expectancy(trades) if not trades.empty else {}
    print(report.format_text("NEW ENGINE", summary, boot))
    if not trades.empty:
        for by in ("symbol", "session", "bias", "month"):
            b = report.breakdown(trades, by)
            if not b.empty:
                print(f"\n-- by {by} --\n{b.to_string()}")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    trades.to_csv(out / "trades_new.csv", index=False)
    result = {"settings": {f.name: getattr(settings.strategy, f.name) for f in fields(StrategyConfig)},
              "new": {**summary, **boot}}

    if a.compare_legacy:
        from trading_bot.backtest.legacy import legacy_backtest
        frames = []
        for sym, b in bundles.items():
            print(f"  replaying v2 on {sym} ...", flush=True)
            frames.append(legacy_backtest(b))
        legacy = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        ls = report.summarize(legacy, settings.risk.risk_per_trade_pct)
        lb = report.bootstrap_expectancy(legacy) if not legacy.empty else {}
        print("\n" + report.format_text("OLD v2 ENGINE (same data, same costs, honest fills)", ls, lb))
        legacy.to_csv(out / "trades_legacy_v2.csv", index=False)
        result["legacy_v2"] = {**ls, **lb}

    (out / "summary.json").write_text(json.dumps(result, indent=2, default=str))
    print(f"\nSaved trades and summary to {out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
