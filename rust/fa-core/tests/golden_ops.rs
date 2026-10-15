//! Golden parity: `OPS` + `recompute` (tests/golden/calc/ops.json).
//! The one tolerance: `cagr` goes through the platform `pow`, so its result may
//! differ from CPython's libm by at most 1 ulp; every other op is bit-exact.

mod common;

use common::*;
use fa_core::{ops, PyValue};
use serde_json::Value;

const GOLDEN: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/ops.json"));

fn is_cagr(case: &Case) -> bool {
    case.args.get("fact").and_then(|fact| fact.get("op")).and_then(Value::as_str) == Some("cagr")
}

#[test]
fn ops_golden_cases_match_python() {
    let golden = load(GOLDEN, "ops");
    run(
        &golden,
        |case| {
            assert_eq!(case.function, "recompute", "{}", case.id);
            let (PyValue::Dict(fact), PyValue::Dict(values)) = (arg(case, "fact"), arg(case, "values")) else {
                panic!("{}: fact and values must be dicts", case.id);
            };
            Outcome::of(ops::recompute(&fact, &values), |value| value.map_or(Value::Null, float))
        },
        |case| u64::from(is_cagr(case)),
    );
}
