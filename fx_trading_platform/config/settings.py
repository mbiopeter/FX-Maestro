"""Pydantic settings and runtime configuration management."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Optional

from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from fx_trading_platform.database.repository import TradingRepository


class TradingMode(str, Enum):
    """Execution ledger and expected MetaTrader account type."""

    @classmethod
    def for_account(cls, is_real: bool) -> "TradingMode":
        return cls.LIVE if is_real else cls.DEMO

    DEMO = "DEMO"
    LIVE = "LIVE"


class MT5Settings(BaseModel):
    """MetaTrader 5 connection configuration."""

    terminal_path: Optional[str] = None
    login: Optional[int] = None
    password: Optional[SecretStr] = None
    server: Optional[str] = None
    timeout_ms: int = 10_000
    magic_number: int = 20261208
    reconnect_interval_seconds: int = 15
    max_tick_age_seconds: int = 60


class ExecutionSettings(BaseModel):
    """Limits for refreshing an entry before it reaches the broker."""

    max_attempts: int = Field(default=3, ge=1, le=5)
    signal_max_age_seconds: int = Field(default=300, ge=1, le=300)
    retry_delay_seconds: float = Field(default=0.15, ge=0, le=1)
    forex_deviation_ticks: int = Field(default=10, ge=0, le=100)
    metal_deviation_ticks: int = Field(default=20, ge=0, le=100)
    instrument_deviation_ticks: dict[str, Annotated[int, Field(ge=0, le=100)]] = Field(default_factory=dict)


class RiskSettings(BaseModel):
    """Centralized portfolio risk parameters."""

    risk_per_trade_pct: float = Field(default=0.5, ge=0.05, le=5.0)
    commission_per_lot: float = Field(default=7., ge=0, allow_inf_nan=False)
    stop_slippage_points: float = Field(default=2., ge=0, allow_inf_nan=False)
    fixed_lot_size: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    max_aggregate_open_risk_pct: float = Field(default=2.0, ge=0.25, le=20.0)
    max_simultaneous_positions: int = Field(default=5, ge=1, le=50)
    daily_loss_limit_pct: float = Field(default=3.0, ge=0.5, le=25.0)
    max_drawdown_pct: float = Field(default=8.0, ge=1.0, le=50.0)
    min_risk_reward: float = Field(default=1.5, ge=1.0, le=10.0)
    max_consecutive_losses: int = Field(default=4, ge=1, le=20)
    max_currency_exposure_pct: float = Field(default=1.5, ge=0.5, le=10.0)
    max_gold_exposure_pct: float = Field(default=1.0, ge=0.25, le=10.0)
    min_margin_level_pct: float = Field(default=200.0, ge=100.0, le=5000.0)
    partial_tp_enabled: bool = True
    partial_tp_close_ratio: float = Field(default=0.5, ge=0.1, le=0.9)
    close_positions_on_risk_breach: bool = False  # Never auto-close unless explicitly enabled


class SignalWeights(BaseModel):
    """Configurable 100-point signal scoring weights."""

    higher_timeframe_alignment: float = 15.0
    market_structure: float = 15.0
    strategy_confirmation: float = 15.0
    entry_confirmation: float = 15.0
    momentum_volatility: float = 10.0
    fundamental_alignment: float = 10.0
    news_quality_impact: float = 10.0
    currency_strength: float = 5.0
    risk_reward_quality: float = 5.0

    def total_possible(self) -> float:
        return (
            self.higher_timeframe_alignment
            + self.market_structure
            + self.strategy_confirmation
            + self.entry_confirmation
            + self.momentum_volatility
            + self.fundamental_alignment
            + self.news_quality_impact
            + self.currency_strength
            + self.risk_reward_quality
        )


class SignalSettings(BaseModel):
    """Unified signal generation thresholds and strategy switches."""

    min_signal_score: float = Field(default=75.0, ge=0.0, le=100.0)
    countertrend_min_score: float = Field(default=85.0, ge=50.0, le=100.0)
    allow_countertrend: bool = True
    demo_experience_filter: bool = True
    weights: SignalWeights = Field(default_factory=SignalWeights)
    enabled_strategies: dict[str, bool] = Field(
        default_factory=lambda: {
            "trend_following": True,
            "breakout_retest": True,
            "support_resistance": True,
            "supply_demand": True,
            "smc": True,
            "reversal_trading": True,
        }
    )
    strategy_periods: dict[str, Annotated[int, Field(ge=2, le=120)]] = Field(default_factory=dict)
    timeframes: tuple[str, ...] = ("D1", "H4", "H1", "M30", "M15", "M5", "M1")

    @field_validator("strategy_periods")
    @classmethod
    def check_periods(cls, periods: dict[str, int]) -> dict[str, int]:
        if periods.get("sessionbreak", 4) > 19:
            raise ValueError("The session opening range must end before 12:00 UTC")
        if periods.get("emacross", 20) < 3:
            raise ValueError("EMA Crossover needs different fast and slow lookbacks")
        return periods


class TradeManagementSettings(BaseModel):
    review_horizon_hours: int = Field(default=24, ge=1, le=168)
    position_poll_seconds: int = Field(default=10, ge=3, le=60)
    runner_latency_seconds: float = Field(default=2.0, ge=0, le=60)
    runner_room_atr: float = Field(default=1.6, ge=.5, le=5)
    runner_start_r: float = Field(default=1.5, ge=.5, le=5)
    runner_giveback: float = Field(default=.35, ge=.1, le=1)
    reversal_enabled: bool = True
    reversal_confidence: int = Field(default=65, ge=50, le=100)
    minimum_evidence: int = Field(default=3, ge=2, le=7)
    confirmation_bars: int = Field(default=2, ge=2, le=5)
    breakeven_enabled: bool = True
    adaptive_management_enabled: bool = True
    setup_thesis_shadow_enabled: bool = True
    dynamic_management_enabled: bool = True
    dynamic_tp_enabled: bool = True
    progressive_stop_enabled: bool = True
    early_profit_exit_enabled: bool = True
    early_loss_exit_enabled: bool = True
    require_heikin_ashi: bool = True
    require_momentum: bool = True
    expansion_approach_atr: float = Field(default=1.5, ge=.01, le=5)
    expansion_step_atr: float = Field(default=.5, ge=.01, le=5)
    stop_improvement_atr: float = Field(default=.5, ge=.01, le=5)
    structure_buffer_atr: float = Field(default=.5, ge=.01, le=3)


class SessionSettings(BaseModel):
    """UTC trading session windows for Forex and XAUUSD."""

    enforce_sessions: bool = True
    forex_utc_start_hour: int = 0
    forex_utc_end_hour: int = 23
    gold_utc_start_hour: int = 1   # Avoid wide rollover hour (22:00-01:00 UTC)
    gold_utc_end_hour: int = 21


class NewsSettings(BaseModel):
    """Public news and economic calendar polling configuration."""

    enabled: bool = True
    refresh_interval_minutes: int = 15
    blackout_before_high_impact_minutes: int = 30
    blackout_after_high_impact_minutes: int = 15
    max_article_age_hours: int = 24
    request_timeout_seconds: int = 10


class NotificationSettings(BaseModel):
    """Desktop and optional Telegram notifications."""

    desktop_enabled: bool = True
    telegram_enabled: bool = False
    telegram_bot_token: Optional[SecretStr] = None
    telegram_chat_id: Optional[str] = None


class DashboardSettings(BaseModel):
    """Streamlit dashboard preferences."""

    refresh_interval_seconds: int = 10
    dark_theme: bool = True  # Accepted for older configurations. The dashboard uses system appearance.


class AppSettings(BaseSettings):
    """Top-level application settings loaded from environment and optional .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    trading_mode: TradingMode = TradingMode.DEMO
    enable_exotic_pairs: bool = False
    stream_token: SecretStr | None = None  # Empty selects polling only.
    stream_port: int = Field(default=18754, ge=1024, le=65535)
    stream_dashboard_port: int = Field(default=18755, ge=1024, le=65535)
    stream_timeout_seconds: int = Field(default=12, ge=5, le=120)
    stream_fallback: bool = True
    stream_management_ms: int = Field(default=500, ge=200, le=10000)

    base_dir: Path = Field(default_factory=lambda: Path(__file__).resolve().parent.parent)
    database_path: Path = Field(default=Path("data/trading_platform.db"))
    screenshots_dir: Path = Field(default=Path("data/screenshots"))
    backtests_dir: Path = Field(default=Path("data/backtests"))
    logs_dir: Path = Field(default=Path("logs"))
    log_level: str = "INFO"

    mt5: MT5Settings = Field(default_factory=MT5Settings)
    execution: ExecutionSettings = Field(default_factory=ExecutionSettings)
    risk: RiskSettings = Field(default_factory=RiskSettings)
    signals: SignalSettings = Field(default_factory=SignalSettings)
    trade_management: TradeManagementSettings = Field(default_factory=TradeManagementSettings)
    sessions: SessionSettings = Field(default_factory=SessionSettings)
    news: NewsSettings = Field(default_factory=NewsSettings)
    notifications: NotificationSettings = Field(default_factory=NotificationSettings)
    dashboard: DashboardSettings = Field(default_factory=DashboardSettings)

    @field_validator("stream_token")
    @classmethod
    def validate_stream_token(cls, value):
        if not value:
            return None
        import re
        if not re.fullmatch(r"[A-Za-z0-9_-]{24,128}", value.get_secret_value()):
            raise ValueError("Use a 24–128 character URL-safe stream token")
        return value

    def resolve_path(self, path: Path) -> Path:
        """Resolve relative paths against the platform root directory."""
        if path.is_absolute():
            return path
        return (self.base_dir / path).resolve()

    @property
    def resolved_db_path(self) -> Path:
        return self.resolve_path(self.database_path)

    @property
    def resolved_screenshots_dir(self) -> Path:
        return self.resolve_path(self.screenshots_dir)

    @property
    def resolved_backtests_dir(self) -> Path:
        return self.resolve_path(self.backtests_dir)

    @property
    def resolved_logs_dir(self) -> Path:
        return self.resolve_path(self.logs_dir)

    def ensure_directories(self) -> None:
        """Create required data and log directories."""
        self.resolved_db_path.parent.mkdir(parents=True, exist_ok=True)
        self.resolved_screenshots_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_backtests_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_logs_dir.mkdir(parents=True, exist_ok=True)


