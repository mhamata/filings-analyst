//! Golden parity: `fa/valuation.py::ev_to_ebitda` (tests/golden/calc/valuation.json).

mod common;

use common::*;
use fa_core::valuation::{self, EvToEbitdaArgs};
use serde_json::Value;

const GOLDEN: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/valuation.json"));

#[test]
fn valuation_golden_cases_match_python() {
    let golden = load(GOLDEN, "valuation");
    run(
        &golden,
        |case| {
            assert_eq!(case.function, "ev_to_ebitda", "{}", case.id);
            let args = EvToEbitdaArgs {
                market_cap: arg(case, "market_cap"),
                total_debt: arg(case, "total_debt"),
                cash_and_securities: arg(case, "cash_and_securities"),
                ttm_ebitda: arg(case, "ttm_ebitda"),
                price: arg(case, "price"),
                currency: arg(case, "currency"),
                observed_on: arg(case, "observed_on"),
                debt_period_end: arg(case, "debt_period_end"),
                cash_period_end: arg(case, "cash_period_end"),
                ebitda_period_end: arg(case, "ebitda_period_end"),
                sources_complete: arg(case, "sources_complete"),
                source_filed_dates: list_arg(case, "source_filed_dates"),
            };
            Outcome::of(valuation::ev_to_ebitda_py(&args), |(value, reason)| {
                Value::Array(vec![value.map_or(Value::Null, float), reason.map_or(Value::Null, text)])
            })
        },
        exact,
    );
}
