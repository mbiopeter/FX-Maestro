from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.financial_engineering.shadow import observe
from fx_trading_platform.signals.signal_engine import SignalDecision


def test_shadow_causality_and_expiry(tmp_path):
    repo = TradingRepository(tmp_path / "db")
    signal = SimpleNamespace(canonical_symbol="EURUSD", mode="DEMO", strategy_name="smc", direction="BUY",
                             entry_price=100, sl_price=99, tp1_price=102, reason="sample",
                             decision=SignalDecision.WAIT, opportunity_key="one")

    def sample(seconds, price):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds)
        observe(repo, signal, SimpleNamespace(time=now, ask=price, bid=price-.01), now, 1, "TRENDING", 1.5)
        with repo.connection() as conn:
            return conn.execute("SELECT state,gross_r FROM shadow_setups ORDER BY rowid DESC").fetchone()

    assert sample(0, 100)[0] == "WATCH"
    signal.decision = SignalDecision.BUY
    assert sample(1, 100)[0] == "CONFIRMED"
    assert sample(1, 100)[0] == "CONFIRMED"
    assert sample(2, 100.5)[0] == "CONFIRMED"
    assert sample(3, 100)[0] == "OPEN"
    assert tuple(sample(4, 103)) == ("CLOSED", 2)
    assert not repo.get_trades()
    signal.opportunity_key = "two"
    signal.decision = SignalDecision.REJECT
    assert sample(5, 100)[0] == "REJECTED_PROBE"
    assert sample(3605, 100)[0] == "EXPIRED"
