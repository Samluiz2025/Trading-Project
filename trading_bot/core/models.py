"""
models.py – named SMC models. Each is a preset of the one strategy engine,
so every model gets the same closed-candle handling, lifecycle, costs and
risk rules, and can be backtested and walk-forward tested the same way.

  sweep_bos          H1 swing / previous-day liquidity sweep -> M15 BOS (v3 default)
  london_judas       Asian-range high/low swept in the London open (07-10 London) -> M15 BOS
  ny_reversal        London-session high/low swept in the New York open (08-11 NY) -> M15 BOS
  sweep_bos_discount sweep_bos, but BUY only in discount / SELL only in premium of the 5-day range
  sweep_bos_fvg      sweep_bos, entry in the middle of the displacement's fair-value gap
  sweep_bos_tight    sweep_bos with half the stop and the same target (3R -> 6R)
  sweep_bos_wide_tight  sweep_bos_wide with half the stop and the same target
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
    "sweep_bos_fvg": {"entry_mode": "fvg"},
    "sweep_bos_tight": {"stop_fraction": 0.5},
    "sweep_bos_wide_tight": {"require_h4_alignment": False, "stop_fraction": 0.5,
                             "liquidity": ("h1_swing", "prev_day", "asian_range", "london_range")},
    "sweep_bos_wide": {
        "require_h4_alignment": False,
        "liquidity": ("h1_swing", "prev_day", "asian_range", "london_range"),
    },
}

# Strategy-lab models (different families, see trading_bot/lab/strategies.py) that passed
# the lab's fixed rules on gold 2023-26. Name -> default parameters.
LAB_MODELS: dict[str, dict] = {
    "donchian": {"n": 48, "rr": 2.0, "atr_mult": 2.0, "trend": True},
    "donchian_tight": {"n": 48, "rr": 2.0, "atr_mult": 2.0, "trend": True, "stop_frac": 0.25},
}

# Trades in the same slot exclude each other on a symbol; different slots may run side by side.
SLOTS = {"sweep_bos": "smc", "sweep_bos_wide": "smc", "sweep_bos_fvg": "smc", "sweep_bos_discount": "smc",
         "ny_reversal": "smc", "london_judas": "smc", "sweep_bos_tight": "smc", "sweep_bos_wide_tight": "smc",
         "donchian": "trend", "donchian_tight": "trend"}

# Which alert tier each model feeds on a validated symbol (anything else: first model A, others B).
MODEL_TIER = {"sweep_bos": "A", "sweep_bos_wide": "B", "donchian": "T",
              "sweep_bos_tight": "A", "sweep_bos_wide_tight": "B", "donchian_tight": "T"}

# Backtest evidence per model, shown in every alert (gold 2023-26, after costs).
MODEL_EVIDENCE = {
    "sweep_bos": "gold 2023-26: +0.61R/trade, 63 trades",
    "sweep_bos_wide": "gold 2023-26: extra trades +0.24R/trade",
    "donchian": "gold 2023-26: +0.24R/trade, 286 trades (stronger on buys)",
    "sweep_bos_tight": "gold 2023-26: +0.99R/trade, 58 trades, ~29% win rate – expect losing streaks",
    "sweep_bos_wide_tight": "gold 2023-26: part of a +1.5R/week portfolio, ~21% win rate",
    "donchian_tight": "gold 2023-26: +0.56R/trade, 354 trades, ~18% win rate – expect long losing streaks",
}


def slot_of(model: str | None) -> str:
    return SLOTS.get((model or "sweep_bos").lower(), (model or "sweep_bos").lower())


def is_lab_model(name: str) -> bool:
    return name.strip().lower() in LAB_MODELS


def lab_signals(name: str, bundle) -> list[dict]:
    from ..lab import strategies   # lazy: lab imports this module
    key = name.strip().lower()
    return getattr(strategies, key)(bundle, **LAB_MODELS[key])


# What each alert tier has shown in testing (docs/research-report-2026-12-gold-walkforward.md,
# docs/frequency-report-2026-12.md). Shown in every alert so you know what you are looking at.
TIER_EVIDENCE = {
    "A": "gold 2023-26 backtest: +0.61R/trade over 63 trades",
    "B": "gold 2023-26 backtest: +0.24R/trade over 65 trades",
    "T": "gold 2023-26 backtest: +0.24R/trade over 286 trades (stronger on buys)",
    "WATCH": "not validated for this symbol – paper-tracked only, do not trade yet",
}


def model_config(name: str, base: StrategyConfig | None = None, **overrides) -> StrategyConfig:
    key = name.strip().lower()
    if key not in MODELS:
        raise KeyError(f"Unknown model {name!r}. Available: {', '.join(MODELS)}")
    return replace(base or StrategyConfig(), **{**MODELS[key], **overrides, "model": key})
