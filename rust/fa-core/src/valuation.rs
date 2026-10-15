//! Port of `fa/valuation.py::ev_to_ebitda`: the enterprise-value multiple
//! `((market_cap + total_debt) - cash_and_securities) / ttm_ebitda`, with the
//! metrics service's guard order (`api/services/company_metrics.py`
//! `_valuation_figures`). The first failing guard names the reason.
//!
//! Period ends and filing dates are compared as **strings** (as Python does),
//! so an unpadded date sorts lexically, not chronologically.

use crate::error::{PyError, PyResult};
use crate::value::{py_add, py_compare, py_sub, to_float, CompareOp, PyValue};

pub const MISSING_INPUT: &str = "A required timestamped market input or compatible filing value is unavailable. Missing EPS is never reconstructed from income or share counts.";
pub const INVALID_PRICE: &str = "A valid regular-session price from the same quote observation is unavailable.";
pub const NONPOSITIVE_MARKET_INPUT: &str = "A required market price or capitalization is zero or negative.";
pub const CURRENCY_MISMATCH: &str = "Market currency must match the USD filing inputs; no currency conversion is estimated.";
pub const MISSING_OBSERVATION_TIME: &str = "The market quote has no valid provider observation time.";
pub const INCOMPLETE_SOURCES: &str = "The complete filing-source dependency chain is unavailable.";
pub const OBSERVATION_PREDATES_FILING: &str = "The market observation predates a required filing period or filing date.";
pub const NONPOSITIVE_DENOMINATOR: &str = "A required price, capitalization or earnings denominator is zero or negative.";
pub const PERIOD_END_MISMATCH: &str = "The enterprise-value balance inputs and EBITDA period ends do not match.";
pub const NOT_FINITE: &str = "The formula did not produce a finite value.";

/// Arguments of `ev_to_ebitda` (production values are floats and ISO strings).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct EvToEbitdaInputs<'a> {
    pub market_cap: Option<f64>,
    pub total_debt: Option<f64>,
    pub cash_and_securities: Option<f64>,
    pub ttm_ebitda: Option<f64>,
    pub price: Option<f64>,
    pub currency: Option<&'a str>,
    /// The quote observation's ISO date; `None` when it has no observation time.
    pub observed_on: Option<&'a str>,
    pub debt_period_end: Option<&'a str>,
    pub cash_period_end: Option<&'a str>,
    pub ebitda_period_end: Option<&'a str>,
    pub sources_complete: bool,
    pub source_filed_dates: &'a [Option<&'a str>],
}

/// `ev_to_ebitda(...)`: `(Some(value), None)` or `(None, Some(reason))`.
pub fn ev_to_ebitda(inputs: &EvToEbitdaInputs) -> (Option<f64>, Option<&'static str>) {
    let number = |value: Option<f64>| value.map_or(PyValue::None, PyValue::Float);
    let text = |value: Option<&str>| value.map_or(PyValue::None, PyValue::str);
    let filed: Vec<PyValue> = inputs.source_filed_dates.iter().map(|value| text(*value)).collect();
    ev_to_ebitda_py(&EvToEbitdaArgs {
        market_cap: number(inputs.market_cap),
        total_debt: number(inputs.total_debt),
        cash_and_securities: number(inputs.cash_and_securities),
        ttm_ebitda: number(inputs.ttm_ebitda),
        price: number(inputs.price),
        currency: text(inputs.currency),
        observed_on: text(inputs.observed_on),
        debt_period_end: text(inputs.debt_period_end),
        cash_period_end: text(inputs.cash_period_end),
        ebitda_period_end: text(inputs.ebitda_period_end),
        sources_complete: PyValue::Bool(inputs.sources_complete),
        source_filed_dates: filed,
    })
    .expect("float and string inputs cannot raise")
}

/// `ev_to_ebitda` arguments as Python objects (ints, floats, strings, None).
#[derive(Clone, Debug, PartialEq)]
pub struct EvToEbitdaArgs {
    pub market_cap: PyValue,
    pub total_debt: PyValue,
    pub cash_and_securities: PyValue,
    pub ttm_ebitda: PyValue,
    pub price: PyValue,
    pub currency: PyValue,
    pub observed_on: PyValue,
    pub debt_period_end: PyValue,
    pub cash_period_end: PyValue,
    pub ebitda_period_end: PyValue,
    pub sources_complete: PyValue,
    pub source_filed_dates: Vec<PyValue>,
}

fn le_zero(value: &PyValue) -> PyResult<bool> {
    py_compare(value, &PyValue::Int(0), CompareOp::Le)
}

fn later_than(value: &PyValue, observed_on: &PyValue) -> PyResult<bool> {
    Ok(value.truthy() && py_compare(value, observed_on, CompareOp::Gt)?)
}

