//! Golden parity: trailing windows, `pick_canonical` and `derive_q4`
//! (tests/golden/calc/periods.json: edge cases and the Apple fixture, float
//! lane; tests/golden/calc/periods_corpus.json: real issuers from the local
//! corpus copy, Decimal lane).

mod common;

use common::*;
use fa_core::{periods, PyDict, PyResult, PyValue};
use serde_json::Value;

const PERIODS: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/periods.json"));
const CORPUS: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/periods_corpus.json"));

fn rows(values: Vec<PyValue>) -> PyResult<Vec<PyDict>> {
    values
        .into_iter()
        .map(|row| {
            row_dates(row).map(|row| match row {
                PyValue::Dict(dict) => dict,
                other => panic!("row {other:?}"),
            })
        })
        .collect()
}

fn dispatch(case: &Case, golden: &Golden) -> Outcome {
    match case.function.as_str() {
        "trailing_window" => Outcome::of(periods::trailing_window(&list_arg(case, "cells")), |window| {
            window.map_or(Value::Null, |(start, end)| Value::Array(vec![text(start), text(end)]))
        }),
        "trailing_year_start" => Outcome::of(periods::trailing_year_start_py(&list_arg(case, "ranges")), |start| {
            start.as_ref().map_or(Value::Null, encode)
        }),
        "pick_canonical" => {
            let selected = rows(list_arg(case, "rows")).and_then(|rows| {
                let concepts = arg(case, "concepts");
                let names: Option<Vec<String>> = match &concepts {
                    PyValue::None => None,
                    PyValue::List(items) => Some(items.iter().map(|c| c.as_str().expect("concept name").to_string()).collect()),
                    other => panic!("{}: concepts {other:?}", case.id),
                };
                let refs: Option<Vec<&str>> = names.as_ref().map(|n| n.iter().map(String::as_str).collect());
                periods::pick_canonical(&rows, refs.as_deref())
            });
            Outcome::of(selected, |picked| Value::Array(picked.iter().map(dict_value).collect()))
        }
        "derive_q4" => {
            let derived = (|| {
                let annual = rows(vec![arg(case, "annual")])?.remove(0);
                let quarters = rows(list_arg(case, "quarters"))?;
                // `original` is recorded only by cases that pin the
                // restated-year rule (S4.9); absent means Python's default None.
                let original = match case.args.get("original") {
                    Some(_) => match arg(case, "original") {
                        PyValue::None => None,
                        value => Some(rows(vec![value])?.remove(0)),
                    },
                    None => None,
                };
                periods::derive_q4_with(&annual, &quarters, original.as_ref(), golden.sum_semantics())
            })();
            Outcome::of(derived, |q4| q4.as_ref().map_or(Value::Null, dict_value))
        }
        other => panic!("{}: unknown function {other}", case.id),
    }
}

#[test]
fn periods_golden_cases_match_python() {
    let golden = load(PERIODS, "periods");
    run(&golden, |case| dispatch(case, &golden), exact);
}

#[test]
fn periods_corpus_golden_cases_match_python() {
    let golden = load(CORPUS, "periods_corpus");
    run(&golden, |case| dispatch(case, &golden), exact);
}
