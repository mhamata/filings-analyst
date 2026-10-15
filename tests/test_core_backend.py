"""FA_CORE switches the calculation core per process; shadow mode proves parity.

The mode logic and the shadow comparison are tested with Python stand-ins for
the Rust functions, so they run in every FA_CORE mode. The binding tests call
the real ``fa_core_native`` module and are skipped when it is not installed.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime
from decimal import Decimal
import copy
import enum
import importlib.util
import inspect
import json
import logging
import math
from pathlib import Path
import subprocess
import sys

import pytest

from fa import analytics, core_backend, facts, fiscal, valuation
from api.services import financial_values
from fa.core_backend import Counters, RustUnsupported, bind, first_difference, resolve_mode

ROOT = Path(__file__).resolve().parents[1]

try:
    import fa_core_native as native
except ImportError:  # the extension is optional; python mode needs nothing
    native = None

needs_native = pytest.mark.skipif(native is None, reason="fa_core_native is not installed")

# Every dispatched function: (name, module, attribute).
DISPATCHED = [
    ("fiscal.fiscal_year_end_month", fiscal, "fiscal_year_end_month"),
    ("fiscal.nominal_year_month", fiscal, "nominal_year_month"),
    ("fiscal.fiscal_label", fiscal, "fiscal_label"),
    ("fiscal.in_fiscal_quarter", fiscal, "in_fiscal_quarter"),
    ("fiscal.in_fiscal_year", fiscal, "in_fiscal_year"),
    ("fiscal.label_is_calendar", fiscal, "label_is_calendar"),
    ("fiscal.fiscal_year_bounds", fiscal, "fiscal_year_bounds"),
    ("analytics.parse_label", analytics, "parse_label"),
    ("analytics.year_ago_label", analytics, "year_ago_label"),
    ("analytics.prior_quarter_label", analytics, "prior_quarter_label"),
    ("analytics.recompute", analytics, "recompute"),
    ("analytics.trailing_window", analytics, "trailing_window"),
    ("financial_values.trailing_year_start", financial_values, "trailing_year_start"),
    ("facts.pick_canonical", facts, "pick_canonical"),
    ("facts.derive_q4", facts, "derive_q4"),
    ("valuation.ev_to_ebitda", valuation, "ev_to_ebitda"),
    ("analytics.analyze", analytics, "analyze"),
    ("analytics.ttm_facts", analytics, "ttm_facts_state"),
]


def _never_called():
    raise AssertionError("the native module must not be loaded for this mode")


# ------------------------------------------------------------ mode parsing --

@pytest.mark.parametrize("raw", [None, "", "  ", "python", "PYTHON", " python "])
def test_unset_empty_or_python_runs_python_without_loading_rust(raw):
    assert resolve_mode(raw, _never_called) == ("python", None, [])


@pytest.mark.parametrize("raw, mode", [("rust", "rust"), ("shadow", "shadow"), (" Shadow ", "shadow"), ("RUST", "rust")])
def test_rust_and_shadow_load_the_native_module(raw, mode):
    module = object()
    assert resolve_mode(raw, lambda: module) == (mode, module, [])


@pytest.mark.parametrize("raw", ["rusty", "both", "1", "true"])
def test_an_unknown_value_runs_python_with_one_warning(raw):
    mode, module, warnings = resolve_mode(raw, _never_called)
    assert (mode, module, len(warnings)) == ("python", None, 1)
    assert repr(raw) in warnings[0]


@pytest.mark.parametrize("raw", ["rust", "shadow"])
def test_a_missing_native_module_runs_python_with_one_warning(raw):
    mode, module, warnings = resolve_mode(raw, lambda: None)
    assert (mode, module, len(warnings)) == ("python", None, 1)
    assert "fa_core_native is not importable" in warnings[0]


def _subprocess_mode(env_value: str, hide_native: bool = False) -> tuple[str, list[str]]:
    hide = "import sys; sys.modules['fa_core_native'] = None\n" if hide_native else ""
    code = hide + "import logging; logging.basicConfig(level=logging.WARNING, format='%(message)s')\n" \
                  "from fa import core_backend; print(core_backend.active_mode())"
    completed = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                               env={"FA_CORE": env_value, "PATH": "/usr/bin:/bin"}, timeout=60, check=True)
    return completed.stdout.strip(), [line for line in completed.stderr.splitlines() if line.strip()]


def test_a_process_with_an_unknown_value_reports_python_after_one_warning():
    mode, warnings = _subprocess_mode("fortran")
    assert mode == "python"
    assert warnings == ["FA_CORE='fortran' is not one of python, rust, shadow; using python"]


def test_a_process_without_the_extension_reports_python_after_one_warning():
    mode, warnings = _subprocess_mode("shadow", hide_native=True)
    assert mode == "python"
    assert warnings == ["FA_CORE=shadow but fa_core_native is not importable; using python"]


@needs_native
def test_a_process_with_the_extension_reports_the_requested_mode_silently():
    assert _subprocess_mode("rust") == ("rust", [])


# ------------------------------------------------------- python-mode cost --

def test_python_mode_binding_is_the_function_itself():
    def python_impl(value):
        return value

    assert bind("demo", python_impl, lambda value: value, "python") is python_impl


def test_the_decorator_returns_the_function_itself_in_python_mode(monkeypatch):
    monkeypatch.setattr(core_backend, "_MODE", "python")

    def python_impl(value):
        return value

    assert core_backend.dispatch("demo.python_impl", lambda value: value)(python_impl) is python_impl


@pytest.mark.skipif(core_backend.active_mode() != "python", reason="checks the python-mode process")
@pytest.mark.parametrize("name, module, attribute", DISPATCHED)
def test_python_mode_leaves_every_dispatched_function_unwrapped(name, module, attribute):
    function = getattr(module, attribute)
    assert not hasattr(function, "__wrapped__") and not hasattr(function, "__fa_core__")


@pytest.mark.skipif(core_backend.active_mode() == "python", reason="checks a rust or shadow process")
@pytest.mark.parametrize("name, module, attribute", DISPATCHED)
def test_rust_and_shadow_mode_serve_every_bound_function(name, module, attribute):
    function = getattr(module, attribute)
    assert function.__fa_core__ == (name, core_backend.active_mode())
    assert core_backend.REGISTRY[name] == (function.__wrapped__, function)


def test_every_dispatched_function_has_a_rust_binding():
    assert core_backend.UNBOUND == set()


# ---------------------------------------------------------- shadow and rust --

def _shadow(python_impl, rust_impl):
    counters = Counters()
    return bind("demo.fn", python_impl, rust_impl, "shadow", counters=counters), counters


def test_shadow_returns_python_and_counts_one_comparison_when_both_agree():
    served, counters = _shadow(lambda x: x * 2, lambda x: x * 2)
    assert served(21) == 42
    assert counters.snapshot() == {"calls": {"demo.fn": 1}, "compared": {"demo.fn": 1}, "mismatches": {},
                                   "fallbacks": {}, "rust_failures": {}}


def test_shadow_logs_one_structured_warning_and_counts_a_mismatch(caplog):
    served, counters = _shadow(lambda rows: {"rows": [1, 2.5]}, lambda rows: {"rows": [1, 2.25]})
    with caplog.at_level(logging.WARNING, logger="fa.core_backend"):
        assert served(["input"]) == {"rows": [1, 2.5]}
    assert counters.get("mismatches") == {"demo.fn": 1}
    (record,) = caplog.records
    payload = json.loads(record.getMessage().split(" ", 1)[1])
    assert record.getMessage().startswith("fa_core_shadow_mismatch ")
    assert payload == record.fa_core
    assert payload["event"] == "fa_core_shadow_mismatch" and payload["function"] == "demo.fn"
    assert payload["path"] == "$['rows'][1]: 2.5 != 2.25"
    assert len(payload["args_digest"]) == 12 and int(payload["args_digest"], 16) >= 0


def test_the_argument_digest_is_stable_and_short():
    assert core_backend.args_digest((1, "a"), {"k": 2}) == core_backend.args_digest((1, "a"), {"k": 2})
    assert core_backend.args_digest((1,), {}) != core_backend.args_digest((2,), {})


@pytest.mark.parametrize("python_value, rust_value, path", [
    ((1, 2), [1, 2], "$: type tuple != list"),
    (date(2025, 9, 27), "2025-09-27", "$: type date != str"),
    (Decimal("1.5"), 1.5, "$: type Decimal != float"),
    (True, 1, "$: type bool != int"),
    (1, 1.0, "$: type int != float"),
    (0.0, -0.0, "$: 0.0 != -0.0"),
    (Decimal("1.50"), Decimal("1.5"), "$: 1.50 != 1.5"),
    ({"a": 1, "b": 2}, {"b": 2, "a": 1}, "$: keys ['a', 'b'] != ['b', 'a']"),
    ([1, (2, 3)], [1, (2, 4)], "$[1][1]: 3 != 4"),
    (None, 0, "$: type NoneType != int"),
])
def test_shadow_comparison_is_exact_about_types_and_values(python_value, rust_value, path):
    assert first_difference(python_value, rust_value).startswith(path)
    served, counters = _shadow(lambda: python_value, lambda: rust_value)
    assert served() is python_value
    assert counters.get("mismatches") == {"demo.fn": 1}


@pytest.mark.parametrize("value", [float("nan"), [float("nan")], {"x": (Decimal("NaN"),)}, Decimal("-0.00"),
                                   date(2025, 1, 1), ("Q3 2026", None)])
def test_equal_values_including_nan_are_not_mismatches(value):
    assert first_difference(value, copy.deepcopy(value)) is None


def test_dataclass_results_are_compared_field_by_field():
    left = analytics.Analysis(derived=[{"v": 1.0}], notes=[], movers=[], headline=[], series={})
    right = analytics.Analysis(derived=[{"v": 1.0}], notes=[], movers=["x"], headline=[], series={})
    assert first_difference(left, copy.deepcopy(left)) is None
    assert first_difference(left, right) == "$.movers: length 0 != 1"


def _raise(error):
    def raises(*_args, **_kwargs):
        raise error
    return raises


def test_matching_exception_classes_raise_pythons_exception_without_a_mismatch():
    python_error = ValueError("python")
    served, counters = _shadow(_raise(python_error), _raise(ValueError("rust")))
    with pytest.raises(ValueError) as raised:
        served()
    assert raised.value is python_error
    assert counters.get("compared") == {"demo.fn": 1} and counters.get("mismatches") == {}


@pytest.mark.parametrize("rust_impl, path", [
    (_raise(KeyError("rust")), "$: python raised ValueError; rust raised KeyError"),
    (_raise(calendar.IllegalMonthError(13)), "$: python raised ValueError; rust raised IllegalMonthError"),
    (lambda: 1.0, "$: python raised ValueError; rust returned float"),
])
def test_a_different_exception_class_or_a_value_is_a_mismatch(rust_impl, path, caplog):
    served, counters = _shadow(_raise(ValueError("python")), rust_impl)
    with caplog.at_level(logging.WARNING, logger="fa.core_backend"), pytest.raises(ValueError):
        served()
    assert counters.get("mismatches") == {"demo.fn": 1}
    assert caplog.records[0].fa_core["path"] == path


def test_python_returning_while_rust_raises_is_a_mismatch_and_python_wins(caplog):
    served, counters = _shadow(lambda: 7, _raise(TypeError("rust")))
    with caplog.at_level(logging.WARNING, logger="fa.core_backend"):
        assert served() == 7
    assert caplog.records[0].fa_core["path"] == "$: python returned int; rust raised TypeError"


def test_an_unsupported_input_falls_back_to_python_and_is_counted_separately():
    served, counters = _shadow(lambda x: x + 1, _raise(RustUnsupported("Decimal beyond range")))
    assert served(1) == 2
    assert (counters.get("fallbacks"), counters.get("compared"), counters.get("mismatches")) == ({"demo.fn": 1}, {}, {})


def test_rust_mode_returns_rusts_result_without_running_python():
    counters = Counters()
    served = bind("demo.fn", _raise(AssertionError("python must not run")), lambda x: ("rust", x), "rust",
                  counters=counters)
    assert served(3) == ("rust", 3)
    assert counters.get("calls") == {"demo.fn": 1} and counters.get("fallbacks") == {}


def test_rust_mode_lets_python_answer_an_unsupported_input():
    counters = Counters()
    served = bind("demo.fn", lambda x: ("python", x), _raise(RustUnsupported("no")), "rust", counters=counters)
    assert served(3) == ("python", 3)
    assert counters.get("fallbacks") == {"demo.fn": 1}


def test_rust_mode_raises_rusts_python_class_errors_to_the_caller():
    served = bind("demo.fn", lambda: None, _raise(ZeroDivisionError("rust")), "rust", counters=Counters())
    with pytest.raises(ZeroDivisionError):
        served()


class PanicException(BaseException):
    """Stands in for pyo3_runtime.PanicException, raised when Rust panics."""


@pytest.mark.parametrize("mode", ["rust", "shadow"])
def test_a_rust_panic_is_logged_counted_and_answered_by_python(mode, caplog):
    counters = Counters()
    served = bind("demo.fn", lambda: "python", _raise(PanicException("index out of bounds")), mode, counters=counters)
    with caplog.at_level(logging.ERROR, logger="fa.core_backend"):
        assert served() == "python"
    assert counters.get("rust_failures") == {"demo.fn": 1}
    assert caplog.records[0].fa_core["event"] == "fa_core_rust_failure"


@pytest.mark.parametrize("mode", ["rust", "shadow"])
def test_an_interrupt_inside_rust_is_never_swallowed(mode):
    served = bind("demo.fn", lambda: "python", _raise(KeyboardInterrupt()), mode, counters=Counters())
    with pytest.raises(KeyboardInterrupt):
        served()


def test_shadow_gives_rust_the_arguments_before_python_mutates_them():
    seen = []

    def python_impl(rows):
        rows.sort(reverse=True)          # mutates its input, as list.sort does
        rows.append(0)
        return rows[0]

    def rust_impl(rows):
        seen.append(list(rows))
        return max(rows)

    rows = [1, 3, 2]
    served, counters = _shadow(python_impl, rust_impl)
    assert served(rows) == 3
    assert seen == [[1, 3, 2]] and rows == [3, 2, 1, 0]
    assert counters.get("mismatches") == {}


def test_reset_clears_every_counter():
    counters = Counters()
    counters.add("mismatches", "f")
    counters.reset()
    assert counters.snapshot() == {kind: {} for kind in Counters.KINDS}


def test_process_counters_are_readable_in_process():
    assert set(core_backend.counts()) == set(Counters.KINDS)
    assert isinstance(core_backend.mismatch_counts(), dict) and isinstance(core_backend.fallback_counts(), dict)


# ------------------------------------------------- the real native binding --

def _row(start, end, val, **extra):
    return {"concept": "Revenues", "val": val, "start_date": start, "end_date": end, "unit": "USD",
            "form": "10-K", "filed": date(2025, 2, 1), "accession": "0000000000-25-000001", **extra}


def _q4_book(values=(0.1, 0.2, 3), annual=10.0):
    quarters = [_row(date(2024, 1, 1), date(2024, 3, 31), values[0]),
                _row(date(2024, 4, 1), date(2024, 6, 30), values[1]),
                _row(date(2024, 7, 1), date(2024, 9, 30), values[2])]
    return _row(date(2024, 1, 1), date(2024, 12, 31), annual), quarters


def _python(name):
    return inspect.unwrap(getattr(*{entry[0]: entry[1:] for entry in DISPATCHED}[name]))


@needs_native
def test_the_native_module_binds_every_dispatched_function():
    assert sorted(native.BOUND) == sorted(attribute for _, _, attribute in DISPATCHED)


@needs_native
@pytest.mark.parametrize("function, args", [
    ("fiscal_year_bounds", (13, 2025)),                    # calendar.IllegalMonthError
    ("fiscal_year_bounds", ("9", 2025)),                   # TypeError from calendar.monthrange
    ("fiscal_year_bounds", (9, 10_000)),                   # ValueError: year out of range
    ("in_fiscal_quarter", (date(2025, 9, 27), 9, "FY2025", 4)),   # ValueError from int()
    ("in_fiscal_year", (date(2025, 9, 27), 9, None)),      # TypeError from int(None)
    ("parse_label", (42,)),                                # TypeError from re.match
    ("recompute", ({"op": "ratio", "inputs": ["F1"]}, {"F1": 1.0})),     # IndexError escapes
    ("recompute", ({"op": "ccc", "inputs": ["F1"], "params": [1]}, {"F1": 1.0})),  # AttributeError escapes
    ("trailing_year_start", ([("2024-01-01",), ("a", "b"), ("c", "d"), ("e", "f")],)),  # ValueError: unpack
    ("pick_canonical", ([{"concept": "Revenues"}],)),      # KeyError: end_date
    ("derive_q4", (*_q4_book(values=(Decimal("1"), 0.2, 3)),)),         # TypeError: Decimal + float
])
def test_native_errors_raise_the_python_exception_class(function, args):
    python_impl = getattr(sys.modules[_python_module(function)], function)
    with pytest.raises(Exception) as python_error:
        inspect.unwrap(python_impl)(*copy.deepcopy(args))
    with pytest.raises(Exception) as rust_error:
        getattr(native, function)(*copy.deepcopy(args))
    assert type(rust_error.value) is type(python_error.value)


def _python_module(function):
    return next(module.__name__ for _, module, attribute in DISPATCHED if attribute == function)


@needs_native
def test_native_results_are_the_exact_python_types():
    assert type(native.fiscal_year_bounds(9, 2025)) is tuple
    assert native.fiscal_year_bounds(9, 2025) == _python("fiscal.fiscal_year_bounds")(9, 2025)
    assert all(type(value) is date for value in native.fiscal_year_bounds(9, 2025))
    assert native.parse_label("FY2025") == (2025, None) and type(native.nominal_year_month(date(2025, 1, 5))) is tuple
    annual, quarters = _q4_book(values=(Decimal("100.50"), Decimal("20.25"), Decimal("30")), annual=Decimal("400.00"))
    derived = native.derive_q4(annual, quarters)
    assert first_difference(_python("facts.derive_q4")(annual, quarters), derived) is None
    assert derived["val"] == Decimal("249.25") and str(derived["val"]) == "249.25"
    assert type(derived["start_date"]) is date and derived["derivation_sources"][0]["value"] == Decimal("400.00")


@needs_native
def test_native_returns_the_callers_own_objects_where_python_does():
    rows = [{"end_date": date(2025, 3, 31), "concept": "Revenues", "filed": date(2025, 5, 1)},
            {"end_date": date(2025, 6, 30), "concept": "Revenues", "filed": date(2025, 8, 1)}]
    picked = native.pick_canonical(rows, ["Revenues"])
    assert [id(row) for row in picked] == [id(rows[1]), id(rows[0])]
    start = "2024-10-01"
    ranges = [(start, "2024-12-31"), ("2025-01-01", "2025-03-31"), ("2025-04-01", "2025-06-30"), ("2025-07-01", "2025-09-30")]
    assert native.trailing_year_start(ranges) is start


class Month(enum.IntEnum):
    SEPTEMBER = 9


@needs_native
@pytest.mark.parametrize("function, args", [
    ("nominal_year_month", (datetime(2025, 9, 27, 12),)),            # a date subclass
    ("fiscal_label", (date(2025, 9, 27), Month.SEPTEMBER)),          # an int subclass
    ("fiscal_label", (date(2025, 9, 27), 9.0)),                      # Python would return floats
    ("recompute", ({"op": "ratio", "inputs": [1, 2]}, {1: 1.0, 2: 2.0})),   # non-string ids
    ("derive_q4", (_q4_book()[0], [{**row, "derivation_sources": ()} for row in _q4_book()[1]])),  # nested tuple
    ("derive_q4", (_q4_book(values=(Decimal("1E+3"), Decimal(1), Decimal(1)), annual=Decimal(2000))[0],
                   _q4_book(values=(Decimal("1E+3"), Decimal(1), Decimal(1)))[1])),  # exponent form
    ("ev_to_ebitda", (Decimal(3), 1.0, 1.0, 1.0)),                    # Python returns a Decimal
    ("trailing_window", ((cell for cell in []),)),                    # a generator is not consumed
])
def test_inputs_rust_cannot_represent_exactly_are_declined(function, args):
    kwargs = {}
    if function == "ev_to_ebitda":
        kwargs = dict(price=1.0, currency="USD", observed_on="2025-01-01", debt_period_end=None,
                      cash_period_end=None, ebitda_period_end=None, sources_complete=True, source_filed_dates=[])
    with pytest.raises(native.Unsupported):
        getattr(native, function)(*args, **kwargs)


@needs_native
def test_a_cyclic_derivation_is_refused_as_python_refuses_it():
    annual, quarters = _q4_book()
    annual.update(derived=True, derivation_sources=[annual, quarters[0]])
    assert _python("facts.derive_q4")(annual, quarters) is None
    assert native.derive_q4(annual, quarters) is None


@needs_native
def test_the_q4_sum_follows_the_running_interpreters_sum_semantics():
    expected = "py312" if sys.version_info[:2] < (3, 13) else "py314"
    if core_backend.native_module() is None:
        native.set_sum_semantics(tuple(sys.version_info[:2]))
    assert native.sum_semantics_name() == expected
    annual, quarters = _q4_book(values=(0.1, 1e16, 1), annual=2e16)
    assert native.derive_q4(annual, quarters)["val"] == _python("facts.derive_q4")(annual, quarters)["val"]
    try:
        native.set_sum_semantics((3, 12))
        py312 = native.derive_q4(annual, quarters)["val"]
        native.set_sum_semantics((3, 14))
        py314 = native.derive_q4(annual, quarters)["val"]
    finally:
        native.set_sum_semantics(tuple(sys.version_info[:2]))
    # sum([0.1, 1e16, 1]): CPython 3.12 adds the int uncompensated (1e16), 3.13+ compensates it.
    assert (py312, py314) == (2e16 - 1e16, 2e16 - 1.0000000000000002e16)


# ------------------------------------------ every golden case, through Rust --

GOLDEN_GROUPS = ("fiscal", "labels", "ops", "periods", "periods_corpus", "valuation") + tuple(
    sorted(path.stem for path in (ROOT / "tests" / "golden" / "calc").glob("analytics_*.json")))


_GOLDEN_FILES: dict[str, dict] = {}


def _golden_lookup(group: str, case_id: str | None):
    """A golden file (case_id None) or one of its cases, for resolving $ref arguments."""
    if group not in _GOLDEN_FILES:
        _GOLDEN_FILES[group] = json.loads((ROOT / "tests" / "golden" / "calc" / f"{group}.json").read_text())
    if case_id is None:
        return _GOLDEN_FILES[group]
    return next(case for case in _GOLDEN_FILES[group]["cases"] if case["id"] == case_id)


def _capture():
    spec = importlib.util.spec_from_file_location("capture_calc_golden", ROOT / "scripts" / "capture_calc_golden.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    if sys.modules[spec.name] is module:
        spec.loader.exec_module(module)
    return sys.modules[spec.name]


@needs_native
@pytest.mark.parametrize("group", GOLDEN_GROUPS)
def test_every_bound_golden_case_matches_python_through_the_binding(group):
    capture = _capture()
    data = _golden_lookup(group, None)
    lookup = _golden_lookup

    compared, declined, mismatches = 0, [], []
    for case in data["cases"]:
        if case["fn"] not in native.BOUND:
            continue
        fn = capture.REGISTRY[capture.family(group)][case["fn"]]
        args = fn.adapt(capture.decode(capture.resolve_refs(case["args"], lookup)))
        python_value = python_error = rust_value = rust_error = None
        try:
            python_value = inspect.unwrap(fn.call)(**copy.deepcopy(args))
        except Exception as error:
            python_error = error
        try:
            rust_value = getattr(native, case["fn"])(**copy.deepcopy(args))
        except native.Unsupported:
            declined.append(case["id"])
            continue
        except Exception as error:
            rust_error = error
        compared += 1
        if type(python_error) is not type(rust_error):
            mismatches.append(f"{case['id']}: python {type(python_error).__name__}, rust {type(rust_error).__name__}")
        elif python_error is None and (difference := first_difference(python_value, rust_value)):
            mismatches.append(f"{case['id']}: {difference}")
    assert compared and not mismatches, mismatches[:10]
    assert not declined, declined[:10]


@needs_native
def test_native_analyze_returns_pythons_analysis_type_with_identical_fields():
    capture = _capture()
    case = _golden_lookup("analytics_apple_fixture", None)["cases"][1]     # review on, Apple fixture
    args = capture.REGISTRY["analytics"]["analyze"].adapt(
        capture.decode(capture.resolve_refs(case["args"], _golden_lookup)))
    python_result = _python("analytics.analyze")(**copy.deepcopy(args))
    rust_result = native.analyze(**copy.deepcopy(args))
    assert type(rust_result) is analytics.Analysis and python_result.derived
    assert first_difference(python_result, rust_result) is None


@needs_native
@pytest.mark.parametrize("call", [
    lambda tables: native.analyze(tables, None),            # Python would number "DNone"
    lambda tables: native.analyze(tables, True),            # Python would number "DTrue"
    lambda tables: native.analyze(tables, change=("revenue", "Q1 2025")),   # not three labels
    lambda tables: native.analyze({"income": ({"periods": []},)}),          # a nested tuple
])
def test_analyze_declines_arguments_python_binds_differently(call):
    with pytest.raises(native.Unsupported):
        call({})


@needs_native
def test_analyze_binds_arguments_as_python_does():
    with pytest.raises(TypeError):
        native.analyze()
    with pytest.raises(TypeError):
        native.analyze({}, 1, tables={})
    with pytest.raises(TypeError):
        native.analyze({}, colour="blue")
    assert first_difference(_python("analytics.analyze")({}, start=5, review=1), native.analyze({}, start=5, review=1)) is None
