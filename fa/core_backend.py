"""Choose the calculation core for this process with one environment variable.

``FA_CORE`` is read once, when this module is first imported:

* ``python`` (the default): the verified Python functions run, unchanged. The
  ``dispatch`` decorator returns each function itself, so this mode costs
  nothing per call.
* ``rust``: each dispatched function calls the Rust core (``fa_core_native``,
  built from ``rust/fa-core-py``). When Rust declines an input it does not
  represent exactly (``Unsupported``), the Python function answers instead and
  a fallback is counted.
* ``shadow``: both run and the Python result is returned. Any difference in
  value, type or exception class is logged once as ``fa_core_shadow_mismatch``
  and counted per function, so real traffic can prove the two agree before
  anyone relies on Rust.

Any other value, or ``rust``/``shadow`` without an importable ``fa_core_native``,
runs ``python`` after one warning; ``active_mode()`` reports the mode in force.

In shadow mode Rust runs first. Its binding copies the arguments into owned
Rust values and never writes to them, so it always sees the inputs before the
Python function could change them; Python then runs on the caller's objects.
A Rust panic is never a caller's problem: the Python result is used and the
failure is counted and logged.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
import dataclasses
import decimal
import functools
import hashlib
import json
import logging
import math
import os
import sys
import threading
from typing import Any

ENV_VAR = "FA_CORE"
MODES = ("python", "rust", "shadow")
NATIVE_MODULE = "fa_core_native"
MISMATCH_EVENT = "fa_core_shadow_mismatch"
RUST_FAILURE_EVENT = "fa_core_rust_failure"

log = logging.getLogger(__name__)


class RustUnsupported(Exception):
    """A Rust implementation declined an input; the Python function must answer.

    The native module raises its own ``fa_core_native.Unsupported``; this class
    lets a Python stand-in (tests) signal the same thing.
    """


# ------------------------------------------------------------------ mode --

def resolve_mode(raw: str | None, load_native: Callable[[], Any]) -> tuple[str, Any, list[str]]:
    """The mode a process runs in, its native module, and the warnings to log.

    ``raw`` is the ``FA_CORE`` value (None when unset). Case and surrounding
    spaces are ignored and an empty value means unset. ``load_native`` is only
    called for ``rust`` and ``shadow`` and returns the module or None.
    """
    requested = (raw or "").strip().lower() or "python"
    if requested not in MODES:
        return "python", None, [f"{ENV_VAR}={raw!r} is not one of python, rust, shadow; using python"]
    if requested == "python":
        return "python", None, []
    native = load_native()
    if native is None:
        return "python", None, [f"{ENV_VAR}={requested} but {NATIVE_MODULE} is not importable; using python"]
    return requested, native, []


def _import_native() -> Any:
    try:
        import fa_core_native
    except ImportError:
        return None
    # The Q4 derivation reproduces this interpreter's sum(): CPython 3.12 adds
    # an int met after a float without compensation, 3.13+ compensates it.
    fa_core_native.set_sum_semantics(tuple(sys.version_info[:2]))
    return fa_core_native


_MODE, _NATIVE, _STARTUP_WARNINGS = resolve_mode(os.environ.get(ENV_VAR), _import_native)
for _message in _STARTUP_WARNINGS:
    log.warning(_message)


def active_mode() -> str:
    """``python``, ``rust`` or ``shadow``: the mode this process really runs."""
    return _MODE


def native_module() -> Any:
    """The loaded ``fa_core_native`` module, or None in python mode."""
    return _NATIVE


# -------------------------------------------------------------- counters --

class Counters:
    """Per-function counters for one process, safe across threads.

    ``calls``: calls that reached a dispatched wrapper (rust or shadow mode).
    ``compared``: shadow calls where both results were compared.
    ``mismatches``: shadow comparisons that differed.
    ``fallbacks``: calls where Rust declined the input and Python answered.
    ``rust_failures``: calls where Rust panicked and Python answered.
    """

    KINDS = ("calls", "compared", "mismatches", "fallbacks", "rust_failures")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts = {kind: Counter() for kind in self.KINDS}

    def add(self, kind: str, function: str) -> None:
        with self._lock:
            self._counts[kind][function] += 1

    def get(self, kind: str) -> dict[str, int]:
        with self._lock:
            return dict(sorted(self._counts[kind].items()))

    def snapshot(self) -> dict[str, dict[str, int]]:
        with self._lock:
            return {kind: dict(sorted(counter.items())) for kind, counter in self._counts.items()}

    def reset(self) -> None:
        with self._lock:
            for counter in self._counts.values():
                counter.clear()


COUNTERS = Counters()


def mismatch_counts() -> dict[str, int]:
    """Shadow mismatches per dispatched function since start (or reset)."""
    return COUNTERS.get("mismatches")


def fallback_counts() -> dict[str, int]:
    """Calls Rust declined (``Unsupported``) and Python answered, per function."""
    return COUNTERS.get("fallbacks")


def rust_failure_counts() -> dict[str, int]:
    """Rust panics per function (Python answered each one)."""
    return COUNTERS.get("rust_failures")


def comparison_counts() -> dict[str, int]:
    """Shadow comparisons actually made per function."""
    return COUNTERS.get("compared")


def counts() -> dict[str, dict[str, int]]:
    """Every counter: calls, compared, mismatches, fallbacks, rust_failures."""
    return COUNTERS.snapshot()


def reset_counts() -> None:
    COUNTERS.reset()


# ------------------------------------------------------------ comparison --

_MISSING = object()
_REPR_LIMIT = 120


def _short(value: Any) -> str:
    try:
        text = repr(value)
    except Exception:  # a broken __repr__ must not hide the mismatch
        text = f"<{type(value).__name__}>"
    return text if len(text) <= _REPR_LIMIT else text[:_REPR_LIMIT - 3] + "..."


def first_difference(python_value: Any, rust_value: Any, path: str = "$") -> str | None:
    """Where two results first differ, or None when they are the same.

    Exact: types must match (tuple vs list, date vs str, bool vs int, Decimal
    vs float); floats compare by value with NaN equal to NaN and the sign of
    zero respected (``-0.0`` prints differently); Decimals compare by ``str``
    (exponent and sign included); dicts compare keys in order, then values;
    dataclasses compare field by field.
    """
    if type(python_value) is not type(rust_value):
        return (f"{path}: type {type(python_value).__name__} != {type(rust_value).__name__} "
                f"({_short(python_value)} vs {_short(rust_value)})")
    if isinstance(python_value, float):
        if math.isnan(python_value) and math.isnan(rust_value):
            return None
        if python_value == rust_value and math.copysign(1.0, python_value) == math.copysign(1.0, rust_value):
            return None
        return f"{path}: {python_value!r} != {rust_value!r}"
    if isinstance(python_value, decimal.Decimal):
        return None if str(python_value) == str(rust_value) else f"{path}: {python_value!s} != {rust_value!s}"
    if isinstance(python_value, dict):
        python_keys, rust_keys = list(python_value), list(rust_value)
        if python_keys != rust_keys:
            return f"{path}: keys {_short(python_keys)} != {_short(rust_keys)}"
        for key in python_keys:
            difference = first_difference(python_value[key], rust_value[key], f"{path}[{key!r}]")
            if difference:
                return difference
        return None
    if isinstance(python_value, (list, tuple)):
        if len(python_value) != len(rust_value):
            return f"{path}: length {len(python_value)} != {len(rust_value)}"
        for index, (left, right) in enumerate(zip(python_value, rust_value)):
            difference = first_difference(left, right, f"{path}[{index}]")
            if difference:
                return difference
        return None
    if dataclasses.is_dataclass(python_value) and not isinstance(python_value, type):
        for field in dataclasses.fields(python_value):
            difference = first_difference(getattr(python_value, field.name), getattr(rust_value, field.name),
                                          f"{path}.{field.name}")
            if difference:
                return difference
        return None
    try:
        same = python_value == rust_value
    except Exception:
        same = False
    return None if same is True else f"{path}: {_short(python_value)} != {_short(rust_value)}"


def args_digest(args: tuple, kwargs: dict) -> str:
    """A short, stable fingerprint of a call's arguments (no values are logged)."""
    try:
        text = repr((args, sorted(kwargs.items())))
    except Exception:
        text = f"<unrepresentable: {len(args)} positional, {sorted(kwargs)}>"
    return hashlib.sha256(text.encode("utf-8", "backslashreplace")).hexdigest()[:12]