def apply_analysis_configuration(settings: AppSettings, repository: TradingRepository) -> None:
    """Load persisted overrides shared by analysis and historical replay."""
    signals = repository.get_config("signal_settings")
    management = repository.get_config("trade_management")
    if signals is not None:
        settings.signals = SignalSettings.model_validate(signals)
    if management is not None:
        settings.trade_management = TradeManagementSettings.model_validate(management)


def load_settings(env_file: Path | None = None) -> AppSettings:
    """Load settings from environment / .env and apply flat env overrides cleanly."""
    import os
    from dotenv import dotenv_values

    kwargs: dict[str, object] = {}
    if env_file is not None and env_file.exists():
        kwargs["_env_file"] = str(env_file)

    settings = AppSettings(**kwargs)  # type: ignore[arg-type]
    file_values = dotenv_values(
        kwargs.get("_env_file", settings.model_config["env_file"]), encoding="utf-8",
    )

    def get(key: str) -> str | None:
        return os.getenv(key, file_values.get(key))

    # Flat overrides accept either a project .env file or process variables.
    if val := get("MT5_TERMINAL_PATH"):
        settings.mt5.terminal_path = val
    if val := get("MT5_LOGIN"):
        settings.mt5.login = int(val)
    if val := get("MT5_PASSWORD"):
        settings.mt5.password = SecretStr(val)
    if val := get("MT5_SERVER"):
        settings.mt5.server = val
    if val := get("MT5_TIMEOUT_MS"):
        settings.mt5.timeout_ms = int(val)
    if val := get("MT5_MAGIC_NUMBER"):
        settings.mt5.magic_number = int(val)

    if val := get("RISK_PER_TRADE_PCT"):
        settings.risk.risk_per_trade_pct = float(val)
    if val := get("MAX_AGGREGATE_OPEN_RISK_PCT"):
        settings.risk.max_aggregate_open_risk_pct = float(val)
    if val := get("MAX_SIMULTANEOUS_POSITIONS"):
        settings.risk.max_simultaneous_positions = int(val)
    if val := get("DAILY_LOSS_LIMIT_PCT"):
        settings.risk.daily_loss_limit_pct = float(val)
    if val := get("MAX_DRAWDOWN_PCT"):
        settings.risk.max_drawdown_pct = float(val)
    if val := get("MIN_RISK_REWARD"):
        settings.risk.min_risk_reward = float(val)
    if val := get("MAX_CONSECUTIVE_LOSSES"):
        settings.risk.max_consecutive_losses = int(val)

    if val := get("MIN_SIGNAL_SCORE"):
        settings.signals.min_signal_score = float(val)

    if val := get("TELEGRAM_ENABLED"):
        settings.notifications.telegram_enabled = val.lower() == "true"
    if val := get("TELEGRAM_BOT_TOKEN"):
        settings.notifications.telegram_bot_token = SecretStr(val)
    if val := get("TELEGRAM_CHAT_ID"):
        settings.notifications.telegram_chat_id = val
    if val := get("DESKTOP_NOTIFICATIONS_ENABLED"):
        settings.notifications.desktop_enabled = val.lower() == "true"

    settings.ensure_directories()
    return settings
