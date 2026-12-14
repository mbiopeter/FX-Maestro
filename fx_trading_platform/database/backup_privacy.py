"""Remove credentials from persisted configuration and diagnostic data."""

import json
import re
from urllib.parse import quote, quote_plus, unquote_plus


_SECRET_NAMES = re.compile(
    r"(?:pass(?:word|phrase|wd)|pwd|apikey|apisecret|token|secret|credential|authorization|authheader|"
    r"privatekey|accesskey(?:id)?|signingkey|sessionid|cookie|mt5login|telegramchatid)(?:s|hash)?$"
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(\b[\w.-]*(?:password|passphrase|passwd|pwd|api[_-]?key|api[_-]?secret|token|secret|"
    r"credential|authorization|private[_-]?key|access[_-]?key|signing[_-]?key|cookie)\s*[:=]\s*)"
    r"(?:bearer\s+[^\s,;]+|\"[^\"]*\"|'[^']*'|[^\s,;&]+)"
)
_URL = re.compile(r"(?i)\b(?:https?|wss?|ftp)://[^\s<>\"']+")
_TELEGRAM_AUTH = re.compile(r"(?i)(api\.telegram\.org/bot)[^/\s?]+")
_BEARER_AUTH = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9+/_.=~:-]{8,}")
_REDACTED = "[REDACTED]"


def secret_name(name: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", name.lower())
    return normalized in {"auth", "authentication"} or bool(_SECRET_NAMES.search(normalized))


def _secret_values(value, private: bool = False):
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _secret_values(item, private or secret_name(name))
    elif isinstance(value, list):
        for item in value:
            yield from _secret_values(item, private)
    elif private and isinstance(value, str):
        yield value


def _redact_url(match: re.Match) -> str:
    url = re.sub(r"(?<=://)[^/?#]*@", "", match[0], count=1)
    url = _TELEGRAM_AUTH.sub(r"\1[REDACTED]", url)
    parts = re.split(r"([?&#;])", url)
    for index in range(2, len(parts), 2):
        key, sep, _ = parts[index].partition("=")
        name = unquote_plus(key).lower()
        if sep and (secret_name(name) or name.endswith("signature") or name in {"key", "auth", "sig", "code"}):
            parts[index] = f"{key}={_REDACTED}"
    return "".join(parts)


class BackupPrivacy:
    def __init__(self, secrets: tuple[str, ...] = ()) -> None:
        values = {value for value in secrets if value}
        self.exact = values
        variants = {variant for value in values if len(value) >= 8
                    for variant in (value, quote(value, safe=""), quote_plus(value, safe=""))}
        self.embedded = sorted(variants, key=len, reverse=True)

    def with_configuration(self, entries) -> "BackupPrivacy":
        values = set(self.exact)
        for name, raw in entries:
            try:
                values.update(_secret_values(json.loads(raw), secret_name(name)))
            except (ValueError, RecursionError):
                if secret_name(name):
                    values.add(raw)
        return BackupPrivacy(tuple(values))

    def text(self, value: str) -> str:
        if value in self.exact:
            return _REDACTED
        for secret in self.embedded:
            value = value.replace(secret, _REDACTED)
        value = _URL.sub(_redact_url, value)
        value = _SECRET_ASSIGNMENT.sub(r"\1[REDACTED]", value)
        return _BEARER_AUTH.sub(r"\1 [REDACTED]", value)

    def _json_value(self, value):
        if isinstance(value, dict):
            return {self.text(key): self._json_value(item) for key, item in value.items() if not secret_name(key)}
        if isinstance(value, list):
            return [self._json_value(item) for item in value]
        return self.text(value) if isinstance(value, str) else value

    def json_text(self, value: str) -> str:
        decoded = json.loads(value)
        clean = self._json_value(decoded)
        return value if clean == decoded else json.dumps(clean, ensure_ascii=False, separators=(",", ":"))

    def row(self, table: str, columns: tuple[str, ...], row: tuple) -> tuple | None:
        if table == "bot_configuration" and (secret_name(row[0]) or row[0] in self.exact):
            return None
        result = []
        for column, value in zip(columns, row, strict=True):
            if isinstance(value, str):
                value = self.json_text(value) if column.endswith("_json") else self.text(value)
            result.append(value)
        return tuple(result)
