"""
market_monitor.py – the live scanner loop.

Every cycle runs right after an M15 candle closes:
  1. refresh data (batched, incremental, closed candles only)
  2. advance open orders/trades with the shared lifecycle → fills, wins, losses
  3. run the strategy on every symbol; a NEW signal is one whose BOS candle is
     the candle that just closed (so a restart never re-sends old signals)
  4. apply the risk rules (same code as the backtest) and the news filter
  5. store, alert (outbox with retries), write the dashboard snapshot + health
State lives in SQLite, so restarts are safe.
"""
from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import Callable, Optional

import pandas as pd

from ..config import Settings
from . import alert_system as alerts
from . import dashboard, strategy
from .data_fetcher import MarketData
from .instrument_universe import get_instrument_universe, normalize_instrument_symbol
from .lifecycle import OPEN_STATES, advance, bars_from_frame, new_trade
from .models import MODEL_EVIDENCE, MODEL_TIER, TIER_EVIDENCE, is_lab_model, lab_signals, model_config
from .news import NewsCalendar
from .performance_tracker import compute_performance
from .risk import block_reason, position_size
from . import forward
from .store import Store


def usd(x: float) -> str:
    return f"{'+' if x > 0 else '-' if x < 0 else ''}${abs(x):,.0f}"


def is_trade_tier(t: dict) -> bool:
    """A/B setups (and trades from before tiers existed) count for risk and performance; WATCH does not."""
    return t.get("tier", "A") != "WATCH"

logger = logging.getLogger(__name__)
M15 = pd.Timedelta(minutes=15)


