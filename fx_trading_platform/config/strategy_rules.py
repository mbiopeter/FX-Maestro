"""Validated initial settings for the production strategy set."""

from typing import Annotated

from pydantic import BaseModel, Field, model_validator

STRATEGY_NAMES = (
    "compression", "rsi_reversion", "ma_trend", "opening_range", "mean_reversion",
    "fibonacci_trend", "donchian_turtle", "time_series_momentum", "currency_momentum",
)
Period = Annotated[int, Field(ge=2, le=252)]


class StrategyRules(BaseModel):
    pivot_width: int = Field(2, ge=1, le=6)
    swing_lookback: int = Field(60, ge=25, le=120)
    stop_buffer_atr: float = Field(.15, gt=0, le=1)
    displacement_atr: float = Field(.7, gt=0, le=3)
    equal_level_atr: float = Field(.2, gt=0, le=1)
    smc_zone_bars: int = Field(12, ge=4, le=30)
    scalp_emas: tuple[Period, Period, Period] = (9, 21, 50)
    scalp_rsi: float = Field(54, gt=50, le=70)
    scalp_max_extension_atr: float = Field(1.4, gt=0, le=4)
    scalp_min_volume_ratio: float = Field(.60, ge=0, le=2)
    scalp_target_r: float = Field(2.5, ge=1.5, le=2.5)
    scalp_timeout_bars: int = Field(8, ge=2, le=30)
    london_open_hour: int = Field(8, ge=0, le=23)
    new_york_open_hour: int = Field(8, ge=0, le=23)
    opening_window_minutes: int = Field(120, ge=30, le=240)
    opening_max_atr: float = Field(3, gt=0, le=8)
    opening_min_expansion: float = Field(1.10, ge=1, le=2)
    range_adx: float = Field(23, ge=15, le=30)
    range_rsi: float = Field(32, ge=15, lt=50)
    range_max_atr_ratio: float = Field(1.35, ge=1, le=2)
    trend_emas: tuple[Period, Period, Period] = (20, 50, 200)
    trend_min_adx: float = Field(19, ge=10, le=40)
    fibonacci_zone: tuple[float, float] = (.382, .618)
    donchian_entries: tuple[Period, Period] = (20, 55)
    donchian_exits: tuple[Period, Period] = (10, 20)
    donchian_stop_atr: float = Field(2, ge=1, le=4)
    momentum_horizons: tuple[Period, Period, Period, Period] = (20, 60, 120, 252)
    momentum_min_score: float = Field(.28, gt=0, le=.9)
    strength_intraday: tuple[Period, Period] = (6, 24)
    strength_position: tuple[Period, Period] = (20, 60)
    strength_min_peers: int = Field(3, ge=2, le=10)
    strength_min_gap: float = Field(.30, gt=0, le=1.5)
    spread_atr_fraction: float = Field(.20, gt=0, le=.8)
    min_reward_cost_multiple: float = Field(4, ge=2, le=15)
    overnight_cost_days: int = Field(3, ge=1, le=21)
    direction_margin: float = Field(5, ge=0, le=25)

    @model_validator(mode="after")
    def validate_order(self):
        for values in (self.scalp_emas, self.trend_emas, self.donchian_entries, self.donchian_exits,
                       self.momentum_horizons, self.strength_intraday, self.strength_position):
            if tuple(sorted(set(values))) != values:
                raise ValueError("Strategy periods must be strictly increasing")
        if not 0 < self.fibonacci_zone[0] < self.fibonacci_zone[1] < 1:
            raise ValueError("Fibonacci levels must be ordered and between zero and one")
        if any(exit_period >= entry for exit_period, entry in zip(self.donchian_exits, self.donchian_entries)):
            raise ValueError("Donchian exits must be shorter than their entries")
        return self
