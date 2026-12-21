"""Display-only adapters for terminal records. Never mutate source rows."""
import ast
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from enum import Enum
from html import escape
import json
import math
import re
from zoneinfo import ZoneInfo

from fx_trading_platform.strategies import ALL_STRATEGIES

ZONE = ZoneInfo("Africa/Nairobi")
STRATEGIES = {strategy.name: strategy.title for strategy in ALL_STRATEGIES}
LABELS = {
    "confirmation_tf": "Confirmation Timeframe", "entry_atr": "Entry ATR", "expected_net_rr": "Expected Net R:R",
    "sl": "Stop loss", "tp": "Take profit", "sl_price": "Stop loss", "tp_price": "Target",
    "tp1_price": "First target", "risk_reward": "Reward / risk", "strategy_name": "Strategy",
    "open_risk_pct": "Open risk (%)", "volume": "Volume (lots)", "r_multiple": "Realized R",
    "gross_stop_risk_pct": "Gross stop risk", "signed_stop_risk_pct": "Signed stop risk by currency",
    "double_loss_stress_pct": "Double-loss stress", "currency_margin": "Margin by currency",
    "net_external": "Net cash flows", "net_realized": "Net realized P&L",
    "mean_mfe": "Mean favorable excursion (R)", "mean_mae": "Mean adverse excursion (R)",
    "mean_gross_r": "Mean gross R", "difference_r": "Difference (R)",
    "entry_reasons": "Entry justification", "data_skips": "Skipped observations",
    "screening": "Instrument eligibility", "structural_bracket": "Structural invalidation and targets",
    "score_breakdown": "Score components", "signal_evidence": "Signal evidence",
    "contradictory": "Contradictory evidence", "supporting": "Supporting evidence",
    "management": "Management decision", "invalidation": "Invalidation conditions",
}
ACRONYMS = set("id mt5 pnl atr rsi adx macd ema sma sl tp mfe mae utc r fx api vwap h1 h4 d1 m1 m5 m15 m30".split())
TONES = {
    "buy": {"BUY", "LONG / BUY", "BULLISH"},
    "sell": {"SELL", "SHORT / SELL", "BEARISH"},
    "info": {"INFO", "INFORMATION"},
    "up": {"APPROVED", "ELIGIBLE", "ACTIVE", "HEALTHY", "STRENGTHENING", "ONLINE", "SUCCESS", "SUCCESSFUL", "PASSED", "RUNNING", "CONNECTED"},
    "down": {"REJECT", "REJECTED", "INVALIDATED", "FAILED", "OFFLINE", "DISCONNECTED"},
    "critical": {"CRITICAL", "ERROR", "FATAL"},
    "warn": {"WARNING", "DETERIORATING", "STALE QUOTE", "WEAKENING", "PENDING", "UNCERTAIN", "BLOCKED"},
    "demo": {"WAIT", "COMPLETED", "FILLED", "CLOSED", "NEUTRAL"},
    "muted": {"UNAVAILABLE", "UNKNOWN", "INACTIVE", "INACTIVE M15 PRICES", "—"},
}
ISO = re.compile(r"\b\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?")


def label(key):
    key = str(key)
    if key in LABELS:
        return LABELS[key]
    if key in STRATEGIES:
        return STRATEGIES[key]
    if key.endswith("_pct"):
        key = key[:-4]
    words = [word.upper() if word.lower() in ACRONYMS else word for word in key.split("_")]
    text = " ".join(words)
    return text[:1].upper()+text[1:]


def unpack(value):
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, Enum):
        return value.value
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text.startswith(("{", "[", "(", '"')):
        return value
    try:
        result = json.loads(text)
        if isinstance(result, str) and result.startswith(("{", "[")):
            return unpack(result)
    except (ValueError, RecursionError):
        if len(text) > 65536:
            return value
        try:
            result = ast.literal_eval(text)
        except (ValueError, SyntaxError, RecursionError):
            return value
    return result if isinstance(result, (dict, list, tuple)) else value


def record(value):
    data = unpack(value)
    return data if isinstance(data, Mapping) else {}


def local_time(value):
    try:
        date = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (date if date.tzinfo else date.replace(tzinfo=timezone.utc)).astimezone(ZONE)
    except (ValueError, OverflowError):
        return None


def timestamp(value):
    date = local_time(value)
    if date is None:
        return str(value) if value else "Unavailable"
    return date.strftime("%Y-%m-%d %H:%M:%S") + (f".{date.microsecond:06}".rstrip("0") if date.microsecond else "") + " EAT"


def text(value, key=""):
    """Plain text for compact rows, notifications, chart labels and table cells."""
    value = unpack(value)
    if isinstance(value, Mapping):
        return " · ".join(f"{label(k)} — {text(v, k)}" for k,v in value.items()) or "None recorded"
    if isinstance(value, (list, tuple, set)):
        if key in ("Demand", "Supply") and isinstance(value, (tuple, list)) and len(value) == 2:
            return " – ".join(text(v) for v in value)
        return " · ".join(text(item, key) for item in value) or "None recorded"
    if value is None or isinstance(value, float) and math.isnan(value):
        return "Unavailable"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime):
        return timestamp(value)
    if isinstance(value, (int, float)):
        if str(key).endswith("_pct"):
            return f"{value:,.2f}%" if round(value, 2) == value else f"{value:,}%"
        if str(key).endswith(("_r", "_ms", "_seconds")):
            unit = "R" if str(key).endswith("_r") else " ms" if str(key).endswith("_ms") else " s"
            return f"{value:,}{unit}"
        return str(value)
    value = str(value)
    if value in STRATEGIES and not str(key).endswith("_id"):
        return STRATEGIES[value]
    if re.fullmatch("[A-Z]+(?:_[A-Z]+)+", value) and not str(key).endswith(("_id", "key")):
        return label(value.lower())
    # Broker diagnostics sometimes include a structured suffix after a short message.
    if "{" in value or "[" in value:
        value = _embedded(value)
    return ISO.sub(lambda m: timestamp(m.group()) if not value[m.end():].startswith(" EAT") else m.group(), value)