class MarketMonitor:
    def __init__(self, settings: Settings, store: Optional[Store] = None, data: Optional[MarketData] = None,
                 news: Optional[NewsCalendar] = None, clock: Callable[[], pd.Timestamp] | None = None):
        self.s = settings
        rt = settings.runtime
        syms = list(rt.symbols) or get_instrument_universe(rt.universe)
        self.symbols = [normalize_instrument_symbol(x) for x in syms]
        self.clock = clock or (lambda: pd.Timestamp.now(tz="UTC"))
        self.store = store or Store()
        self.data = data or MarketData(self.symbols, rt.source, rt.history_days_m15, rt.history_days_h1,
                                       rt.stale_after_minutes, clock=self.clock)
        self.news = news or NewsCalendar()
        names = [m.lower() for m in (rt.models or ("sweep_bos",))]
        self.models = [model_config(m, settings.strategy) for m in names if not is_lab_model(m)]
        self.lab_models = [m for m in names if is_lab_model(m)]
        self.model_names = names
        self.trade_symbols = {normalize_instrument_symbol(x) for x in rt.trade_symbols}
        self._running = False

    # ── one cycle ───────────────────────────────────────────────────────────
    def cycle(self) -> dict:
        t0 = time.time()
        now = self.clock()
        if not self.store.get("forward_start"):
            self.store.set("forward_start", now.isoformat())       # first live scan = forward test day 1
        self.data.refresh()
        if self.s.runtime.news_mode != "off":
            self.news.refresh(now.to_pydatetime())
        self._advance_trades()

        all_open = self.store.trades(statuses=OPEN_STATES)
        open_trades = [t for t in all_open if is_trade_tier(t)]          # real trades: risk rules apply
        open_watch = [t for t in all_open if not is_trade_tier(t)]       # paper-tracked watch setups
        today = now.strftime("%Y-%m-%d")
        closed_today = [t for t in self.store.trades(statuses=("WIN", "LOSS", "BE"))
                        if str(t.get("exit_time", ""))[:10] == today and is_trade_tier(t)]
        day_r = sum(float(t.get("r_net") or 0) for t in closed_today)
        day_signals = sum(1 for t in self.store.trades()
                          if str(t.get("signal_time", ""))[:10] == today and t.get("status") != "SKIPPED"
                          and is_trade_tier(t))
        trade_risk = replace(self.s.risk, max_signals_per_day=self.s.risk.max_trade_signals_per_day)
        prices = self.data.latest_prices()
        paused = self._check_pause()
        rows, stale, new_sigs = [], [], []

        for sym in self.symbols:
            b = self.data.bundle(sym)
            if b is None:
                stale.append(sym)
                continue
            states = [strategy.run(b, cfg) for cfg in self.models]
            active = next((t for t in all_open if t["symbol"] == sym), None)
            rows.append(dashboard.row(states[0] if states else strategy.run(b, self.s.strategy), active,
                                      self.data.source, b.is_stale, b.is_mock))
            if b.is_stale:
                stale.append(sym)
                continue
            last_close = b.m15["close_time"].iloc[-1]
            seen = set()
            candidates = [s.to_dict() for st in states for s in st.signals]
            for name in self.lab_models:
                candidates += lab_signals(name, b)
            for d in candidates:
                # only the candle that just closed (or one missed cycle) counts as new
                if (pd.Timestamp(d["signal_time"]) >= last_close - M15 and d["signal_id"] not in seen
                        and not self.store.has_trade(d["signal_id"])):
                    seen.add(d["signal_id"])
                    model = d.get("model", "sweep_bos")
                    first = self.model_names[0] if self.model_names else "sweep_bos"
                    tier = MODEL_TIER.get(model, "A" if model == first else "B")
                    d["tier"] = "WATCH" if sym not in self.trade_symbols else tier
                    new_sigs.append((d, b))

        order = {"A": 0, "T": 1, "B": 2, "WATCH": 3}
        for sig, b in sorted(new_sigs, key=lambda x: (order[x[0]["tier"]], -x[0]["score"])):
            tradeable = sig["tier"] != "WATCH"
            reason = None
            if b.is_mock:
                reason = "mock data"
            elif tradeable and paused:
                reason = f"paused: {paused['reason']}"
            elif tradeable:
                reason = block_reason(sig, open_trades, day_r, day_signals, trade_risk)
            elif any(t["symbol"] == sig["symbol"] for t in open_watch):
                reason = "watch setup already tracked for this symbol"
            when = datetime.fromisoformat(sig["signal_time"])
            near = self.news.events_near(sig["symbol"], when, self.s.runtime.news_window_minutes) \
                if self.s.runtime.news_mode != "off" else []
            if reason is None and near and tradeable and self.s.runtime.news_mode == "block":
                reason = f"news: {near[0]['event']} ({near[0]['currency']})"
            if reason:
                self.store.upsert_trade({**sig, "status": "SKIPPED", "skip_reason": reason})
                logger.info("Signal %s %s (%s) skipped: %s", sig["symbol"], sig["bias"], sig["tier"], reason)
                continue
            trade = new_trade(sig, self.s.strategy.breakeven_at_r)
            trade["strategy"] = f"{sig['tier']} · {sig.get('model', 'sweep_bos')}"
            self.store.upsert_trade(trade)
            if tradeable:
                open_trades.append(trade)
                day_signals += 1
            else:
                open_watch.append(trade)
            sizing = position_size(sig["symbol"], sig["entry"], sig["sl"], self.s.risk.account_size,
                                   self.s.risk.risk_per_trade_pct, prices) if tradeable else None
            text = alerts.signal_text(sig, sizing, near, self.news.status(now.to_pydatetime()),
                                      tier=sig["tier"],
                                      evidence=(TIER_EVIDENCE["WATCH"] if sig["tier"] == "WATCH"
                                                else MODEL_EVIDENCE.get(sig.get("model"), TIER_EVIDENCE.get(sig["tier"], ""))))
            if tradeable or self.s.runtime.watch_alerts:
                alerts.queue(self.store, "SIGNAL" if tradeable else "WATCH", text, {**sig, "sizing": sizing},
                             sig["symbol"], dedup_key=f"SIGNAL:{sig['signal_id']}")

        rows.sort(key=lambda r: r["ranking_score"], reverse=True)
        for i, r in enumerate(rows, 1):
            r["rank"] = f"#{i}"
        self.store.set("snapshot", {"symbols": rows, "updated_at": now.isoformat()})
        delivered = alerts.flush(self.store)
        health = {"last_cycle_at": now.isoformat(), "cycle_seconds": round(time.time() - t0, 1),
                  "symbols": len(self.symbols), "evaluated": len(rows), "stale": stale,
                  "data_errors": self.data.errors, "new_signals": len(new_sigs),
                  "open_trades": len(open_trades), "open_watch": len(open_watch),
                  "day_r": round(day_r, 2), "alerts_delivered": delivered,
                  "telegram": alerts.telegram_enabled(), "news": self.news.status(now.to_pydatetime()),
                  "paused": paused, "models": self.model_names}
        self.store.set("health", health)
        logger.info("Cycle done in %.1fs | %d symbols | %d new signals | %d open | stale: %s",
                    health["cycle_seconds"], len(rows), len(new_sigs), len(open_trades), ",".join(stale) or "-")
        self._daily_summary(now)
        return health

    def _check_pause(self) -> Optional[dict]:
        """Circuit breaker: stop new signals once the drawdown since the last resume reaches the limit."""
        limit = self.s.risk.pause_drawdown_r
        if not limit or limit <= 0:
            return None
        current = self.store.get("paused")
        if current:
            return current
        since = self.store.get("resume_at", "")
        closed = sorted((t for t in self.store.trades(statuses=("WIN", "LOSS", "BE"))
                         if str(t.get("exit_time") or "") >= since and t.get("r_net") is not None
                         and is_trade_tier(t)),
                        key=lambda t: t["exit_time"])
        eq = peak = dd = 0.0
        for t in closed:
            eq += float(t["r_net"])
            peak = max(peak, eq)
            dd = max(dd, peak - eq)
        if dd < limit:
            return None
        info = {"reason": f"drawdown {dd:.1f}R >= {limit:.1f}R", "at": self.clock().isoformat()}
        self.store.set("paused", info)
        alerts.queue(self.store, "PAUSED",
                     f"⛔ <b>New signals paused</b>: {info['reason']} since {since or 'start'}.\n"
                     f"Open trades are still tracked. Review, then run <code>python run_bot.py --resume</code>.",
                     info, dedup_key=f"PAUSED:{since}")
        logger.warning("Circuit breaker: %s", info["reason"])
        return info

    def resume(self) -> None:
        self.store.set("paused", None)
        self.store.set("resume_at", self.clock().isoformat())

    def _advance_trades(self) -> None:
        for t in self.store.trades(statuses=OPEN_STATES):
            df = self.data.m15.get(t["symbol"])
            if df is None or df.empty:
                continue
            from .timeframes import closed_only
            df = closed_only(df, self.clock())
            events = advance(t, bars_from_frame(df[df.index >= pd.Timestamp(t["signal_time"])]))
            if not events:
                continue
            self.store.upsert_trade(t)
            if not is_trade_tier(t):
                continue                       # watch setups are tracked silently
            for ev in events:
                alerts.queue(self.store, ev["type"], alerts.event_text(t, ev), {"trade": t["signal_id"], **ev},
                             t["symbol"], dedup_key=f"{ev['type']}:{t['signal_id']}")

    def _daily_summary(self, now: pd.Timestamp) -> None:
        if now.hour != self.s.runtime.daily_summary_hour_utc or now.minute >= 15:
            return
        day = now.strftime("%Y-%m-%d")
        week_start = (now - pd.Timedelta(days=now.weekday())).strftime("%Y-%m-%d")
        all_trades = self.store.trades()
        trades = [t for t in all_trades if is_trade_tier(t)]
        watch = [t for t in all_trades if not is_trade_tier(t)]
        perf = compute_performance(trades)
        wperf = compute_performance(watch)

        def closed_since(ts, since):
            return [t for t in ts if str(t.get("exit_time") or "") >= since and t.get("r_net") is not None]
        today, week = closed_since(trades, day), closed_since(trades, week_start)
        r_today = sum(float(t["r_net"]) for t in today)
        r_week = sum(float(t["r_net"]) for t in week)
        w_week = closed_since(watch, week_start)
        per_r = self.s.risk.account_size * self.s.risk.risk_per_trade_pct / 100
        lo_t, hi_t = self.s.risk.weekly_target_low_r, self.s.risk.weekly_target_high_r
        text = (f"📊 <b>Daily summary {day}</b>\n"
                f"A/B/T closed today: {len(today)} ({r_today:+.2f}R = {usd(r_today * per_r)})\n"
                f"This week: {r_week:+.2f}R = {usd(r_week * per_r)} · target {lo_t:g}-{hi_t:g}R\n"
                f"Open/pending: {perf['open']}\n"
                f"All time A/B/T: {perf['total_trades']} trades, win rate {perf['win_rate_pct']}%, "
                f"{perf['expectancy_r']:+.2f}R/trade, total {perf['total_r']:+.2f}R = {usd(perf['total_r'] * per_r)}\n"
                f"👀 Watch (paper): this week {sum(float(t['r_net']) for t in w_week):+.2f}R; "
                f"all time {wperf['total_trades']} trades, {wperf['expectancy_r']:+.2f}R/trade")
        if now.weekday() == 4:   # Friday: forward-test check against the backtest
            fw = forward.status(trades, self.store.get("forward_start"), now.to_pydatetime())
            if fw.get("weeks", 0) >= 1:
                text += (f"\n\n🧪 <b>Forward test, week {fw['weeks']:.0f}</b>: {fw['total_r']:+.1f}R "
                         f"({usd(fw['total_r'] * per_r)}) · normal range {fw['band_low']:+.0f} to {fw['band_high']:+.0f}R, "
                         f"typical {fw['band_typical']:+.0f}R\n{fw['verdict']}")
        alerts.queue(self.store, "SUMMARY", text, {"day": day}, dedup_key=f"SUMMARY:{day}")
        alerts.flush(self.store)

    # ── scheduler ───────────────────────────────────────────────────────────
    def next_run(self, now: pd.Timestamp) -> pd.Timestamp:
        return now.floor("15min") + M15 + pd.Timedelta(seconds=self.s.runtime.candle_close_delay_s)

    def run(self) -> None:
        self._running = True
        alerts.queue(self.store, "STARTUP",
                     f"🤖 Scanner online · {len(self.symbols)} symbols · source {self.data.source}",
                     {}, dedup_key=f"STARTUP:{self.clock().isoformat()}")
        while self._running:
            try:
                self.cycle()
            except Exception:
                logger.exception("Cycle failed – will retry at the next candle")
            nxt = self.next_run(self.clock())
            wait = max(5.0, (nxt - self.clock()).total_seconds())
            logger.info("Next scan at %s (in %.0fs)", nxt.strftime("%H:%M:%S UTC"), wait)
            time.sleep(wait)

    def stop(self) -> None:
        self._running = False
