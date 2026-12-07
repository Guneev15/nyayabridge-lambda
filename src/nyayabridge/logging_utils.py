"""Structured CloudWatch JSON logging with automatic secret/cookie/token redaction."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

_REDACT_PATTERNS = [
    re.compile(r"(Authorization[\"']?\s*[:=]\s*[\"']?(?:Bearer\s+)?)[^\s\"',;]+", re.IGNORECASE),
    re.compile(r"((?:Cookie|Set-Cookie)[\"']?\s*[:=]\s*)[^\r\n\"']+", re.IGNORECASE),
    re.compile(
        r"((?:password|otp|csrf|xsrf|secret|token|api_key|dsc_pin)[\"']?\s*[:=]\s*[\"']?)[^\"'\s,&}]+",
        re.IGNORECASE,
    ),
]
_SENSITIVE_KEYS = {
    "authorization",
    "cookie",
    "set-cookie",
    "password",
    "otp",
    "csrf_token",
    "x-csrf-token",
    "secret",
    "token",
    "bearer_token",
    "cookies",
    "dsc_pin",
    "hmac_secret",
}


def redact_value(value: Any) -> Any:
    """Recursively scrub sensitive fields from dicts, lists, and strings before logging."""
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if str(k).lower() in _SENSITIVE_KEYS else redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_value(v) for v in value]
    if isinstance(value, str):
        out = value
        for pat in _REDACT_PATTERNS:
            out = pat.sub(r"\1[REDACTED]", out)
        return out
    return value


class CloudWatchJsonFormatter(logging.Formatter):
    """Formats log records as single-line CloudWatch-ready JSON with strict secret scrubbing."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_value(record.getMessage()),
        }
        extra_fields = getattr(record, "structured", None)
        if isinstance(extra_fields, dict):
            payload["context"] = redact_value(extra_fields)
        if record.exc_info:
            payload["exception"] = redact_value(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def get_logger(name: str) -> logging.Logger:
    """Return a logger configured with `CloudWatchJsonFormatter`."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(CloudWatchJsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger
