"""Bounded, shared statement reads for the metric workbench.

One request may assess the selected issuer and twenty peers. A request deadline
ends its wait, not the underlying read: keeping that read registered prevents a
retry from creating another database job. No market/model work happens here.
"""
from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import math
import re
import threading
import time
from typing import Callable

from api import runtime
from api.financial_schemas import FinancialsOut
from api.schemas import TICKER_PATTERN
from api.services import financials
from fa import db, facts

MAX_WORKERS = 3
MAX_PENDING = 6
MAX_TICKERS = 21
MAX_TIMEOUT_SECONDS = 12.0
CACHE_MAXSIZE = 64
CACHE_TTL_SECONDS = 60.0

_DEADLINE = "Statements were not assessed within this request's time limit. Retry to continue."
_CHANGED = "The data mode or filing source changed during this read. Retry in the current mode."
_UNAVAILABLE = "Verified financial statements are unavailable for this company."
_RUNTIME_UNAVAILABLE = "The current financial statement source is unavailable."


@dataclass(frozen=True)
class SnapshotResult:
    data: FinancialsOut | None
    retrieved_at: datetime | None
    reason: str | None
    retryable: bool


@dataclass(frozen=True)
class _Identity:
    requested: runtime.AppMode
    effective: runtime.AppMode
    source: str

    @property
    def configuration(self) -> tuple[runtime.AppMode, str]:
        return self.requested, self.source


@dataclass(frozen=True)
class _Readiness:
    identity: _Identity | None
    reason: str | None = None
    retryable: bool = False


_executor = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="metric-statements")
_condition = threading.Condition(threading.RLock())
_pending: dict[tuple, Future] = {}
_cache: OrderedDict[tuple, tuple[float, SnapshotResult]] = OrderedDict()
_cache_timer = time.monotonic
_observed_readiness: _Readiness | None = None


def clear_cache() -> None:
    """Discard reusable results without forgetting any outstanding reads."""
    with _condition:
        _cache.clear()


def _configuration() -> tuple[runtime.AppMode, str]:
    # Use the frozen configuration that db.connect actually consumes, never an
    # independently read environment DSN. Credentials never enter cache keys.
    source = hashlib.sha256(db.settings.database_url.encode("utf-8")).hexdigest()
    return runtime.configured_mode(), source


def _configuration_matches(expected: tuple[runtime.AppMode, str]) -> bool:
    try:
        return _configuration() == expected
    except Exception:
        return False


def _readiness(expected: tuple[runtime.AppMode, str]) -> _Readiness:
    global _observed_readiness
    result = _resolve_readiness(expected)
    with _condition:
        if _configuration_matches(expected):
            _observed_readiness = result
    return result


def _resolve_readiness(expected: tuple[runtime.AppMode, str]) -> _Readiness:
    if not _configuration_matches(expected):
        return _Readiness(None, _CHANGED, True)
    try:
        status = runtime.runtime_status()
        if not _configuration_matches(expected) or status.requested_mode is not expected[0]:
            return _Readiness(None, _CHANGED, True)
        synthetic = status.effective_mode is runtime.AppMode.DEMO
        if (status.effective_mode not in (runtime.AppMode.DEMO, runtime.AppMode.LIVE)
                or status.is_synthetic is not synthetic
                or (not synthetic and not status.live_ready)
                or status.availability is runtime.Availability.UNAVAILABLE):
            return _Readiness(None, _RUNTIME_UNAVAILABLE)
        return _Readiness(_Identity(expected[0], status.effective_mode, expected[1]))
    except Exception:
        return _Readiness(None, _RUNTIME_UNAVAILABLE)


def _unavailable(reason: str = _UNAVAILABLE, *, retryable: bool = False) -> SnapshotResult:
    return SnapshotResult(None, None, reason, retryable)


def _load(ticker: str, identity: _Identity) -> SnapshotResult:
    before = _readiness(identity.configuration)
    if before.identity != identity:
        return _unavailable(before.reason or _CHANGED, retryable=before.retryable or before.identity is not None)
    try:
        raw = financials.statement_snapshot(ticker)
        # model_copy can bypass Pydantic validation. Revalidate before accepting
        # a snapshot into a shared cache, then check its issuer/mode boundary.
        if not isinstance(raw, FinancialsOut) or isinstance(raw.cik, bool):
            return _unavailable()
        data = FinancialsOut.model_validate(raw.model_dump())
        if (data.ticker != ticker or data.cik is None or data.cik <= 0
                or data.availability is not runtime.Availability.HEALTHY
                or data.is_synthetic is not (identity.effective is runtime.AppMode.DEMO)
                or not data.statements
                or any(table.cik != data.cik for table in data.statements)):
            return _unavailable()
        after = _readiness(identity.configuration)
        if after.identity != identity:
            return _unavailable(after.reason or _CHANGED, retryable=after.retryable or after.identity is not None)
        return SnapshotResult(data, datetime.now(timezone.utc), None, False)
    except Exception:
        # Lookup, DB and malformed-source errors are not admission failures.
        # Never copy a driver exception or connection string into the response.
        return _unavailable()


def _prune_cache() -> None:
    now = _cache_timer()
    for key in [key for key, (expires, _) in _cache.items() if expires <= now]:
        _cache.pop(key, None)


