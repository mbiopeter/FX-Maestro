"""Market data retrieval, incremental SQLite caching, closed-candle slicing, and integrity checks."""

from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd

from fx_trading_platform.pipeline import timed
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS, MT5Client
from fx_trading_platform.mt5.models import SymbolSpec, TickData
from fx_trading_platform.mt5.symbol_mapper import MappedSymbol

logger = logging.getLogger("fx_trading_platform.market_data")


@dataclass(frozen=True)
class MarketSnapshot:
    canonical_symbol: str
    broker_symbol: str
    spec: SymbolSpec
    tick: TickData
    spread_price: float
    spread_pips_or_points: float
    is_stale: bool
    market_open: bool
    tick_age_seconds: float


class MarketDataService:
    """Provides verified broker ticks and closed-candle OHLCV series with SQLite caching."""

    def __init__(
        self,
        mt5_client: MT5Client,
        repository: TradingRepository,
        max_tick_age_seconds: int = 60,
    ) -> None:
        self._mt5 = mt5_client
        self._repo = repository
        self._max_tick_age_seconds = max_tick_age_seconds

        self._screening = OrderedDict()
        self._closed = OrderedDict()

    @staticmethod
    def _remember(cache, key, value):
        cache[key] = value
        cache.move_to_end(key)
        if len(cache) > 256:
            cache.popitem(last=False)

    @timed("screen")
    def screen(self, symbol, frame, spread, limit, *, details=None):
        """Reuse only exact closed-frame inputs. Reprice when the spread changes."""
        from fx_trading_platform.market_data.eligibility import activity
        from fx_trading_platform.technical_analysis.indicators import compute_indicator_series

        previous = self._screening.get(symbol)
        if previous and previous[0].equals(frame):
            if previous[1:3] == (spread, limit):
                result = previous[3]
                if details is not None:
                    if len(previous) > 5 and previous[5] is not None:
                        details.update(previous[5])
                    else:
                        activity(frame, spread, limit, compute=lambda _: previous[4], details=details)
                        details["reason"] = result[1]
                        details["outcome"] = "pass" if result[1] == "eligible" else "fail"
                return result
            indicators = previous[4]
        else:
            indicators = None
        def compute(data):
            nonlocal indicators
            if indicators is None:
                indicators = compute_indicator_series(data)
            return indicators
        result = activity(frame, spread, limit, compute=compute, details=details)
        self._remember(self._screening, symbol, (frame.copy(), spread, limit, result, indicators,
                                                 dict(details) if details is not None else None))
        return result

    def fresh(self, tick: TickData, now: datetime) -> bool:
        return -5 <= (now-tick.time).total_seconds() <= self._max_tick_age_seconds

    @timed("snapshot")
    def get_live_snapshot(self, mapped: MappedSymbol, now_utc: datetime | None = None, *, screening=False) -> MarketSnapshot | None:
        """Fetch live tick and validate freshness & market state. Never invents prices."""
        if not self._mt5.ensure_connected():
            return None
        tick = self._mt5.get_tick(mapped.broker_symbol)
        if tick is None:
            return None

        ref_now = now_utc or datetime.now(timezone.utc)
        age = (ref_now - tick.time).total_seconds()
        is_stale = not self.fresh(tick, ref_now)
        # A stale screen cannot enter. Held positions and fresh decisions always refresh the contract.
        spec = mapped.spec if screening and is_stale else self._mt5.get_symbol_spec(
            mapped.broker_symbol, canonical_symbol=mapped.definition.canonical, select_symbol=False)
        if spec is None or not spec.is_valid():
            return None
        market_open = spec.trade_mode != 0 and not is_stale

        spread_price = tick.spread_price
        if mapped.definition.is_metal:
            spread_metric = spread_price  # dollar spread for XAUUSD / XAGUSD
        else:
            pip_size = 0.01 if spec.digits in (2, 3) else 0.0001
            spread_metric = spread_price / pip_size

        return MarketSnapshot(
            canonical_symbol=mapped.definition.canonical,
            broker_symbol=mapped.broker_symbol,
            spec=spec,
            tick=tick,
            spread_price=spread_price,
            spread_pips_or_points=spread_metric,
            is_stale=is_stale,
            market_open=market_open,
            tick_age_seconds=age,
        )

    @timed("candles")
    def sync_ohlcv(
        self,
        mapped: MappedSymbol,
        timeframe: str,
        bars: int = 300,
        closed_only: bool = True,
        now_utc: datetime | None = None,
        reuse_closed_cache: bool = False,
    ) -> pd.DataFrame:
        """Fetch incremental OHLCV bars from MT5, cache in SQLite, and return clean DataFrame."""
        tf = timeframe.upper()
        tf_sec = TIMEFRAME_SECONDS[tf]
        ref_now = now_utc or datetime.now(timezone.utc)
        key = (mapped.definition.canonical, mapped.broker_symbol, tf, bars,
               getattr(self._mt5, "connection_generation", 0))
        reuse = reuse_closed_cache and closed_only and tf == "M15"
        if reuse and key in self._closed:
            cached = self._closed[key]
            if tf_sec <= (ref_now-cached.timestamp.iloc[-1]).total_seconds() < 2*tf_sec:
                return cached.copy()
        if not reuse and tf == "M15":
            self._closed.clear()
        latest_cached_iso = self._repo.get_latest_bar_timestamp(mapped.definition.canonical, tf)
        if reuse_closed_cache and closed_only and latest_cached_iso:
            through = ref_now - timedelta(seconds=tf_sec)
            cached = self._repo.get_market_data(mapped.definition.canonical, tf, limit=bars, through=through)
            if len(cached) == bars and timedelta(seconds=tf_sec) <= ref_now - cached.timestamp.iloc[-1] < 2 * timedelta(seconds=tf_sec):
                if reuse:
                    self._remember(self._closed, key, cached.copy())
                return cached

        # Determine incremental pull count (at least 5 bars to update latest forming/closed bar, or full `bars`)
        fetch_count = bars + int(closed_only)
        if latest_cached_iso:
            latest_dt = datetime.fromisoformat(latest_cached_iso.replace("Z", "+00:00"))
            elapsed_bars = int(max(0, (ref_now - latest_dt).total_seconds()) // tf_sec) + 5
            if elapsed_bars < bars:
                # Ensure we have enough cached rows first
                if self._repo.has_bar_history(mapped.definition.canonical, tf, bars):
                    fetch_count = max(5, elapsed_bars)

        if self._mt5.ensure_connected():
            fresh_df = self._mt5.get_rates(mapped.broker_symbol, tf, count=fetch_count)
            if not fresh_df.empty:
                self._repo.upsert_market_data(mapped.definition.canonical, tf, fresh_df)

        df = self._repo.get_market_data(mapped.definition.canonical, tf, limit=bars + 2)
        if df.empty:
            return df

        if closed_only:
            df = self.drop_unclosed_bar(df, tf, now_utc=now_utc)

        if len(df) > bars:
            df = df.iloc[-bars:].reset_index(drop=True)
        if reuse and len(df) == bars:
            self._remember(self._closed, key, df.copy())
        return df

    @staticmethod
    def drop_unclosed_bar(df: pd.DataFrame, timeframe: str, now_utc: datetime | None = None) -> pd.DataFrame:
        """Exclude the currently forming candle to prevent repainting."""
        if df.empty:
            return df
        tf_sec = TIMEFRAME_SECONDS[timeframe.upper()]
        ref_now = now_utc or datetime.now(timezone.utc)
        latest_closed_open = ref_now - timedelta(seconds=tf_sec)
        return df.loc[pd.to_datetime(df["timestamp"], utc=True) <= latest_closed_open].reset_index(drop=True)

    @staticmethod
    def detect_missing_candles(df: pd.DataFrame, timeframe: str) -> list[datetime]:
        """Identify unexpected weekday gaps exceeding 2x timeframe interval."""
        if len(df) < 2:
            return []
        tf_sec = TIMEFRAME_SECONDS[timeframe.upper()]
        ts = pd.to_datetime(df["timestamp"], utc=True).tolist()
        gaps: list[datetime] = []
        for prev, curr in zip(ts, ts[1:]):
            delta = (curr - prev).total_seconds()
            if delta > tf_sec * 1.5:
                # Ignore normal weekend market closure (Fri ~22:00 UTC -> Sun ~22:00 UTC)
                if prev.weekday() == 4 and curr.weekday() in (6, 0) and delta <= 60 * 3600:
                    continue
                gaps.append(prev)
        return gaps