def _embedded(value):
    """Consume complete payloads in messages without interpreting surrounding prose."""
    result = []
    end = 0
    for match in re.finditer(r"[\[{]", value):
        start = match.start()
        if start < end:
            continue
        try:
            item, stop = json.JSONDecoder().raw_decode(value, start)
        except (ValueError, RecursionError):
            item = unpack(value[start:])
            if isinstance(item, str):
                continue
            stop = len(value)
        result.extend((value[end:start], text(item)))
        end = stop
    return "".join(result) + value[end:]


def details(value, key=""):
    """Nested semantic cards with escaped labels and values."""
    value = unpack(value)
    if isinstance(value, Mapping):
        parts = []
        for name, item in value.items():
            child = unpack(item)
            nested = isinstance(child, (Mapping, list, tuple, set))
            unit = key if str(key).endswith(("_pct", "_ms", "_seconds")) else name
            severity = str(name).lower().replace("_", " ")
            if severity in {"error", "errors", "warning", "warnings", "critical"} and child:
                severity = "critical" if severity == "critical" else "error" if severity.startswith("error") else "warning"
                parts.append(f'<div class="group"><dt>{escape(label(name))}</dt><dd>{alert(name, child, severity=severity)}</dd></div>')
                continue
            part = details(child, unit)
            style = "group" if nested else "fact"
            parts.append(f'<div class="{style}"><dt>{escape(label(name))}</dt><dd>{part}</dd></div>')
        return '<dl class="detail-fields">'+"".join(parts)+"</dl>" if parts else "None recorded"
    if isinstance(value, (list, tuple, set)):
        items = "".join(f"<li>{details(item, key)}</li>" for item in value)
        return f'<ul class="evidence-list">{items}</ul>' if items else "None recorded"
    rendered = text(value, key)
    html = status(rendered)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<span class="fx-number" tabindex="0">{html}</span>'
    return html


def status(value):
    """A textual status badge. Unknown values retain their full readable text."""
    rendered = text(value)
    tone = next((tone for tone, states in TONES.items() if rendered.upper() in states), None)
    safe = escape(rendered).replace("\n", "<br>")
    return f'<span class="evidence-badge status-{tone}">{safe}</span>' if tone else safe


def card(title, value):
    """One named information panel using the shared nested-data renderer."""
    return f'<section class="fx-card"><div class="fx-card-title" role="heading" aria-level="4">{escape(label(title))}</div>{details(value)}</section>'


def alert(title, value, *, severity="warning"):
    """Dedicated, non-interrupting alert with a visible severity label."""
    tone = {"warning": "warn", "critical": "critical", "error": "critical",
            "success": "up", "info": "info"}.get(severity, "warn")
    heading = label(title) if str(title).lower().rstrip("s") == severity else f"{label(severity)} · {label(title)}"
    return (f'<section class="fx-alert status-{tone}" role="note">'
            f'<div class="fx-card-title" role="heading" aria-level="4">{escape(heading)}</div>'
            f'<div class="fx-alert-body">{details(value)}</div></section>')


def metrics(items, title="Account overview"):
    """Responsive metric group. Values are supplied by the existing page logic."""
    cards = []
    for metric_title, value, hint, tone in items:
        tone = tone if tone in {*TONES, "flat"} else "flat"
        cards.append(f'<div class="fx-metric"><small>{escape(label(metric_title))}</small>'
                     f'<strong class="status-{tone}">{status(value)}</strong>'
                     f'<span>{escape(text(hint))}</span></div>')
    return '<section class="fx-card"><div class="fx-card-title" role="heading" aria-level="4">' + escape(title) + '</div><div class="fx-metric-grid">' + ''.join(cards) + '</div></section>'


def table(st, rows, **options):
    """Keep numeric cells sortable and make composite cells readable in place."""
    formatted = []
    config = dict(options.pop("column_config", {}))
    for row in rows:
        cells = {}
        for key, value in row.items():
            config.setdefault(key, label(key))
            if isinstance(value, (str, datetime, Mapping, tuple, list, set, Enum)):
                value = text(value, key)
            cells[key] = value
        formatted.append(cells)
    options.setdefault("width", "stretch")
    options.setdefault("height", "content")
    st.dataframe(formatted, column_config=config, **options)


def risk_comparison(st, current, changes):
    """Display the existing preview without rounding away proposed limit changes."""
    if not changes:
        st.caption("The proposed limits match the current settings.")
        return

    def display(key, value):
        if key.endswith("_pct"):
            return f"{value}%"
        if key == "fixed_lot_size":
            return f"{value} lots"
        return text(value)

    st.markdown("#### Proposed changes")
    st.dataframe([{"Limit": label(key.removesuffix("_pct")),
                   "Current": display(key, getattr(current, key)),
                   "Proposed": display(key, value)} for key, value in changes.items()],
                 hide_index=True, width="stretch", height="content")


def metric_section(st, title, items):
    """Native Streamlit metrics with a shared section header and bordered parent."""
    with st.container(border=True, gap="small"):
        st.markdown(f"#### {title}")
        for column, (name, value) in zip(st.columns(len(items)), items):
            column.metric(name, value)