def _completed(key: tuple, future: Future) -> None:
    with _condition:
        try:
            value = future.result()
            if (key[0] == "snapshot" and isinstance(value, SnapshotResult) and value.data is not None
                    and _configuration_matches((key[2], key[4]))
                    and _observed_readiness is not None
                    and _observed_readiness.identity == _Identity(key[2], key[3], key[4])):
                _prune_cache()
                _cache[key] = (_cache_timer() + CACHE_TTL_SECONDS, deepcopy(value))
                _cache.move_to_end(key)
                while len(_cache) > CACHE_MAXSIZE:
                    _cache.popitem(last=False)
        except Exception:
            # Cancellation or a malformed worker result must free admission
            # without the executor logging driver/source exception details.
            pass
        finally:
            # A cancelled/failed worker also releases its admission exactly
            # once. RLock permits callbacks from immediately completed fakes.
            if _pending.get(key) is future:
                _pending.pop(key, None)
            _condition.notify_all()


def _submit(key: tuple, work: Callable[[], object]) -> Future | None:
    """Caller holds the condition; cap includes readiness and queued jobs."""
    if key in _pending:
        return _pending[key]
    if len(_pending) >= MAX_PENDING:
        return None
    try:
        future = _executor.submit(work)
    except RuntimeError:
        return None
    _pending[key] = future
    future.add_done_callback(lambda completed: _completed(key, completed))
    return future


def _bounded_readiness(configuration: tuple[runtime.AppMode, str], deadline: float) -> _Readiness:
    # A cold runtime cache may itself query the DB. It shares the same worker
    # and pending limits rather than blocking the caller before its deadline.
    key = ("runtime", *configuration)
    with _condition:
        future = None
        while time.monotonic() < deadline:
            future = future or _submit(key, lambda: _readiness(configuration))
            if future is not None and future.done():
                try:
                    return future.result()
                except Exception:
                    return _Readiness(None, _RUNTIME_UNAVAILABLE)
            _condition.wait(max(0, deadline - time.monotonic()))
    return _Readiness(None, _DEADLINE, True)


def _validated_tickers(tickers: list[str]) -> list[str]:
    if not isinstance(tickers, list) or len(tickers) > MAX_TICKERS:
        raise ValueError("A statement batch accepts at most 21 tickers.")
    normalized = []
    for ticker in tickers:
        if not isinstance(ticker, str):
            raise ValueError("Each statement ticker must be a valid symbol.")
        symbol = facts.normalize_ticker(ticker)
        if not 1 <= len(symbol) <= 12 or re.fullmatch(TICKER_PATTERN, symbol) is None:
            raise ValueError("Each statement ticker must be a valid symbol.")
        if symbol not in normalized:
            normalized.append(symbol)
    return normalized


def _changed_runtime(identity: _Identity) -> SnapshotResult | None:
    """Invalidate the whole batch if any worker observed a changed boundary."""
    if not _configuration_matches(identity.configuration):
        return _unavailable(_CHANGED, retryable=True)
    current = _observed_readiness
    if current is None:
        return _unavailable(_RUNTIME_UNAVAILABLE)
    if current.identity == identity:
        return None
    if current.identity is None:
        return _unavailable(current.reason or _RUNTIME_UNAVAILABLE, retryable=current.retryable)
    return _unavailable(_CHANGED, retryable=True)


def load_snapshots(tickers: list[str], *, timeout_seconds: float = 12) -> dict[str, SnapshotResult]:
    """Read one selected issuer plus up to 20 peers within one shared deadline.

    Results preserve normalized input order. A retryable result means this
    request did not finish assessing the company; it does not imply missing
    filings. Returned statement graphs belong exclusively to their caller.
    """
    if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds) or not 0 <= timeout_seconds <= MAX_TIMEOUT_SECONDS):
        raise ValueError("The statement deadline must be between 0 and 12 seconds.")
    deadline = time.monotonic() + timeout_seconds
    symbols = _validated_tickers(tickers)
    if not symbols:
        return {}
    try:
        configuration = _configuration()
    except Exception:
        return {symbol: _unavailable(_RUNTIME_UNAVAILABLE) for symbol in symbols}
    readiness = _bounded_readiness(configuration, deadline)
    identity = readiness.identity
    if identity is None:
        return {symbol: _unavailable(readiness.reason or _RUNTIME_UNAVAILABLE, retryable=readiness.retryable)
                for symbol in symbols}
    results: dict[str, SnapshotResult] = {}
    waiting: dict[str, Future] = {}
    with _condition:
        while True:
            changed = _changed_runtime(identity)
            if changed is not None:
                return {symbol: changed for symbol in symbols}
            _prune_cache()
            for symbol in symbols:
                if symbol in results:
                    continue
                future = waiting.get(symbol)
                if future is not None:
                    if future.done():
                        try:
                            results[symbol] = future.result()
                        except Exception:
                            results[symbol] = _unavailable()
                    continue
                key = ("snapshot", symbol, identity.requested, identity.effective, identity.source)
                if key in _cache:
                    results[symbol] = _cache[key][1]
                    _cache.move_to_end(key)
                elif time.monotonic() < deadline:
                    future = _submit(key, lambda symbol=symbol: _load(symbol, identity))
                    if future is not None:
                        waiting[symbol] = future
            if len(results) == len(symbols) or time.monotonic() >= deadline:
                break
            if any(future.done() and symbol not in results for symbol, future in waiting.items()):
                continue
            _condition.wait(max(0, deadline - time.monotonic()))
    changed = _changed_runtime(identity)
    if changed is not None:
        return {symbol: changed for symbol in symbols}
    return {symbol: deepcopy(results.get(symbol, _unavailable(_DEADLINE, retryable=True))) for symbol in symbols}
