"""Keep bring-your-own keys, recovery keys and invitation codes out of every log line.

A visitor's OpenAI key arrives in the ``X-OpenAI-Key`` header, is used for
that request and forgotten. Nothing should log it, but a stray exception
message, a traceback or a debug line could; so the log record factory
rewrites anything that looks like an OpenAI key before any handler sees
it, and the formatter's output (which is where a traceback's text first
exists) is rewritten once more. Installing at the factory and the base
formatter covers uvicorn's access and error loggers too.
"""
from __future__ import annotations

import logging
import re

KEY_RE = re.compile(r"sk-[A-Za-z0-9_\-]{6,}")
REPLACEMENT = "sk-***"
# Research-account recovery keys (fa1_ + base32) and signed owner cookie
# values (<owner uuid>.<generation>.<hmac>) are credentials too.
RECOVERY_KEY_RE = re.compile(r"fa1_[A-Za-z2-7]{8,}")
RECOVERY_KEY_REPLACEMENT = "fa1_***"
# Team-space invitation codes (fai1_ + base32, PHASE-9-SPEC D9.2) admit their holder to a space.
INVITE_CODE_RE = re.compile(r"fai1_[A-Za-z2-7]{8,}")
INVITE_CODE_REPLACEMENT = "fai1_***"
OWNER_COOKIE_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\.\d{1,9}\.[0-9a-f]{64}")
OWNER_COOKIE_REPLACEMENT = "fa_owner-***"
_installed = False


def redact(text: str) -> str:
    text = KEY_RE.sub(REPLACEMENT, text)
    text = INVITE_CODE_RE.sub(INVITE_CODE_REPLACEMENT, text)
    text = RECOVERY_KEY_RE.sub(RECOVERY_KEY_REPLACEMENT, text)
    return OWNER_COOKIE_RE.sub(OWNER_COOKIE_REPLACEMENT, text)


def _redact_value(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: _redact_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_redact_value(v) for v in value)
    return value


def install() -> None:
    """Wrap the log record factory and the base formatter once per process."""
    global _installed
    if _installed:
        return
    previous = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        record = previous(*args, **kwargs)
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if record.args:
            record.args = _redact_value(record.args)
        return record

    logging.setLogRecordFactory(factory)

    original_format = logging.Formatter.format

    def format_redacted(self: logging.Formatter, record: logging.LogRecord) -> str:
        # Tracebacks, stack info and reprs of arbitrary objects only become
        # text here; the factory could not see them.
        return redact(original_format(self, record))

    logging.Formatter.format = format_redacted  # type: ignore[method-assign]
    _installed = True
