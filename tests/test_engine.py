"""Strategy, candles and the order lifecycle."""
import pandas as pd
import pytest

from trading_bot.config import Settings
from trading_bot.core import strategy
from trading_bot.core.lifecycle import advance, new_trade
from trading_bot.core.strategy import Bundle
from trading_bot.core.timeframes import closed_only, resample


# ── candles ─────────────────────────────────────────────────────────────────
def test_daily_candles_close_at_new_york_5pm(m15):
    d = resample(m15, "1D")
    hours = set(d["close_time"].dt.hour)
    assert hours <= {21, 22}, hours          # 17:00 New York = 21:00 UTC (summer) / 22:00 UTC (winter)
    assert (d["close_time"].diff().dropna() >= pd.Timedelta(hours=23)).all()


def test_last_incomplete_bucket_is_dropped(m15):
    part = m15.iloc[: len(m15) - 3]              # cut in the middle of an hour
    h1 = resample(part, "1h")
    assert h1["close_time"].iloc[-1] <= part["close_time"].iloc[-1]


def test_closed_only_drops_forming_candle(m15):
    now = m15["close_time"].iloc[-1] - pd.Timedelta(minutes=5)
    assert closed_only(m15, now)["close_time"].max() <= now


# ── strategy ────────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def run_full(m15):
    b = Bundle.from_m15("EURUSD", m15)
    return b, strategy.run(b, Settings().strategy)


def test_engine_produces_signals(run_full):
    _, st = run_full
    assert len(st.signals) > 0


def test_signals_follow_the_model(run_full):
    _, st = run_full
    for s in st.signals:
        buy = s.bias == "BUY"
        assert (s.sl < s.entry < s.tp) if buy else (s.tp < s.entry < s.sl)
        assert s.rr >= Settings().strategy.target_rr - 1e-9
        assert "M15 BOS Confirmed" in s.confluences
        assert any(c.startswith("Liquidity Sweep") for c in s.confluences)
        assert s.daily_bias == ("BULLISH" if buy else "BEARISH")
        assert s.session != "Off-session"


def test_no_lookahead(run_full):
    """A signal must be identical when the engine cannot see any later candle."""
    b, st = run_full
    cfg = Settings().strategy
    for s in st.signals[:8]:
        t = pd.Timestamp(s.signal_time)
        cut = Bundle.from_m15(b.symbol, b.m15[b.m15["close_time"] <= t])
        last = strategy.run(cut, cfg).signals[-1]
        assert (last.signal_id, last.entry, last.sl, last.tp) == (s.signal_id, s.entry, s.sl, s.tp)
        before = Bundle.from_m15(b.symbol, b.m15[b.m15["close_time"] < t])
        assert s.signal_id not in {x.signal_id for x in strategy.run(before, cfg).signals}


def test_insufficient_history_is_not_a_trade(m15):
    st = strategy.run(Bundle.from_m15("EURUSD", m15.iloc[:200]), Settings().strategy)
    assert st.signals == [] and st.reason


# ── lifecycle ───────────────────────────────────────────────────────────────
def _trade(bias="BUY", entry=1.1000, sl=1.0950, tp=1.1150, cost=0.0):
    sig = {"symbol": "EURUSD", "bias": bias, "entry": entry, "sl": sl, "tp": tp, "rr": 3.0, "cost": cost,
           "signal_time": "2026-03-02T08:00:00+00:00", "expires_at": "2026-03-02T12:00:00+00:00",
           "signal_id": "t1"}
    return new_trade(sig)


def _bars(rows, start="2026-03-02T08:00:00+00:00"):
    t0 = pd.Timestamp(start).value
    step = 15 * 60 * 10**9
    return [(t0 + i * step, t0 + (i + 1) * step, *r) for i, r in enumerate(rows)]


def test_unfilled_limit_that_runs_to_target_is_not_a_win():
    """The v2 resolver counted this as a WIN."""
    t = _trade()
    advance(t, _bars([(1.1040, 1.1060, 1.1035, 1.1055), (1.1055, 1.1160, 1.1050, 1.1150)]))
    assert t["status"] == "MISSED" and t["r_net"] is None


def test_fill_then_target():
    t = _trade(cost=0.0001)
    advance(t, _bars([(1.1010, 1.1012, 1.0995, 1.1005), (1.1005, 1.1155, 1.1001, 1.1150)]))
    assert t["status"] == "WIN"
    assert t["r_gross"] == pytest.approx(3.0)
    assert t["r_net"] == pytest.approx(3.0 - 0.0001 / 0.005, abs=1e-3)


def test_stop_and_target_in_one_candle_counts_as_loss():
    t = _trade()
    advance(t, _bars([(1.1010, 1.1012, 1.0998, 1.1005), (1.1005, 1.1160, 1.0940, 1.1000)]))
    assert t["status"] == "LOSS" and t["r_gross"] == pytest.approx(-1.0)


def test_fill_candle_only_checks_stop():
    t = _trade()
    advance(t, _bars([(1.1010, 1.1160, 1.0999, 1.1100)]))   # high above TP in the fill candle
    assert t["status"] == "FILLED"


def test_order_expires():
    t = _trade()
    rows = [(1.1030, 1.1040, 1.1020, 1.1030)] * 20
    advance(t, _bars(rows))
    assert t["status"] == "EXPIRED"


def test_breakeven_move():
    t = _trade()
    t["be_at_r"] = 1.0
    advance(t, _bars([(1.1010, 1.1012, 1.0999, 1.1005), (1.1005, 1.1060, 1.1004, 1.1055),
                      (1.1055, 1.1056, 1.0990, 1.0995)]))
    assert t["status"] == "BE" and t["r_gross"] == pytest.approx(0.0)


def test_sell_side_mirror():
    t = _trade("SELL", entry=1.1000, sl=1.1050, tp=1.0850)
    advance(t, _bars([(1.0990, 1.1001, 1.0985, 1.0990), (1.0990, 1.0995, 1.0840, 1.0850)]))
    assert t["status"] == "WIN"


def test_market_order_fills_at_next_open():
    t = _trade()
    t["order"] = "market"
    advance(t, _bars([(1.1020, 1.1030, 1.1015, 1.1025)]))
    assert t["status"] == "FILLED" and t["fill_price"] == 1.1020


def test_time_exit_closes_at_candle_close():
    t = _trade()
    t["order"] = "market"
    t["exit_by"] = "2026-03-02T08:30:00+00:00"
    advance(t, _bars([(1.1000, 1.1010, 1.0990, 1.1005), (1.1005, 1.1030, 1.1000, 1.1025)]))
    assert t["status"] == "WIN" and t["exit_reason"] == "time"
    assert t["r_gross"] == pytest.approx((1.1025 - 1.1000) / 0.005)
