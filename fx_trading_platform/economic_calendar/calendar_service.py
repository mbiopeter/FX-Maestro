"""Economic calendar parser supporting public ForexFactory/Faireconomy JSON and blackout checks."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

import requests

from fx_trading_platform.pipeline import timed
from fx_trading_platform.config.settings import NewsSettings
from fx_trading_platform.database.repository import TradingRepository

logger = logging.getLogger("fx_trading_platform.economic_calendar")

PUBLIC_CALENDAR_URLS: tuple[str, ...] = (
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://cdn-nfs.faireconomy.media/ff_calendar_thisweek.json",
)

# Events where higher-than-forecast number is usually negative for currency (e.g. unemployment)
INVERSE_SURPRISE_KEYWORDS = ("unemployment", "jobless claims")


@dataclass(frozen=True)
class EconomicEventItem:
    event_hash: str
    title: str
    country: str
    currency: str
    scheduled_at: datetime
    importance: str       # HIGH, MEDIUM, LOW
    actual: str | None
    forecast: str | None
    previous: str | None
    source: str
    impact_direction: str # BULLISH, BEARISH, NEUTRAL
    status: str           # SCHEDULED, RELEASED


class EconomicCalendarService:
    """Monitors scheduled macroeconomic releases, actual-vs-forecast surprises, and blackout windows."""

    def __init__(
        self,
        settings: NewsSettings,
        repository: TradingRepository,
        http_getter: Callable[[str, int], str] | None = None,
    ) -> None:
        self.settings = settings
        self._repo = repository
        self._http_getter = http_getter or self._default_http_get
        self.last_refresh_ok = False
        self.last_error: str | None = None

    @staticmethod
    def _default_http_get(url: str, timeout: int) -> str:
        resp = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "FXGoldTradingDesk/1.0 (+economic-calendar)"},
        )
        resp.raise_for_status()
        return resp.text

    def health(self, now: datetime) -> str:
        if not self.last_refresh_ok:
            return "UNAVAILABLE"
        age = (now - self.observed_at).total_seconds()
        if not 0 <= age <= 2 * self.settings.refresh_interval_minutes * 60:
            return "STALE"
        if now.astimezone(timezone.utc).isocalendar()[:2] not in self.weeks:
            return "OUT_OF_COVERAGE"
        return "AVAILABLE"

    @timed("calendar")
    def refresh(self, now: datetime | None = None) -> list[EconomicEventItem]:
        """Fetch weekly economic calendar from public feed with fallback URLs."""
        self.last_refresh_ok = False
        if not self.settings.enabled:
            self.last_refresh_ok = False
            return []

        raw_text: str | None = None
        used_source = "Faireconomy/ForexFactory"
        for url in PUBLIC_CALENDAR_URLS:
            try:
                raw_text = self._http_getter(url, self.settings.request_timeout_seconds)
                if raw_text:
                    break
            except Exception as exc:
                self.last_error = str(exc)
                logger.debug("Calendar source %s failed: %s", url, exc)

        if not raw_text:
            self.last_refresh_ok = False
            return []

        try:
            payload = json.loads(raw_text)
        except Exception as exc:
            self.last_refresh_ok = False
            self.last_error = f"Invalid calendar JSON: {exc}"
            return []

        if not isinstance(payload, list) or not all(isinstance(row, dict) for row in payload):
            self.last_error = "Malformed calendar feed"
            return []
        items: list[EconomicEventItem] = []
        records = []
        for row in payload:
            item = self._parse_row(row, source=used_source)
            if item is None:
                continue
            items.append(item)
            records.append(
                {
                    "event_hash": item.event_hash,
                    "title": item.title,
                    "country": item.country,
                    "currency": item.currency,
                    "scheduled_at": item.scheduled_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "importance": item.importance,
                    "actual": item.actual,
                    "forecast": item.forecast,
                    "previous": item.previous,
                    "source": item.source,
                    "impact_direction": item.impact_direction,
                    "status": item.status,
                }
            )

        if not items:
            self.last_error = "No usable calendar events"
            return []
        self._repo.upsert_economic_events(records)
        self.observed_at = now or datetime.now(timezone.utc)
        self.weeks = {item.scheduled_at.astimezone(timezone.utc).isocalendar()[:2] for item in items}
        self.last_refresh_ok = True
        self.last_error = None
        return items

    def is_in_blackout(
        self,
        currencies: list[str],
        now_utc: datetime | None = None,
    ) -> tuple[bool, str | None]:
        """Check whether any currency (or USD for XAUUSD) has an active high-impact blackout."""
        ref_now = now_utc or datetime.now(timezone.utc)
        for start, end, reason in self.blackout_windows(currencies):
            if start <= ref_now <= end:
                return True, reason
        return False, None

    def blackout_windows(self, currencies: list[str], *, observed_only: bool = False) -> list[tuple[datetime, datetime, str]]:
        """Return blackout windows using the shared currency and impact filters."""
        target_ccys = set(c.upper() for c in currencies)
        if "XAU" in target_ccys:
            target_ccys.add("USD")

        before = timedelta(minutes=self.settings.blackout_before_high_impact_minutes)
        after = timedelta(minutes=self.settings.blackout_after_high_impact_minutes)

        windows = []
        for ev in self._repo.get_economic_events(limit=250):
            if str(ev.get("importance", "")).upper() != "HIGH":
                continue
            if str(ev.get("currency", "")).upper() not in target_ccys:
                continue
            try:
                ev_time = datetime.fromisoformat(str(ev["scheduled_at"]).replace("Z", "+00:00"))
            except Exception:
                continue
            if ev_time.tzinfo is None:
                ev_time = ev_time.replace(tzinfo=timezone.utc)
            reason = f"High-impact event blackout: {ev['currency']} {ev['title']} at {ev['scheduled_at']}"
            start, end = ev_time - before, ev_time + after
            if observed_only:
                try:
                    available = datetime.fromisoformat(str(ev["updated_at"]).replace("Z", "+00:00"))
                except (KeyError, ValueError):
                    continue
                if available.utcoffset() is None or available > end:
                    continue
                start = max(start, available)
            windows.append((start, end, reason))
        return windows

    def _parse_row(self, row: dict, source: str) -> EconomicEventItem | None:
        title = str(row.get("title", "")).strip()
        ccy = str(row.get("country", row.get("currency", ""))).strip().upper()
        date_str = str(row.get("date", "")).strip()
        if not title or not ccy or not date_str:
            return None

        try:
            dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt = dt.astimezone(timezone.utc)
        except Exception:
            return None

        impact_raw = str(row.get("impact", "Medium")).strip().upper()
        if impact_raw in ("HIGH", "RED", "3"):
            importance = "HIGH"
        elif impact_raw in ("LOW", "YELLOW", "1"):
            importance = "LOW"
        else:
            importance = "MEDIUM"

        actual = str(row["actual"]).strip() if row.get("actual") not in (None, "") else None
        forecast = str(row["forecast"]).strip() if row.get("forecast") not in (None, "") else None
        previous = str(row["previous"]).strip() if row.get("previous") not in (None, "") else None

        status = "RELEASED" if actual is not None else "SCHEDULED"
        impact_direction = self._evaluate_surprise(title, actual, forecast)

        ev_hash = hashlib.sha256(f"{ccy}|{title.lower()}|{dt.strftime('%Y-%m-%dT%H:%M')}".encode("utf-8")).hexdigest()
        return EconomicEventItem(
            event_hash=ev_hash,
            title=title,
            country=ccy,
            currency=ccy,
            scheduled_at=dt,
            importance=importance,
            actual=actual,
            forecast=forecast,
            previous=previous,
            source=source,
            impact_direction=impact_direction,
            status=status,
        )

    @staticmethod
    def _evaluate_surprise(title: str, actual: str | None, forecast: str | None) -> str:
        if actual is None or forecast is None:
            return "NEUTRAL"
        surprise = release_difference(actual, forecast)
        if surprise is None or surprise[0] == 0:
            return "NEUTRAL"
        inverse = any(k in title.lower() for k in INVERSE_SURPRISE_KEYWORDS)
        positive_surprise = surprise[0] < 0 if inverse else surprise[0] > 0
        return "BULLISH" if positive_surprise else "BEARISH"


def release_difference(actual, forecast):
    """Raw release minus consensus, comparing compatible units only."""
    values = []
    for raw in (actual, forecast):
        match = re.fullmatch(r"([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*([KMB%]?)",
                             str(raw).strip().upper())
        if not match:
            return None
        number, unit = match.groups()
        scale = {"K": 1e3, "M": 1e6, "B": 1e9}.get(unit, 1)
        values.append((float(number.replace(",", "")) * scale, unit == "%"))
    (a, pct), (f, other_pct) = values
    if pct != other_pct:
        return None
    return round(a - f, 10), "percentage points" if pct else "units"
