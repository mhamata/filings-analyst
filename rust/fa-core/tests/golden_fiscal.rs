//! Golden parity: `fa/fiscal.py` (tests/golden/calc/fiscal.json).

mod common;

use common::*;
use fa_core::{fiscal, Date, PyError, PyValue};

const GOLDEN: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/fiscal.json"));

/// `_adapt_period_end`, then the date itself (Python would fail later with a
/// TypeError if the adapter left a non-date).
fn period_end(case: &Case) -> Result<Date, PyError> {
    match date_or_value(arg(case, "period_end"))? {
        PyValue::Date(date) => Ok(date),
        other => panic!("{}: period_end {other:?}", case.id),
    }
}

fn small_int(case: &Case, name: &str) -> i64 {
    match arg(case, name) {
        PyValue::Int(i) => i64::try_from(i).expect("small int"),
        other => panic!("{}: {name} is not an int: {other:?}", case.id),
    }
}

fn pair(value: (i64, i64)) -> serde_json::Value {
    serde_json::Value::Array(vec![int(value.0.into()), int(value.1.into())])
}

#[test]
fn fiscal_golden_cases_match_python() {
    let golden = load(GOLDEN, "fiscal");
    run(
        &golden,
        |case| match case.function.as_str() {
            "fiscal_year_end_month" => Outcome::of(fiscal::fiscal_year_end_month_py(&arg(case, "mmdd")), |month| {
                month.map_or(serde_json::Value::Null, |m| int(m.into()))
            }),
            "nominal_year_month" => Outcome::of(period_end(case).map(fiscal::nominal_year_month), pair),
            "fiscal_label" => Outcome::of(period_end(case).map(|end| fiscal::fiscal_label(end, small_int(case, "year_end_month"))), pair),
            "in_fiscal_quarter" => Outcome::of(
                period_end(case).and_then(|end| {
                    fiscal::in_fiscal_quarter_py(end, small_int(case, "year_end_month"), &arg(case, "fiscal_year"), &arg(case, "quarter"))
                }),
                serde_json::Value::Bool,
            ),
            "in_fiscal_year" => Outcome::of(
                period_end(case)
                    .and_then(|end| fiscal::in_fiscal_year_py(end, small_int(case, "year_end_month"), &arg(case, "fiscal_year"))),
                serde_json::Value::Bool,
            ),
            "label_is_calendar" => {
                // Python: re.search(pattern, question or ""); callers pass str or None.
                let question = arg(case, "question");
                match question {
                    PyValue::Str(text) => Outcome::of(Ok(fiscal::label_is_calendar(Some(&text))), serde_json::Value::Bool),
                    PyValue::None => Outcome::of(Ok(fiscal::label_is_calendar(None)), serde_json::Value::Bool),
                    other => panic!("{}: question {other:?}", case.id),
                }
            }
            "fiscal_year_bounds" => Outcome::of(
                fiscal::fiscal_year_bounds_py(&arg(case, "year_end_month"), &arg(case, "fiscal_year")),
                |(low, high)| serde_json::Value::Array(vec![date(low), date(high)]),
            ),
            other => panic!("{}: unknown function {other}", case.id),
        },
        exact,
    );
}