/// Python true division `a / b` for ints and floats. `int / int` is exact
/// for operands within 2^53 (beyond that Python rounds the exact quotient and
/// this returns `Unsupported`).
fn true_divide(a: &PyValue, b: &PyValue) -> PyResult<f64> {
    let exact_int = |value: &PyValue| match value {
        PyValue::Int(i) => Some(*i),
        PyValue::Bool(b) => Some(i128::from(*b)),
        _ => None,
    };
    if let (Some(x), Some(y)) = (exact_int(a), exact_int(b)) {
        const LIMIT: i128 = 1 << 53;
        if x.abs() > LIMIT || y.abs() > LIMIT {
            return Err(PyError::unsupported("int / int beyond 2**53"));
        }
    }
    let (x, y) = (to_float(a)?, to_float(b)?);
    crate::ops::div(x, y)
}

/// `ev_to_ebitda` over Python objects, for parity with any caller types.
pub fn ev_to_ebitda_py(args: &EvToEbitdaArgs) -> PyResult<(Option<f64>, Option<&'static str>)> {
    let refuse = |reason: &'static str| Ok((None, Some(reason)));
    let values = [&args.market_cap, &args.total_debt, &args.cash_and_securities, &args.ttm_ebitda];
    if values.iter().any(|value| value.is_none()) {
        return refuse(MISSING_INPUT);
    }
    if args.price.is_none() || le_zero(&args.price)? {
        return refuse(INVALID_PRICE);
    }
    if le_zero(&args.market_cap)? {
        return refuse(NONPOSITIVE_MARKET_INPUT);
    }
    if args.currency.as_str() != Some("USD") {
        return refuse(CURRENCY_MISMATCH);
    }
    if args.observed_on.is_none() {
        return refuse(MISSING_OBSERVATION_TIME);
    }
    if !args.sources_complete.truthy() {
        return refuse(INCOMPLETE_SOURCES);
    }
    let mut predates = false;
    for end in [&args.debt_period_end, &args.cash_period_end, &args.ebitda_period_end] {
        if later_than(end, &args.observed_on)? {
            predates = true;
            break;
        }
    }
    if !predates {
        for filed in &args.source_filed_dates {
            if later_than(filed, &args.observed_on)? {
                predates = true;
                break;
            }
        }
    }
    if predates {
        return refuse(OBSERVATION_PREDATES_FILING);
    }
    if le_zero(&args.ttm_ebitda)? {
        return refuse(NONPOSITIVE_DENOMINATOR);
    }
    let same = |a: &PyValue, b: &PyValue| crate::value::py_eq(a, b);
    if !same(&args.cash_period_end, &args.debt_period_end) || !same(&args.cash_period_end, &args.ebitda_period_end) {
        return refuse(PERIOD_END_MISMATCH);
    }
    let enterprise_value = py_sub(&py_add(&args.market_cap, &args.total_debt)?, &args.cash_and_securities)?;
    let computed = true_divide(&enterprise_value, &args.ttm_ebitda)?;
    if !computed.is_finite() {
        return refuse(NOT_FINITE);
    }
    Ok((Some(computed), None))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn base() -> EvToEbitdaInputs<'static> {
        EvToEbitdaInputs {
            market_cap: Some(3e12),
            total_debt: Some(1e11),
            cash_and_securities: Some(2e11),
            ttm_ebitda: Some(1.5e11),
            price: Some(200.0),
            currency: Some("USD"),
            observed_on: Some("2026-09-04"),
            debt_period_end: Some("2026-06-27"),
            cash_period_end: Some("2026-06-27"),
            ebitda_period_end: Some("2026-06-27"),
            sources_complete: true,
            source_filed_dates: &[Some("2026-08-01"), Some("2025-10-31")],
        }
    }

    #[test]
    fn enterprise_value_over_ebitda_in_python_order() {
        assert_eq!(ev_to_ebitda(&base()), (Some((3e12 + 1e11 - 2e11) / 1.5e11), None));
    }

    #[test]
    fn the_first_failing_guard_names_the_reason() {
        let mut inputs = base();
        inputs.ttm_ebitda = Some(0.0);
        inputs.currency = Some("EUR");
        assert_eq!(ev_to_ebitda(&inputs), (None, Some(CURRENCY_MISMATCH)));
        inputs.currency = Some("USD");
        assert_eq!(ev_to_ebitda(&inputs), (None, Some(NONPOSITIVE_DENOMINATOR)));
    }

    #[test]
    fn a_filing_after_the_observation_day_is_refused() {
        let mut inputs = base();
        inputs.source_filed_dates = &[Some("2026-09-05")];
        assert_eq!(ev_to_ebitda(&inputs), (None, Some(OBSERVATION_PREDATES_FILING)));
    }
}
