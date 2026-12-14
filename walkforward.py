"""
walkforward.py – does adapting to recent markets actually make money?

  python walkforward.py --data data/history                         # 12m train / 3m test
  python walkforward.py --data data/history --train-months 6 --test-months 2
  python walkforward.py --data data/history --models sweep_bos ny_reversal
  python walkforward.py --data data/history --symbol-filter         # also drop symbols that lost in training

Every fold picks the best model+settings on the training window (score = mean R
minus one standard error, at least --min-trades trades), then trades it on the
next test window. Only test windows are reported. Needs 2+ years of data to mean
anything – use tools/export_mt5_history.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from trading_bot.backtest.data import load_folder
from trading_bot.backtest.report import bootstrap_expectancy, format_text
from trading_bot.backtest.walkforward import default_candidates, walk_forward
from trading_bot.config import Settings
from trading_bot.core.models import MODELS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--symbols", nargs="*", default=None)
    ap.add_argument("--models", nargs="*", default=None, help=f"subset of: {', '.join(MODELS)}")
    ap.add_argument("--train-months", type=int, default=12)
    ap.add_argument("--test-months", type=int, default=3)
    ap.add_argument("--min-trades", type=int, default=15)
    ap.add_argument("--metric", choices=["lower", "mean"], default="lower")
    ap.add_argument("--symbol-filter", action="store_true")
    ap.add_argument("--out", default="backtest_results")
    a = ap.parse_args(argv)

    bundles = load_folder(a.data, a.symbols)
    if not bundles:
        sys.exit(f"No CSV files in {a.data}")
    span = {s: (b.m15.index[0].date(), b.m15.index[-1].date()) for s, b in bundles.items()}
    print(f"Loaded {len(bundles)} symbols; data from {min(v[0] for v in span.values())} to {max(v[1] for v in span.values())}")
    base = Settings()
    cands = default_candidates(base, a.models)
    print(f"Testing {len(cands)} candidates (models x settings) ...")
    res = walk_forward(bundles, base, a.train_months, a.test_months, cands, a.min_trades, a.metric, a.symbol_filter)

    pd.set_option("display.width", 220)
    pd.set_option("display.max_colwidth", 60)
    print("\n-- folds (only TEST columns are out-of-sample) --")
    print(res["folds"].to_string(index=False))
    boot = bootstrap_expectancy(res["oos"]) if len(res["oos"]) else {}
    print("\n" + format_text("WALK-FORWARD, OUT-OF-SAMPLE", res["summary"], boot))
    d = res["baselines"][res["default_candidate"]]
    print(f"\n  fixed default ({res['default_candidate']}) on the same test windows: "
          f"{d['trades']} trades, {d['exp_r']} R/trade, {d['total_r']} R total")
    print(f"  median candidate on the same windows: {res['candidates_total_r_median']:.2f} R total; "
          f"{res['candidates_positive_share']:.0%} of candidates were positive")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    res["folds"].to_csv(out / "walkforward_folds.csv", index=False)
    res["oos"].drop(columns=["ts"], errors="ignore").to_csv(out / "walkforward_oos_trades.csv", index=False)
    (out / "walkforward_summary.json").write_text(json.dumps(
        {"summary": {**res["summary"], **boot}, "baselines": res["baselines"],
         "folds": res["folds"].to_dict("records")}, indent=2, default=str))
    print(f"\nSaved to {out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
