"""
run_bot.py – start the live scanner.

  python run_bot.py                                  # all symbols, scans after every M15 close
  python run_bot.py --symbols EURUSD GBPUSD XAUUSD   # only these
  python run_bot.py --universe watchlist --source mt5
  python run_bot.py --once                           # one scan, then exit (testing)
  python run_bot.py --mode single --symbol EURUSD    # print the analysis of one symbol

Telegram: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (or the *_VALID_* variants).
Risk: RISK_ACCOUNT_SIZE, RISK_RISK_PER_TRADE_PCT, RISK_MAX_OPEN_TRADES, RISK_MAX_DAILY_LOSS_R.
Strategy: any StrategyConfig field as STRATEGY_<NAME>, e.g. STRATEGY_TARGET_RR=3.
Models:   --models sweep_bos ny_reversal   (or SCANNER_MODELS=sweep_bos,ny_reversal)
Pause:    new signals stop after RISK_PAUSE_DRAWDOWN_R of drawdown; `python run_bot.py --resume` clears it.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace

from trading_bot.config import Settings


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SMC scanner")
    ap.add_argument("--mode", default="multi", choices=["single", "multi"])
    ap.add_argument("--symbol", default="EURUSD", help="symbol for --mode single")
    ap.add_argument("--symbols", nargs="*", default=None, help="limit the scan to these symbols")
    ap.add_argument("--universe", default=None, help="all | watchlist | forex | metals | indices | crypto")
    ap.add_argument("--source", default=None, help="auto | yfinance | binance | mt5 | csv | mock")
    ap.add_argument("--once", action="store_true", help="run one cycle and exit")
    ap.add_argument("--models", nargs="*", default=None, help="sweep_bos sweep_bos_wide donchian ny_reversal london_judas sweep_bos_fvg sweep_bos_discount")
    ap.add_argument("--resume", action="store_true", help="clear the drawdown pause and exit")
    ap.add_argument("--forward-report", action="store_true", help="print the forward-test status and exit")
    ap.add_argument("--poll-seconds", type=int, default=None, help=argparse.SUPPRESS)  # accepted for old scripts
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout)])
    log = logging.getLogger("run_bot")
    if a.poll_seconds is not None:
        log.info("--poll-seconds is ignored: the scanner now runs right after each M15 candle closes")

    s = Settings.from_env()
    rt = s.runtime
    if a.symbols:
        rt = replace(rt, symbols=tuple(x.upper() for x in a.symbols))
    if a.universe:
        rt = replace(rt, universe=a.universe)
    if a.source:
        rt = replace(rt, source=a.source)
    if a.models:
        rt = replace(rt, models=tuple(m.lower() for m in a.models))
    if a.mode == "single":
        rt = replace(rt, symbols=(a.symbol.upper(),))
    s = replace(s, runtime=rt)

    from trading_bot.config import risk_check
    from trading_bot.core import alert_system
    from trading_bot.core.market_monitor import MarketMonitor

    ok, msg = risk_check(s.risk)
    if not ok:
        log.error(msg)
        return 2
    if msg:
        log.warning(msg)

    mon = MarketMonitor(s)
    if a.forward_report:
        from trading_bot.core import forward
        st = forward.status(mon.store.trades(), mon.store.get("forward_start"))
        print(json.dumps(st, indent=2))
        return 0
    if a.resume:
        mon.resume()
        log.info("Pause cleared – drawdown is measured again from now.")
        return 0
    log.info("Telegram alerts: %s", "ENABLED" if alert_system.telegram_enabled()
             else "DISABLED (set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID)")
    log.info("Source: %s | symbols: %d | models: %s | risk %.2f%% of %.0f | pause at -%.0fR", rt.source,
             len(mon.symbols), ",".join(mon.model_names), s.risk.risk_per_trade_pct,
             s.risk.account_size, s.risk.pause_drawdown_r)

    if a.mode == "single":
        from trading_bot.core import strategy
        mon.data.refresh()
        b = mon.data.bundle(a.symbol.upper())
        if b is None:
            log.error("No data for %s: %s", a.symbol, mon.data.errors)
            return 1
        st = strategy.run(b, s.strategy)
        out = {k: v for k, v in st.__dict__.items() if k != "signals"}
        out["recent_signals"] = [x.to_dict() for x in st.signals[-3:]]
        print(json.dumps(out, indent=2, default=str))
        return 0
    if a.once:
        print(json.dumps(mon.cycle(), indent=2, default=str))
        return 0
    mon.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
