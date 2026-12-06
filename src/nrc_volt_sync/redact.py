from __future__ import annotations

import logging
import logging.handlers
import os
import re
from pathlib import Path

_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+\-/=]+")
_QUERY = re.compile(
    r"(?i)(access_token|refresh_token|client_secret|code_verifier|password|oauth_token|id_token)="
    r"([^&\s]+)"
)
_FIELD_NAMES = (
    "access_token|refresh_token|client_secret|code_verifier|password|oauth_token|id_token|di_token"
)
_FIELD = re.compile(
    rf"""(?ix)
    (?P<quote>["'])?
    \b(?P<name>{_FIELD_NAMES})
    (?P=quote)?
    (?P<sep>\s*[:=]\s*)
    (?P<vq>["']?)
    (?P<value>[^"'\\\s,}}&]+)
    """
)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

QUIET_LOGGERS = (
    "httpx",
    "httpcore",
    "urllib3",
    "requests",
    "garminconnect",
    "garth",
    "keyring",
)


def _redact_field(match: re.Match[str]) -> str:
    quote = match.group("quote") or ""
    value_quote = match.group("vq") or ""
    return f"{quote}{match.group('name')}{quote}{match.group('sep')}{value_quote}<redacted>"


def redact_text(value: str) -> str:
    text = _BEARER.sub("Bearer <redacted>", value)
    text = _QUERY.sub(r"\1=<redacted>", text)
    text = _FIELD.sub(_redact_field, text)
    text = _JWT.sub("<redacted>", text)
    return _EMAIL.sub("<redacted-email>", text)


def safe_error_text(error: BaseException, limit: int = 500) -> str:
    return redact_text(f"{type(error).__name__}: {error}")[:limit]


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


class PrivateRotatingFileHandler(logging.handlers.RotatingFileHandler):
    def emit(self, record: logging.LogRecord) -> None:
        super().emit(record)
        self._restrict()

    def _restrict(self) -> None:
        try:
            os.chmod(self.baseFilename, 0o600)
            directory = Path(self.baseFilename).parent
            name = Path(self.baseFilename).name
            for path in directory.glob(f"{name}.*"):
                if path.is_file() and not path.is_symlink():
                    path.chmod(0o600)
        except OSError:
            return


def quiet_provider_logs() -> None:
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
