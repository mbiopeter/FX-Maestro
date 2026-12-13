"""Prepare immutable replay inputs from market data and archived observations."""

from datetime import timedelta

import pandas as pd

from fx_trading_platform.backtesting.archived_context import archived_context_provider
from fx_trading_platform.economic_calendar.calendar_service import EconomicCalendarService
from fx_trading_platform.market_data.data_service import MarketDataService


def recent_frames(mapped, settings, client, archive, now, research_bars=0):
    counts = {"D1": 265, "H4": 275, "H1": 310, "M30": 270, "M15": 360, "M5": 500, "M1": 2700}
    if research_bars:
        counts["M5"] = research_bars
        for tf, minutes in (("H4", 240), ("H1", 60), ("M30", 30), ("M15", 15), ("M1", 1)):
            counts[tf] = max(counts[tf], (research_bars * 5 + minutes - 1) // minutes + 260)
    frames = {}
    for tf, count in counts.items():
        if tf not in settings.signals.timeframes:
            continue
        fresh = client.get_rates(mapped.broker_symbol, tf, count=count + 1)
        if archive is not None and len(fresh) < count + 1:
            cached = archive.get_market_data(mapped.definition.canonical, tf, limit=count + 1)
            if not cached.empty:
                fresh = pd.concat([cached, fresh], ignore_index=True)
                fresh["timestamp"] = pd.to_datetime(fresh.timestamp, utc=True)
                fresh = fresh.drop_duplicates("timestamp", keep="last").sort_values("timestamp")
        frames[tf] = MarketDataService.drop_unclosed_bar(fresh, tf, now).tail(count).reset_index(drop=True)
    return frames


def recorded_context(mapped, settings, archive, frames):
    symbol = mapped.definition.canonical
    windows, records = [], []
    if archive is not None and "M5" in frames and not frames["M5"].empty:
        times = frames["M5"].timestamp
        records = archive.get_financial_archive(settings.trading_mode.value, symbol,
                                                times.min() - timedelta(minutes=8), times.max())
        calendar = EconomicCalendarService(settings.news, archive)
        windows = [(start, end) for start, end, _ in calendar.blackout_windows(
            [mapped.definition.base_currency, mapped.definition.quote_currency], observed_only=True)]
    return windows, archived_context_provider(symbol, records)
