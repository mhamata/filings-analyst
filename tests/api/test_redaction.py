"""Captured logs never contain a bring-your-own key."""
from __future__ import annotations

import logging

from api import redaction


def test_keys_in_messages_and_args_are_masked(caplog):
    redaction.install()
    logger = logging.getLogger("uvicorn.error")
    with caplog.at_level(logging.INFO):
        logger.info("header X-OpenAI-Key: sk-proj-abcdefghijklmnop rejected")
        logger.info("validating %s for %s", "sk-abcdefgh12345678", {"key": "sk-live-zzzzzzzzzz"})
        logger.error("plain message without a key")
    text = caplog.text
    assert "sk-proj-abcdefghijklmnop" not in text
    assert "sk-abcdefgh12345678" not in text
    assert "sk-live-zzzzzzzzzz" not in text
    assert text.count("sk-***") == 3
    assert "plain message without a key" in text


def test_install_is_idempotent_and_leaves_ordinary_records_alone(caplog):
    before = logging.getLogRecordFactory()
    redaction.install()
    redaction.install()
    assert logging.getLogRecordFactory() is before  # already installed by the first test or app import
    with caplog.at_level(logging.INFO):
        logging.getLogger("tests").info("skill %d", 3)
    assert "skill 3" in caplog.text
