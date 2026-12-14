"""
config.py – every tunable number of the engine lives here.

Values can be overridden with environment variables (see `Settings.from_env`)
so the live scanner and the backtester always run the exact same rules.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields, replace
from typing import Optional


def _env(name: str, default, cast):
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    if cast is bool:
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if cast is tuple:
        return tuple(x.strip().upper() for x in raw.split(",") if x.strip())
    return cast(raw)


@dataclass(frozen=True)
class StrategyConfig:
    """Rules of the SMC model: daily bias -> H1 liquidity sweep -> M15 BOS -> order-block entry."""

    # Bias
    min_daily_bars: int = 40          # warm-up before the daily bias is trusted
    require_h4_alignment: bool = True  # H4 EMA20/50 must not point against the daily bias
    require_bias: bool = True          # False = also take sweeps against / without a daily bias

    # Liquidity sweep (H1 swing levels + previous day high/low)
    swing_strength: int = 2            # fractal: bars on each side of a swing point
    sweep_reclaim_bars: int = 3        # M15 bars price may stay beyond the level before closing back inside
    use_previous_day_levels: bool = True
    level_max_age_hours: int = 120     # ignore liquidity older than this
    # Which liquidity pools count: h1_swing, prev_day, asian_range, london_range
    liquidity: tuple = ("h1_swing", "prev_day")
    session_level_ttl_hours: int = 6   # Asian/London range levels expire this long after they form
    require_discount: bool = False     # BUY only below / SELL only above the middle of the dealing range
    discount_lookback_days: int = 20   # dealing range = last N closed daily candles

    # Break of structure
    bos_window_bars: int = 24          # BOS must happen within N M15 bars after the sweep

    # Entry / stop / target
    entry_mode: str = "ob_top"         # ob_top | ob_mid | fvg (middle of the displacement's fair-value gap)
    sl_buffer_atr: float = 0.10        # stop goes this many M15 ATRs beyond the sweep extreme
    tp_mode: str = "fixed_rr"          # fixed_rr | structure
    target_rr: float = 3.0             # target for fixed_rr, minimum RR for structure
    min_risk_atr: float = 0.5          # reject stops tighter than this many M15 ATRs
    max_risk_atr_h1: float = 3.0       # reject stops wider than this many H1 ATRs
    max_cost_fraction: float = 0.15    # reject if spread+slippage > 15% of the risk
    order_expiry_bars: int = 16        # pending limit order lives 4h (16 x M15)
    breakeven_at_r: Optional[float] = None  # move SL to entry at +N R (None = off)
    stop_fraction: float = 1.0         # <1 = tighter stop on the SAME target price (e.g. 0.5 -> 3R becomes 6R)

    # Sessions (local clock times, DST-aware)
    sessions: tuple = (("Europe/London", 7, 12, "London"), ("America/New_York", 8, 13, "New York"))

    # Score (ranking / display only – gates above decide validity)
    min_score: int = 0
    model: str = "sweep_bos"           # name used to tag signals and per-model stats
    base_minutes: int = 15             # entry timeframe of the bundle's base candles (15 = M15, 5 = M5)


@dataclass(frozen=True)
class RiskConfig:
    account_size: float = 10_000.0
    risk_per_trade_pct: float = 0.5     # worst gold backtest stretch (A+T) was ~16R -> ~8% at 0.5%
    max_open_trades: int = 3
    max_usd_majors_same_side: int = 2
    max_daily_loss_r: float = 3.0      # stop taking new signals for the day after -3R realised
    max_signals_per_day: int = 15
    pause_drawdown_r: float = 25.0     # live circuit breaker: ~1.2x the worst backtest drawdown (tight A+B+T)
    max_trade_signals_per_day: int = 2 # A/B setups per day (watch-only alerts are not limited)
    allow_high_risk: bool = False      # the scanner refuses risk_per_trade_pct above 1% unless this is true
    weekly_target_low_r: float = 1.0   # realistic weekly target shown in Telegram (gold backtest: ~1.5R/week)
    weekly_target_high_r: float = 2.0


@dataclass(frozen=True)
class RuntimeConfig:
    source: str = "auto"               # auto | yfinance | binance | mt5 | csv | mock
    models: tuple = ("SWEEP_BOS_TIGHT", "SWEEP_BOS_WIDE_TIGHT", "DONCHIAN_TIGHT")  # tiers A, B, T
    trade_symbols: tuple = ("XAUUSD",) # symbols with a validated edge; everything else is watch-only
    watch_alerts: bool = True          # send Telegram alerts for watch-only setups too
    symbols: tuple = ()                # empty = universe
    universe: str = "all"
    candle_close_delay_s: int = 20     # wait after the M15 close so the provider has the final bar
    stale_after_minutes: int = 50      # no alerts for a symbol whose last closed M15 bar is older
    news_mode: str = "block"           # block | flag | off
    news_window_minutes: int = 30
    daily_summary_hour_utc: int = 21
    history_days_m15: int = 30
    history_days_h1: int = 365


# All-in trading cost per side-pair (spread + commission + typical slippage), in PRICE units.
# Conservative prop-firm style numbers. Adjust to your broker in one place.
COSTS = {
    "EURUSD": 0.00010, "GBPUSD": 0.00014, "AUDUSD": 0.00012, "NZDUSD": 0.00016,
    "USDCAD": 0.00016, "USDCHF": 0.00016, "USDJPY": 0.012, "EURGBP": 0.00014,
    "EURJPY": 0.018, "GBPJPY": 0.025, "AUDJPY": 0.018, "CADJPY": 0.020, "CHFJPY": 0.025,
    "XAUUSD": 0.35, "XAGUSD": 0.035, "USOIL": 0.04,
    "NAS100": 2.0, "SP500": 0.6, "US30": 3.0, "GER40": 2.0, "UK100": 1.5, "JPN225": 12.0,
    "BTCUSDT": 25.0, "ETHUSDT": 2.0, "SOLUSDT": 0.15,
}
DEFAULT_COST_PCT = 0.00015   # used for anything not listed: 1.5 bps of price


def cost_for(symbol: str, price: float) -> float:
    return COSTS.get(symbol.upper(), abs(price) * DEFAULT_COST_PCT)


@dataclass(frozen=True)
class Settings:
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    runtime: RuntimeConfig = field(default_factory=RuntimeConfig)

    @staticmethod
    def from_env() -> "Settings":
        def load(cls, prefix):
            kwargs = {}
            for f in fields(cls):
                if f.name in ("sessions", "liquidity"):
                    continue
                cast = type(f.default) if f.default is not None else float
                if cast is type(None):
                    cast = float
                val = _env(f"{prefix}{f.name.upper()}", f.default, cast)
                kwargs[f.name] = val
            return cls(**kwargs)

        return Settings(
            strategy=load(StrategyConfig, "STRATEGY_"),
            risk=load(RiskConfig, "RISK_"),
            runtime=load(RuntimeConfig, "SCANNER_"),
        )

    def with_strategy(self, **kw) -> "Settings":
        return replace(self, strategy=replace(self.strategy, **kw))


def risk_check(risk: RiskConfig) -> tuple[bool, str]:
    """(ok, message). Over 1% per trade is refused unless allow_high_risk; over 0.75% warns."""
    pct = risk.risk_per_trade_pct
    if pct > 1.0 and not risk.allow_high_risk:
        return False, (f"Risk {pct}% per trade is above the 1% safety cap. At that size the worst gold backtest stretch "
                       f"(-21R) would cost about {21 * pct:.0f}% of the account. Lower RISK_RISK_PER_TRADE_PCT, or set "
                       f"RISK_ALLOW_HIGH_RISK=true if you really mean it.")
    if pct > 0.75:
        return True, (f"Warning: {pct}% risk per trade. The worst gold backtest stretch would be about "
                      f"{21 * pct:.0f}% of the account – 0.5-0.75% is the recommended range.")
    return True, ""