def _is_rust_panic(error: BaseException) -> bool:
    # PyO3 raises pyo3_runtime.PanicException, a BaseException subclass.
    return type(error).__name__ == "PanicException"


def _unsupported_types() -> tuple[type[BaseException], ...]:
    native_class = getattr(_NATIVE, "Unsupported", None)
    return (RustUnsupported,) + ((native_class,) if isinstance(native_class, type) else ())


def _report_rust_failure(name: str, error: BaseException, counters: Counters) -> None:
    counters.add("rust_failures", name)
    payload = {"event": RUST_FAILURE_EVENT, "function": name, "error": _short(error)}
    log.error("%s %s", RUST_FAILURE_EVENT, json.dumps(payload, sort_keys=True), extra={"fa_core": payload})


def _report_mismatch(name: str, path: str, args: tuple, kwargs: dict, counters: Counters) -> None:
    counters.add("mismatches", name)
    payload = {"event": MISMATCH_EVENT, "function": name, "args_digest": args_digest(args, kwargs), "path": path}
    log.warning("%s %s", MISMATCH_EVENT, json.dumps(payload, sort_keys=True), extra={"fa_core": payload})


# -------------------------------------------------------------- dispatch --

def bind(name: str, python_impl: Callable, rust_impl: Callable | None, mode: str, *,
         counters: Counters | None = None) -> Callable:
    """The callable that serves ``name`` in ``mode``.

    ``python`` mode (or no Rust implementation) returns ``python_impl`` itself.
    ``counters`` defaults to the process counters; tests pass their own.
    """
    if mode == "python" or rust_impl is None:
        return python_impl
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    tally = counters if counters is not None else COUNTERS
    declined = _unsupported_types()

    if mode == "rust":
        @functools.wraps(python_impl)
        def rust_first(*args, **kwargs):
            tally.add("calls", name)
            try:
                return rust_impl(*args, **kwargs)
            except declined:
                tally.add("fallbacks", name)
            except BaseException as error:
                if not _is_rust_panic(error):
                    raise
                _report_rust_failure(name, error, tally)
            return python_impl(*args, **kwargs)

        rust_first.__fa_core__ = (name, mode)
        return rust_first

    @functools.wraps(python_impl)
    def shadow(*args, **kwargs):
        tally.add("calls", name)
        # Rust first: it copies the arguments and never writes to them, so it
        # sees them before the Python function could mutate them.
        rust_value: Any = _MISSING
        rust_error: BaseException | None = None
        try:
            rust_value = rust_impl(*args, **kwargs)
        except declined:
            tally.add("fallbacks", name)
            return python_impl(*args, **kwargs)
        except Exception as error:
            rust_error = error
        except BaseException as error:
            if not _is_rust_panic(error):
                raise
            _report_rust_failure(name, error, tally)
            return python_impl(*args, **kwargs)
        try:
            result = python_impl(*args, **kwargs)
        except Exception as python_error:
            tally.add("compared", name)
            if rust_error is None:
                _report_mismatch(name, f"$: python raised {type(python_error).__name__}; "
                                       f"rust returned {type(rust_value).__name__}", args, kwargs, tally)
            elif type(rust_error) is not type(python_error):
                _report_mismatch(name, f"$: python raised {type(python_error).__name__}; "
                                       f"rust raised {type(rust_error).__name__}", args, kwargs, tally)
            raise
        tally.add("compared", name)
        if rust_error is not None:
            _report_mismatch(name, f"$: python returned {type(result).__name__}; "
                                   f"rust raised {type(rust_error).__name__}", args, kwargs, tally)
        else:
            path = first_difference(result, rust_value)
            if path is not None:
                _report_mismatch(name, path, args, kwargs, tally)
        return result

    shadow.__fa_core__ = (name, mode)
    return shadow


#: Dispatched functions whose Rust binding is present: name -> (python, served).
REGISTRY: dict[str, tuple[Callable, Callable]] = {}
#: Dispatched names with no Rust binding yet (Python serves them in every mode).
UNBOUND: set[str] = set()


def _native_impl(spec: str | Callable) -> Callable | None:
    if callable(spec):
        return spec
    return getattr(_NATIVE, spec, None)


def dispatch(name: str, rust_impl: str | Callable | None = None) -> Callable[[Callable], Callable]:
    """Let ``FA_CORE`` route a verified Python function to the Rust core.

    ``name`` labels counters and logs (``"fiscal.fiscal_label"``). ``rust_impl``
    is the ``fa_core_native`` attribute (default: the text after the last dot
    of ``name``) or a callable. In python mode the function is returned as is.
    A function the native module does not bind yet stays Python in every mode.
    """
    def decorate(python_impl: Callable) -> Callable:
        if _MODE == "python":
            return python_impl
        native = _native_impl(rust_impl if rust_impl is not None else name.rsplit(".", 1)[-1])
        if native is None:
            UNBOUND.add(name)
            return python_impl
        served = bind(name, python_impl, native, _MODE)
        REGISTRY[name] = (python_impl, served)
        return served

    return decorate
