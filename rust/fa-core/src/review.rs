//! Working-capital days from `fa/review.py::working_capital_facts` (scalar
//! formulas only; the fact grid, ids and gating port with `analytics`).
//!
//! The day counts are fixed constants, not derived from the period's dates:
//! 91.25 for any quarter and 365.0 for a fiscal year, on period-end balances
//! (no averaging). Values evaluate left to right as Python writes them:
//! `balance / flow * days` is `(balance / flow) * days`.

use crate::pyfloat::format_g;

/// `review._QUARTER_DAYS`.
pub const QUARTER_DAYS: f64 = 91.25;
/// `review._YEAR_DAYS`.
pub const YEAR_DAYS: f64 = 365.0;

/// `review._days_in`: 91.25 when the label is a quarter column, else 365.0.
pub fn days_in(is_quarter: bool) -> f64 {
    if is_quarter {
        QUARTER_DAYS
    } else {
        YEAR_DAYS
    }
}

/// Days sales outstanding: `receivables / revenue * days`, emitted only when
/// revenue is truthy (non-zero; NaN counts as truthy, as in Python).
pub fn dso(receivables: f64, revenue: f64, days: f64) -> Option<f64> {
    (revenue != 0.0).then(|| receivables / revenue * days)
}

/// Days inventory outstanding: `inventory / cost_of_revenue * days`.
pub fn dio(inventory: f64, cost_of_revenue: f64, days: f64) -> Option<f64> {
    (cost_of_revenue != 0.0).then(|| inventory / cost_of_revenue * days)
}

/// Days payables outstanding: `payables / cost_of_revenue * days`.
pub fn dpo(payables: f64, cost_of_revenue: f64, days: f64) -> Option<f64> {
    (cost_of_revenue != 0.0).then(|| payables / cost_of_revenue * days)
}

/// Cash conversion cycle: `dso + (dio if dio is not None else 0.0) - dpo`.
/// Without inventory this adds `0.0` first, so a `-0.0` DSO becomes `+0.0`
/// (the `ccc` recompute op computes `dso - dpo` directly; see
/// `docs/rust/CANDIDATE-FIXES.md`).
pub fn cash_conversion_cycle(dso: f64, dio: Option<f64>, dpo: f64) -> f64 {
    dso + dio.unwrap_or(0.0) - dpo
}

/// `f"accounts receivable ÷ revenue × {days:g} days"`.
pub fn dso_formula(days: f64) -> String {
    format!("accounts receivable \u{f7} revenue \u{d7} {} days", format_g(days))
}

/// `f"inventories ÷ cost of revenue × {days:g} days"`.
pub fn dio_formula(days: f64) -> String {
    format!("inventories \u{f7} cost of revenue \u{d7} {} days", format_g(days))
}

/// `f"accounts payable ÷ cost of revenue × {days:g} days"`.
pub fn dpo_formula(days: f64) -> String {
    format!("accounts payable \u{f7} cost of revenue \u{d7} {} days", format_g(days))
}

/// The cash conversion cycle formula text.
pub fn ccc_formula(with_inventory: bool) -> String {
    format!(
        "days sales outstanding{} \u{2212} days payables outstanding",
        if with_inventory { " + days inventory outstanding" } else { "" }
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    // tests/test_review.py::test_the_cash_conversion_cycle_nets_the_three_days_measures
    // (formula text: "91.25 days" for a quarter, "365 days" for a year)
    #[test]
    fn formulas_name_the_fixed_day_counts() {
        assert!(dso_formula(days_in(true)).contains("91.25 days"));
        assert!(dso_formula(days_in(false)).contains("365 days"));
        assert_eq!(ccc_formula(true), "days sales outstanding + days inventory outstanding \u{2212} days payables outstanding");
    }

    #[test]
    fn days_follow_python_evaluation_order() {
        let (rec, rev) = (29_508_000_000.0, 94_036_000_000.0);
        assert_eq!(dso(rec, rev, QUARTER_DAYS), Some(rec / rev * 91.25));
        assert_eq!(dso(rec, 0.0, QUARTER_DAYS), None);
        let value = cash_conversion_cycle(30.0, Some(10.0), 100.0);
        assert_eq!(value, 30.0 + 10.0 - 100.0);
        assert!(value < 0.0);
        assert_eq!(cash_conversion_cycle(-0.0, None, 0.0).to_bits(), 0.0f64.to_bits());
    }
}
