//! Golden parity: `fa/earnings.py` (tests/golden/calc/earnings.json).

mod common;

use common::*;
use fa_core::earnings;
use serde_json::{Map, Value};

const GOLDEN: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/earnings.json"));

#[test]
fn earnings_golden_cases_match_python() {
    let golden = load(GOLDEN, "earnings");
    run(
        &golden,
        |case| match case.function.as_str() {
            "concept" => {
                let row = arg(case, "row");
                Outcome::of(Ok(earnings::concept(&row).map(str::to_string)), |c| c.map_or(Value::Null, Value::String))
            }
            "is_earnings" => Outcome::of(Ok(earnings::is_earnings(&arg(case, "row"))), Value::Bool),
            "source_earnings_scope" => {
                Outcome::of(Ok(earnings::source_earnings_scope(&arg(case, "row"))), |scope| text(scope.as_str()))
            }
            "compatible_earnings" => Outcome::of(Ok(earnings::compatible_earnings(&list_arg(case, "rows"))), Value::Bool),
            "earnings_metadata" => Outcome::of(Ok(earnings::earnings_metadata_dict(&arg(case, "row"))), |m| dict_value(&m)),
            "equity_scope" => Outcome::of(Ok(earnings::equity_scope(&arg(case, "row"))), |scope| text(scope.as_str())),
            "ratio_context" => {
                let scope = arg(case, "scope");
                let role = arg(case, "role");
                let cash_conversion = arg(case, "cash_conversion").truthy();
                let context = earnings::ratio_context(
                    scope.as_str().expect("scope is a string"),
                    role.as_str().expect("role is a string"),
                    cash_conversion,
                );
                Outcome::of(Ok(context), |c| {
                    let mut map = Map::new();
                    map.insert("scope".into(), text(c.scope));
                    map.insert("role".into(), text(c.role));
                    map.insert("label".into(), text(c.label));
                    map.insert("note".into(), text(c.note));
                    Value::Object(map)
                })
            }
            "comparable_headline_periods" => Outcome::of(
                Ok(earnings::comparable_headline_periods(&arg(case, "current"), &arg(case, "prior"))),
                Value::Bool,
            ),
            other => panic!("{}: unknown function {other}", case.id),
        },
        exact,
    );
}
