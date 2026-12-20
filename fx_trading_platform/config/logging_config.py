"""Structured logging setup with rotating file logs and optional SQLite sink."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fx_trading_platform.database.repository import TradingRepository


class SQLiteLogHandler(logging.Handler):
    """Persists WARNING+ (or configured level) logs into the SQLite system_logs table."""

    def __init__(self, repository: TradingRepository, level: int = logging.WARNING) -> None:
        super().__init__(level=level)
        self._repository = repository
        self._in_emit = False

    def emit(self, record: logging.LogRecord) -> None:
        if record.name == "fx_trading_platform.pipeline" or self._in_emit:
            return
        self._in_emit = True
        try:
            self._repository.insert_system_log(
                level=record.levelname,
                module=record.name,
                message=self.format(record),
                details={"pathname": record.pathname, "lineno": record.lineno},
            )
        except Exception:
            # Never raise from logging sink
            pass
        finally:
            self._in_emit = False


def configure_logging(
    logs_dir: Path,
    level: str = "INFO",
    repository: TradingRepository | None = None,
) -> logging.Logger:
    """Configure root logger for the trading platform."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    root_logger = logging.getLogger("fx_trading_platform")
    root_logger.setLevel(numeric_level)
    root_logger.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    file_handler = RotatingFileHandler(
        filename=logs_dir / "trading_platform.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    if repository is not None:
        db_handler = SQLiteLogHandler(repository=repository, level=logging.INFO)
        db_handler.setFormatter(logging.Formatter("%(message)s"))
        root_logger.addHandler(db_handler)

    return root_logger
