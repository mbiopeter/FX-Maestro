"""Adapt recorded decision-time observations to causal replay context."""

from bisect import bisect_right
from hashlib import sha256
import json
from datetime import datetime, timedelta

from fx_trading_platform.backtesting.backtest_engine import HistoricalContext
from fx_trading_platform.financial_engineering.macro import MacroObservation
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext


def archived_context_provider(symbol: str, records: list[tuple[datetime, dict]], max_age: timedelta = timedelta(minutes=8)):
    records = sorted(records, key=lambda item: item[0])
    times = [at for at, _ in records]
    unavailable = HistoricalContext(
        InstrumentFundamentalContext(symbol, "UNAVAILABLE", 0.0, False, "No archived as-of macro context", 0.0)
    )

    def at_time(at: datetime) -> HistoricalContext:
        index = bisect_right(times, at) - 1
        if index < 0:
            return unavailable
        available, report = records[index]
        observed = datetime.fromisoformat(report["as_of"])
        if not observed <= available <= at or at - observed > max_age:
            return unavailable
        macro = report["macro"]
        context = InstrumentFundamentalContext(
            symbol, macro["outlook"], macro.get("bias_score", 0.0), macro.get("has_data", False),
            macro["summary"], macro.get("news_quality_score", 0.0),
        )
        observations = tuple(
            MacroObservation(**{**row, "available_at": datetime.fromisoformat(row["available_at"]),
                                "topics": tuple(row["topics"]), "entities": tuple(row["entities"])})
            for row in macro["observations"]
        )
        return HistoricalContext(context, macro["currency_strength_difference"],
                                 blackout=(bool(macro["blackout"]), macro["blackout"]),
                                 macro_observations=observations, available_at=available)

    digest = sha256(str(max_age.total_seconds()).encode())
    for available, report in records:
        digest.update(json.dumps([available.isoformat(), report["as_of"], report["macro"]],
                                 sort_keys=True, separators=(",", ":")).encode())
    at_time.archive_digest = digest.hexdigest()
    return at_time
