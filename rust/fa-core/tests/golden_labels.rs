//! Golden parity: period labels from `fa/analytics.py` (tests/golden/calc/labels.json).

mod common;

use common::*;
use fa_core::labels;
use serde_json::Value;

const GOLDEN: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/labels.json"));

fn optional_text(value: Option<String>) -> Value {
    value.map_or(Value::Null, Value::String)
}

#[test]
fn labels_golden_cases_match_python() {
    let golden = load(GOLDEN, "labels");
    run(
        &golden,
        |case| {
            let label = arg(case, "label");
            match case.function.as_str() {
                "parse_label" => Outcome::of(labels::parse_label_py(&label), |parsed| {
                    parsed.map_or(Value::Null, |(year, quarter)| {
                        Value::Array(vec![int(year.into()), quarter.map_or(Value::Null, |q| int(q.into()))])
                    })
                }),
                "year_ago_label" => Outcome::of(labels::year_ago_label_py(&label), optional_text),
                "prior_quarter_label" => Outcome::of(labels::prior_quarter_label_py(&label), optional_text),
                other => panic!("{}: unknown function {other}", case.id),
            }
        },
        exact,
    );
}
