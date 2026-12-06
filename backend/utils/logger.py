"""Logging setup with secret redaction.

Every handler gets a :class:`RedactingFilter` so API keys and passwords that
slip into a log message are masked before they reach a file or the console.
"""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Iterable, Optional

_SECRETS: set[str] = set()
_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)(api[_-]?key|password|passwd|secret|token)(\s*[=:]\s*)([^\s,;'\"]+)"),
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]+"),
    re.compile(r"(postgres(?:ql)?://[^:/\s]+:)([^@\s]+)(@)"),
]


def register_secrets(values: Iterable[str]) -> None:
    """Register literal secret values that must never appear in logs."""
    for v in values:
        if v and len(v) >= 4:
            _SECRETS.add(v)


def redact(text: str) -> str:
    """Mask registered secrets and common secret patterns in ``text``."""
    for s in _SECRETS:
        text = text.replace(s, "***")
    text = _PATTERNS[0].sub("sk-***", text)
    text = _PATTERNS[1].sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
    text = _PATTERNS[2].sub(lambda m: f"{m.group(1)}***", text)
    text = _PATTERNS[3].sub(lambda m: f"{m.group(1)}***{m.group(3)}", text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:  # never break logging
            pass
        return True


_CONFIGURED = False


def setup_logging(level: str = "INFO", log_file: Optional[Path] = None) -> logging.Logger:
    """Configure the ``promptopt`` logger (idempotent; call again to change level/file)."""
    global _CONFIGURED
    logger = logging.getLogger("promptopt")
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.propagate = False
    if _CONFIGURED:
        for h in list(logger.handlers):
            logger.removeHandler(h)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file:
        try:
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            handlers.append(RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8"))
        except OSError:
            pass
    for h in handlers:
        h.setFormatter(fmt)
        h.addFilter(RedactingFilter())
        logger.addHandler(h)
    _CONFIGURED = True
    return logger


def get_logger(name: str = "") -> logging.Logger:
    """Return a child of the ``promptopt`` logger."""
    return logging.getLogger("promptopt" + (f".{name}" if name else ""))
