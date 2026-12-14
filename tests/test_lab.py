"""Strategy-lab families: causal (no look-ahead), well-formed, and wired into the live scanner."""
from dataclasses import replace

import pandas as pd
import pytest

from trading_bot.config import Settings
from trading_bot.core.strategy import Bundle
from trading_bot.lab import strategies as S
from trading_bot.lab.run import FAMILIES

NON_SMC = [f for f in FAMILIES if f.kind != "SMC"]


@pytest.fixture(scope="module")
def bundle(m15):
    return Bundle.from_m15("EURUSD", m15)       # synthetic prices are EURUSD-like (~1.10)


@pytest.mark.parametrize("fam", NON_SMC, ids=lambda f: f.name)
def test_family_is_causal(bundle, fam):
    sigs = fam.gen(bundle, **fam.defaults)
    assert sigs, f"{fam.name} produced no signals on the test data – the check would be empty"
    for s in sigs[:: max(1, len(sigs) // 5)][:5]:
        t = pd.Timestamp(s["signal_time"])
        cut = Bundle.from_m15(bundle.symbol, bundle.m15[bundle.m15["close_time"] <= t])
        again = {x["signal_id"]: x for x in fam.gen(cut, **fam.defaults)}
        assert s["signal_id"] in again, f"{fam.name} signal disappears when the future is removed"
        assert again[s["signal_id"]]["entry"] == pytest.approx(s["entry"])
        assert again[s["signal_id"]]["sl"] == pytest.approx(s["sl"])
        before = Bundle.from_m15(bundle.symbol, bundle.m15[bundle.m15["close_time"] < t])
        assert s["signal_id"] not in {x["signal_id"] for x in fam.gen(before, **fam.defaults)}


@pytest.mark.parametrize("fam", NON_SMC, ids=lambda f: f.name)
def test_family_signals_are_well_formed(bundle, fam):
    for s in fam.gen(bundle, **fam.defaults):
        buy = s["bias"] == "BUY"
        assert (s["sl"] < s["entry"] < s["tp"]) if buy else (s["tp"] < s["entry"] < s["sl"])
        assert s["cost"] / s["risk"] <= S.MAX_COST_FRACTION + 1e-12


def test_trend_and_smc_trades_use_separate_slots():
    from trading_bot.config import RiskConfig
    from trading_bot.core.risk import block_reason
    smc_open = [{"symbol": "XAUUSD", "bias": "BUY", "model": "sweep_bos"}]
    cfg = RiskConfig()
    assert block_reason({"symbol": "XAUUSD", "bias": "BUY", "model": "donchian"}, smc_open, 0, 0, cfg) is None
    assert block_reason({"symbol": "XAUUSD", "bias": "BUY", "model": "sweep_bos_wide"}, smc_open, 0, 0, cfg) \
        == "symbol already has a trade"


def test_live_scanner_sends_trend_setups(bundle, tmp_store):
    from trading_bot.core.market_monitor import MarketMonitor
    sigs = S.donchian(bundle, n=48, rr=2.0, atr_mult=2.0, trend=True)
    sym = bundle.symbol
    assert sigs
    t = pd.Timestamp(sigs[-1]["signal_time"])

    class D:
        source, errors = "csv", {}
        def __init__(self, clock): self.clock, self.m15 = clock, {sym: bundle.m15}
        def refresh(self): pass
        def bundle(self, s):
            now = self.clock()
            return Bundle.from_m15(s, bundle.m15[bundle.m15["close_time"] <= now])
        def latest_prices(self): return {}

    class N:
        def refresh(self, now): pass
        def events_near(self, *a): return []
        def status(self, now=None): return "ok"

    s = Settings()
    s = replace(s, runtime=replace(s.runtime, symbols=(sym,), models=("donchian",), trade_symbols=(sym,),
                                   news_mode="off"))
    clock = {"now": t}
    mon = MarketMonitor(s, store=tmp_store, data=D(lambda: clock["now"]), news=N(), clock=lambda: clock["now"])
    mon.cycle()
    al = [a for a in tmp_store.alerts() if a["kind"] == "SIGNAL"]
    assert len(al) == 1 and "TREND-SETUP" in al[0]["text"] and "MARKET" in al[0]["text"]
    assert tmp_store.trades()[0]["tier"] == "T"
