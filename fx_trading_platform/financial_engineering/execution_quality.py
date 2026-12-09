"""Attribute quote, broker round-trip, and fill costs without changing order routing."""

from dataclasses import dataclass

from fx_trading_platform.market_data.data_service import MarketSnapshot


@dataclass(frozen=True)
class ExecutionQuality:
    spread_points: float
    spread_cost_estimate: float
    quote_age_seconds: float
    preflight_ms: float
    send_ms: float | None
    adverse_slippage_points: float | None
    adverse_slippage_cost: float | None
    stop_distance_min: float
    freeze_distance_min: float
    decision_to_request_points: float | None
    stop_distance: float
    deviation_points: int
    fill_verified: bool


def measure_execution(
    snapshot: MarketSnapshot, *, buy: bool, desired_entry: float | None, request_price: float,
    actual_fill: float | None, stop: float, volume: float, preflight_ms: float, send_ms: float | None,
    deviation_points: int, fill_verified: bool = False,
) -> ExecutionQuality:
    spec = snapshot.spec
    side = 1 if buy else -1
    adverse = side * (actual_fill - request_price) if actual_fill is not None else None
    value_per_price = spec.trade_tick_value * volume / spec.trade_tick_size
    return ExecutionQuality(
        round(snapshot.spread_price / spec.point, 2), round(snapshot.spread_price * value_per_price, 4),
        snapshot.tick_age_seconds, round(preflight_ms, 3), round(send_ms, 3) if send_ms is not None else None,
        round(adverse / spec.point, 2) if adverse is not None else None,
        round(adverse * value_per_price, 4) if adverse is not None else None,
        spec.min_stop_distance(), spec.trade_freeze_level * spec.point,
        round(side * (request_price - desired_entry) / spec.point, 2) if desired_entry is not None else None,
        abs(request_price - stop), deviation_points, fill_verified,
    )
