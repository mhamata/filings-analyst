"""Keep bring-your-own keys out of every log line.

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
_installed = False


def redact(text: str) -> str:
    return KEY_RE.sub(REPLACEMENT, text)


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
