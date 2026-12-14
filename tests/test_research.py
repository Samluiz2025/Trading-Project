"""Models, session-range liquidity, walk-forward and the drawdown circuit breaker."""
from dataclasses import replace

import pandas as pd
import pytest

from trading_bot.config import Settings
from trading_bot.core import strategy
from trading_bot.core.models import MODELS, model_config
from trading_bot.core.strategy import Bundle, liquidity_events


@pytest.mark.parametrize("name", list(MODELS))
def test_every_model_has_no_lookahead(m15, name):
    cfg = model_config(name)
    b = Bundle.from_m15("EURUSD", m15)
    sigs = strategy.run(b, cfg).signals
    for s in sigs[:4]:
        t = pd.Timestamp(s.signal_time)
        cut = strategy.run(Bundle.from_m15("EURUSD", b.m15[b.m15["close_time"] <= t]), cfg).signals
        assert cut and cut[-1].signal_id == s.signal_id and cut[-1].entry == s.entry
        assert s.model == name


def test_session_range_levels_exist_only_after_the_session(m15):
    b = Bundle.from_m15("EURUSD", m15)
    lows, highs = liquidity_events(b.m15, b.h1, b.d, model_config("london_judas"))
    assert lows and highs
    for act, level, kind, exp in lows[:20]:
        act_ts = pd.Timestamp(act, tz="UTC")
        assert act_ts.tz_convert("Europe/London").hour == 7 and kind == "Asian range low"
        window = b.m15[(b.m15["close_time"] <= act_ts) & (b.m15.index >= act_ts - pd.Timedelta(hours=7))]
        assert level == pytest.approx(window["low"].min())      # built only from candles closed by then
        assert exp > act


def test_unknown_model_is_rejected():
    with pytest.raises(KeyError):
        model_config("does_not_exist")


def test_walk_forward_trades_only_after_training(m15):
    from trading_bot.backtest.walkforward import default_candidates, walk_forward
    b = {"EURUSD": Bundle.from_m15("EURUSD", m15)}
    base = Settings()
    cands = default_candidates(base, ["sweep_bos"], {"target_rr": [3.0, 2.0]})
    res = walk_forward(b, base, train_months=1, test_months=1, candidates=cands, min_trades=1, progress=None)
    folds = res["folds"]
    assert len(folds) >= 2
    for f in folds.itertuples():
        tr_end = pd.Timestamp(f.train.split("..")[1] + "-01")
        te_start = pd.Timestamp(f.test.split("..")[0] + "-01")
        assert te_start > tr_end
    if len(res["oos"]):
        for row in res["oos"].itertuples():
            fold = folds[folds.fold == row.fold].iloc[0]
            assert pd.Timestamp(row.signal_time).strftime("%Y-%m") >= fold.test.split("..")[0]
    assert res["default_candidate"].startswith("sweep_bos[target=3.0")


def test_multi_model_backtest_merges_signals(m15):
    from trading_bot.backtest.engine import run_backtest
    b = {"EURUSD": Bundle.from_m15("EURUSD", m15)}
    one = run_backtest(b, Settings(), models=["sweep_bos"])
    two = run_backtest(b, Settings(), models=["sweep_bos", "ny_reversal"])
    assert len(two) >= len(one)
    assert two["signal_id"].is_unique


def test_circuit_breaker_pauses_and_resumes(tmp_store):
    from trading_bot.core.market_monitor import MarketMonitor

    class D:
        source, errors, m15 = "csv", {}, {}
        def refresh(self): pass
        def bundle(self, s): return None
        def latest_prices(self): return {}

    class N:
        def refresh(self, now): pass
        def events_near(self, *a): return []
        def status(self, now=None): return "ok"

    s = Settings()
    s = replace(s, risk=replace(s.risk, pause_drawdown_r=3.0), runtime=replace(s.runtime, symbols=("EURUSD",)))
    now = pd.Timestamp("2026-03-02 12:00", tz="UTC")
    mon = MarketMonitor(s, store=tmp_store, data=D(), news=N(), clock=lambda: now)
    for i, r in enumerate([1.0, -1.0, -1.0, -1.0, -1.0]):
        tmp_store.upsert_trade({"signal_id": f"t{i}", "symbol": "EURUSD", "bias": "BUY", "status": "WIN" if r > 0 else "LOSS",
                                "r_net": r, "signal_time": f"2026-03-02T0{i}:00:00+00:00",
                                "exit_time": f"2026-03-02T0{i}:30:00+00:00"})
    assert mon.cycle()["paused"]["reason"].startswith("drawdown 4.0R")
    assert any(a["kind"] == "PAUSED" for a in tmp_store.alerts())
    mon.resume()
    assert mon.cycle()["paused"] is None


def test_override_beats_model_preset():
    assert model_config("sweep_bos_tight").stop_fraction == 0.5
    assert model_config("sweep_bos_tight", stop_fraction=0.25).stop_fraction == 0.25


def test_stop_fraction_tightens_stop_but_keeps_target(m15):
    b = Bundle.from_m15("EURUSD", m15)
    normal = {s.signal_id: s for s in strategy.run(b, model_config("sweep_bos")).signals}
    tight = strategy.run(b, model_config("sweep_bos_tight")).signals
    assert tight
    for s in tight:
        n = normal[s.signal_id]
        assert s.tp == n.tp and s.entry == n.entry
        assert abs(s.entry - s.sl) == pytest.approx(abs(n.entry - n.sl) / 2, rel=1e-3, abs=2e-5)
        assert s.rr == pytest.approx(n.rr * 2, rel=0.01)
