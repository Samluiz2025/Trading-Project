"""
risk.py – portfolio rules and position sizing, shared by the live scanner
and the backtester so both apply exactly the same limits.
"""
from __future__ import annotations

from typing import Optional

from ..config import RiskConfig
from .instrument_universe import USD_MAJORS, asset_class, normalize_instrument_symbol


def usd_side(symbol: str, bias: str) -> str:
    buy = bias == "BUY"
    usd_base = symbol.upper().startswith("USD")
    return "USD+" if (buy and usd_base) or (not buy and not usd_base) else "USD-"


def block_reason(sig: dict, open_trades: list[dict], day_r: float, day_signals: int,
                 cfg: RiskConfig, portfolio: bool = True) -> Optional[str]:
    """Return why a new signal must NOT be taken, or None if it is allowed."""
    from .models import slot_of
    sym, slot = sig["symbol"], slot_of(sig.get("model"))
    if any(t["symbol"] == sym and slot_of(t.get("model")) == slot for t in open_trades):
        return "symbol already has a trade"
    if not portfolio:
        return None
    if len(open_trades) >= cfg.max_open_trades:
        return "max open trades"
    if sym in USD_MAJORS:
        side = usd_side(sym, sig["bias"])
        same = sum(1 for t in open_trades if t["symbol"] in USD_MAJORS and usd_side(t["symbol"], t["bias"]) == side)
        if same >= cfg.max_usd_majors_same_side:
            return "USD exposure cap"
    if day_r <= -cfg.max_daily_loss_r:
        return "daily loss stop"
    if day_signals >= cfg.max_signals_per_day:
        return "daily signal cap"
    return None


# ── position sizing ─────────────────────────────────────────────────────────
_CONTRACT = {"XAUUSD": 100.0, "XAGUSD": 5000.0}
_QUOTE_TO_USD = {  # how to turn 1 unit of the quote currency into USD using a USD pair price
    "USD": None, "JPY": ("USDJPY", "div"), "CHF": ("USDCHF", "div"), "CAD": ("USDCAD", "div"),
    "GBP": ("GBPUSD", "mul"), "EUR": ("EURUSD", "mul"), "AUD": ("AUDUSD", "mul"), "NZD": ("NZDUSD", "mul"),
}


def position_size(symbol: str, entry: float, sl: float, account: float, risk_pct: float,
                  prices: dict[str, float]) -> dict:
    """
    Approximate lots for a USD account. Forex = 100,000 units/lot, XAUUSD = 100 oz.
    Indices/oil/crypto contract sizes differ per broker, so only the money at risk
    is returned for them. Always check against your platform before trading.
    """
    sym = normalize_instrument_symbol(symbol)
    risk_amount = round(account * risk_pct / 100.0, 2)
    dist = abs(entry - sl)
    out = {"risk_amount": risk_amount, "lots": None, "note": ""}
    if dist <= 0:
        return out
    if sym in _CONTRACT:
        out["lots"] = round(risk_amount / (dist * _CONTRACT[sym]), 2)
        return out
    if asset_class(sym) != "forex" or len(sym) != 6:
        out["note"] = "contract size depends on your broker"
        return out
    quote = sym[3:]
    conv = _QUOTE_TO_USD.get(quote, "missing")
    if conv == "missing":
        out["note"] = f"no USD conversion for {quote}"
        return out
    per_unit_usd = dist
    if conv is not None:
        pair, op = conv
        px = prices.get(pair)
        if not px:
            out["note"] = f"need {pair} price to size"
            return out
        per_unit_usd = dist / px if op == "div" else dist * px
    out["lots"] = round(risk_amount / (per_unit_usd * 100_000), 2)
    return out
