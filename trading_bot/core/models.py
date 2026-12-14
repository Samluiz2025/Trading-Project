"""
models.py – named SMC models. Each is a preset of the one strategy engine,
so every model gets the same closed-candle handling, lifecycle, costs and
risk rules, and can be backtested and walk-forward tested the same way.

  sweep_bos          H1 swing / previous-day liquidity sweep -> M15 BOS (v3 default)
  london_judas       Asian-range high/low swept in the London open (07-10 London) -> M15 BOS
  ny_reversal        London-session high/low swept in the New York open (08-11 NY) -> M15 BOS
  sweep_bos_discount sweep_bos, but BUY only in discount / SELL only in premium of the 5-day range
  sweep_bos_wide     sweep_bos without the H4 filter and with Asian/London ranges as extra liquidity
                     (about 2x the signals; the extra ones earned less – used for B-setups)

All require the daily bias and H4 alignment. Add your own here.
"""
from __future__ import annotations

from dataclasses import replace

from ..config import StrategyConfig

MODELS: dict[str, dict] = {
    "sweep_bos": {},
    "london_judas": {
        "liquidity": ("asian_range",),
        "sessions": (("Europe/London", 7, 10, "London open"),),
        "bos_window_bars": 12,
    },
    "ny_reversal": {
        "liquidity": ("london_range",),
        "sessions": (("America/New_York", 8, 11, "New York open"),),
        "bos_window_bars": 12,
    },
    "sweep_bos_discount": {"require_discount": True, "discount_lookback_days": 5},
    "sweep_bos_wide": {
        "require_h4_alignment": False,
        "liquidity": ("h1_swing", "prev_day", "asian_range", "london_range"),
    },
}

# What each alert tier has shown in testing (docs/research-report-2026-12-gold-walkforward.md,
# docs/frequency-report-2026-12.md). Shown in every alert so you know what you are looking at.
TIER_EVIDENCE = {
    "A": "gold 2023-26 backtest: +0.61R/trade over 63 trades",
    "B": "gold 2023-26 backtest: +0.24R/trade over 65 trades",
    "WATCH": "not validated for this symbol – paper-tracked only, do not trade yet",
}


def model_config(name: str, base: StrategyConfig | None = None, **overrides) -> StrategyConfig:
    key = name.strip().lower()
    if key not in MODELS:
        raise KeyError(f"Unknown model {name!r}. Available: {', '.join(MODELS)}")
    return replace(base or StrategyConfig(), **MODELS[key], model=key, **overrides)
