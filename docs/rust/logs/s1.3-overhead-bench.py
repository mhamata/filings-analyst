"""Per-call cost of the FA_CORE dispatch, measured in the current FA_CORE mode.

Run from the worktree root, once per mode:
    FA_CORE=<python|rust|shadow> PYTHONPATH=. ../../../.venv/bin/python docs/rust/logs/s1.3-overhead-bench.py

Columns (microseconds per call, best of 7 repeats):
  served    the module attribute callers use (fiscal.fiscal_label, ...)
  python    the undecorated Python function (inspect.unwrap)
  native    fa_core_native called directly (conversion + Rust + result building)
In python mode `served` IS the Python function (the decorator returns it).
"""
from __future__ import annotations

from datetime import date, timedelta
import inspect
import platform
import sys
import timeit

from fa import analytics, core_backend, facts, fiscal, valuation
from api.services import financial_values

try:
    import fa_core_native as native
except ImportError:
    native = None


def _row(start, end, val, **extra):
    return {"concept": "Revenues", "val": val, "start_date": start, "end_date": end, "unit": "USD",
            "form": "10-Q", "filed": end + timedelta(days=35), "accession": f"acc-{end.isoformat()}", **extra}


ANNUAL = _row(date(2024, 1, 1), date(2024, 12, 31), 1000.0, form="10-K")
QUARTERS = [_row(date(2024, 1, 1), date(2024, 3, 31), 240.0), _row(date(2024, 4, 1), date(2024, 6, 30), 250.0),
            _row(date(2024, 7, 1), date(2024, 9, 30), 255.0)]
ROWS = [_row(date(2015 + i // 4, 3 * (i % 4) + 1, 1), date(2015 + i // 4, 3 * (i % 4) + 3, 28), float(i),
             frame=None if i % 3 else f"CY{2015 + i // 4}Q{i % 4 + 1}") for i in range(40)] * 2
CELLS = [{"unit": "USD", "value": 100.0 + i, "start": start, "end": end, "evidence_id": f"F{i}", "line": "revenue"}
         for i, (start, end) in enumerate([("2024-10-01", "2024-12-31"), ("2025-01-01", "2025-03-31"),
                                           ("2025-04-01", "2025-06-30"), ("2025-07-01", "2025-09-30")])]
RANGES = [(cell["start"], cell["end"]) for cell in CELLS]
EV = dict(price=200.0, currency="USD", observed_on="2026-09-04", debt_period_end="2026-06-27",
          cash_period_end="2026-06-27", ebitda_period_end="2026-06-27", sources_complete=True,
          source_filed_dates=["2026-08-01", "2025-10-31"])

CASES = [
    ("fiscal.fiscal_label", fiscal, "fiscal_label", (date(2025, 9, 27), 9), {}),
    ("fiscal.in_fiscal_quarter", fiscal, "in_fiscal_quarter", (date(2025, 9, 27), 9, 2025, 4), {}),
    ("analytics.parse_label", analytics, "parse_label", ("Q3 2026",), {}),
    ("analytics.recompute", analytics, "recompute",
     ({"op": "ratio", "inputs": ["F1", "F2"], "params": {}}, {"F1": 1.0, "F2": 4.0}), {}),
    ("analytics.trailing_window", analytics, "trailing_window", (CELLS,), {}),
    ("financial_values.trailing_year_start", financial_values, "trailing_year_start", (RANGES,), {}),
    ("facts.pick_canonical (80 rows)", facts, "pick_canonical", (ROWS, ["Revenues"]), {}),
    ("facts.derive_q4", facts, "derive_q4", (ANNUAL, QUARTERS), {}),
    ("valuation.ev_to_ebitda", valuation, "ev_to_ebitda", (3e12, 1e11, 2e11, 1.5e11), EV),
]


def per_call_us(function, args, kwargs) -> float:
    timer = timeit.Timer(lambda: function(*args, **kwargs))
    number, _ = timer.autorange()
    return min(timer.repeat(repeat=7, number=number)) / number * 1e6


def main() -> None:
    mode = core_backend.active_mode()
    print(f"mode={mode} python={platform.python_version()} machine={platform.machine()} "
          f"{platform.platform()} native={'yes' if native else 'no'}")
    print(f"{'function':40} {'served':>10} {'python':>10} {'native':>10}")
    for label, module, attribute, args, kwargs in CASES:
        served = getattr(module, attribute)
        original = inspect.unwrap(served)
        native_fn = getattr(native, attribute, None) if native else None
        cells = [per_call_us(served, args, kwargs), per_call_us(original, args, kwargs)]
        cells.append(per_call_us(native_fn, args, kwargs) if native_fn else float("nan"))
        print(f"{label:40} " + " ".join(f"{value:10.2f}" for value in cells))
    if mode != "python":
        print("counters:", {kind: sum(values.values()) for kind, values in core_backend.counts().items()})
    sys.stdout.flush()


if __name__ == "__main__":
    main()
