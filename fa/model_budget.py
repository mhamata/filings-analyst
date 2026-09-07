"""Per-answer provider budget enforced before every billable request."""
from __future__ import annotations

import threading
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Iterable

import tiktoken

_ENCODING = tiktoken.get_encoding("cl100k_base")


class ModelBudgetExceeded(RuntimeError):
    """The answer would exceed its pre-authorized provider envelope."""


@dataclass
class RequestModelBudget:
    max_input_tokens: int
    max_calls: int
    input_tokens: int = 0
    calls: int = 0
    unreported_calls: int = 0
    usage_bearing_calls: int = 0
    completed_usage_calls: int = 0
    failed_usage_calls: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def consume(self, texts: Iterable[str], *, usage_reported: bool) -> None:
        token_count = sum(len(_ENCODING.encode(text)) for text in texts)
        self.consume_tokens(token_count, usage_reported=usage_reported)

    def consume_tokens(self, token_count: int, *, usage_reported: bool) -> None:
        """Enforce the same envelope for an explicit conservative token count."""
        if isinstance(token_count, bool) or not isinstance(token_count, int) or token_count < 0:
            raise ModelBudgetExceeded("provider token reservation must be a nonnegative integer")
        with self._lock:
            next_calls = self.calls + 1
            next_input_tokens = self.input_tokens + token_count
            if next_calls > self.max_calls:
                raise ModelBudgetExceeded("provider call limit reached")
            if next_input_tokens > self.max_input_tokens:
                raise ModelBudgetExceeded("provider input-token limit reached")
            self.calls = next_calls
            self.input_tokens = next_input_tokens
            if usage_reported:
                self.usage_bearing_calls += 1
            else:
                self.unreported_calls += 1

    def mark_usage_complete(self) -> None:
        """Record one successful usage-bearing provider completion."""
        with self._lock:
            if self.completed_usage_calls < self.usage_bearing_calls:
                self.completed_usage_calls += 1

    def mark_usage_failed(self) -> None:
        """Retain conservative spend after an attempted provider call fails."""
        with self._lock:
            self.failed_usage_calls += 1

    @property
    def usage_complete(self) -> bool:
        """Whether every dispatched call can be settled from reported usage."""
        with self._lock:
            return (
                self.unreported_calls == 0
                and self.failed_usage_calls == 0
                and self.completed_usage_calls == self.usage_bearing_calls
            )


_CURRENT_BUDGET: ContextVar[RequestModelBudget | None] = ContextVar(
    "answer_model_budget", default=None
)


def set_budget(budget: RequestModelBudget | None) -> Token:
    return _CURRENT_BUDGET.set(budget)


def reset_budget(token: Token) -> None:
    _CURRENT_BUDGET.reset(token)


def current_budget() -> RequestModelBudget | None:
    return _CURRENT_BUDGET.get()


def provider_max_retries(configured_retries: int) -> int:
    """Disable opaque SDK retries inside a hard per-answer envelope.

    Watcher and ingestion calls outside an answer retain their configured
    retries. Answer requests are retried only by visible graph behavior, where
    every provider dispatch can be counted before it happens.
    """
    return 0 if current_budget() is not None else configured_retries


def consume_provider_request(
    texts: Iterable[str], *, usage_reported: bool = False
) -> None:
    budget = _CURRENT_BUDGET.get()
    if budget is not None:
        budget.consume(texts, usage_reported=usage_reported)


def mark_provider_usage_complete() -> None:
    budget = current_budget()
    if budget is not None:
        budget.mark_usage_complete()


def mark_provider_usage_failed() -> None:
    budget = current_budget()
    if budget is not None:
        budget.mark_usage_failed()
