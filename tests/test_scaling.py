"""Risk cap, forward-test tracking, Dukascopy decoding, prop planner."""
import lzma
import struct
import sys
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from trading_bot.config import RiskConfig, risk_check
from trading_bot.core import forward

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


def test_risk_cap():
    assert risk_check(RiskConfig(risk_per_trade_pct=0.5)) == (True, "")
    ok, msg = risk_check(RiskConfig(risk_per_trade_pct=0.8))
    assert ok and msg.startswith("Warning")
    ok, msg = risk_check(RiskConfig(risk_per_trade_pct=2.0))
    assert not ok and "safety cap" in msg
    assert risk_check(RiskConfig(risk_per_trade_pct=2.0, allow_high_risk=True))[0]


def test_scanner_refuses_high_risk(monkeypatch, tmp_path):
    import run_bot
    monkeypatch.setenv("RISK_RISK_PER_TRADE_PCT", "3")
    monkeypatch.setenv("TRADING_DATA_DIR", str(tmp_path))
    assert run_bot.main(["--once", "--source", "mock"]) == 2


def _trade(r, days_after, start):
    t = start + timedelta(days=days_after)
    return {"tier": "A", "r_net": r, "exit_time": t.isoformat(), "status": "WIN" if r > 0 else "LOSS"}


def test_forward_verdicts():
    start = datetime(2027, 1, 4, tzinfo=timezone.utc)
    now = start + timedelta(weeks=8)
    s0 = forward.status([], None, now)
    assert s0["verdict"] == "not started"
    good = forward.status([_trade(6.0, d, start) for d in range(0, 50, 25)], start.isoformat(), now)
    assert good["verdict"].startswith("on track") and good["trades"] == 2
    bad = forward.status([_trade(-1.0, d * 0.5, start) for d in range(12)], start.isoformat(), now)
    assert bad["verdict"].startswith("BELOW")
    watch = forward.status([{**_trade(-9.0, 1, start), "tier": "WATCH"}], start.isoformat(), now)
    assert watch["trades"] == 0                       # paper setups never count
    early = forward.status([], start.isoformat(), start + timedelta(days=3))
    assert early["verdict"].startswith("too early")


def test_forward_band_interpolation():
    lo, med, hi = forward.band_for(6)
    assert forward.BANDS[4][1] < med < forward.BANDS[8][1]
    assert forward.band_for(24)[1] == pytest.approx(forward.BANDS[12][1] * 2)


def test_dukascopy_decoding_and_scale():
    from download_dukascopy import RECORD, decode_day, detect_scale
    recs = b"".join(RECORD.pack(60 * i, 157230 + i, 157240 + i, 157200, 157260 + i, 12.5) for i in range(3))
    raw = lzma.compress(recs, format=lzma.FORMAT_ALONE)
    df = decode_day(raw, date(2026, 3, 2))
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert df.index[1] == pd.Timestamp("2026-03-02 00:01", tz="UTC")
    assert df["high"].iloc[0] == 157260 and df["close"].iloc[0] == 157240   # file order is open, close, low, high
    assert detect_scale(157240, (80, 300)) == 1000                           # EURJPY 157.240
    assert detect_scale(4022010, (1000, 10000)) == 1000                      # XAUUSD 4022.010
    assert decode_day(b"", date(2026, 3, 7)).empty


def test_prop_planner_runs(m15, tmp_path):
    import prop_planner
    from trading_bot.config import Settings
    from trading_bot.core.strategy import Bundle
    s = Settings()
    s = replace(s, runtime=replace(s.runtime, trade_symbols=("EURUSD",)))
    t = prop_planner.live_trades({"EURUSD": Bundle.from_m15("EURUSD", m15)}, s)
    assert len(t) > 0
    weeks = prop_planner.weekly_trades(t)
    p, f, med = prop_planner.challenge(weeks, 0.5, 10, 20, "static", 26, 200)
    assert 0 <= p <= 1 and 0 <= f <= 1 and p + f <= 1
