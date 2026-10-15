//! The verifier's recomputation language: `fa/analytics.py` `OPS` and `recompute`.
//!
//! Each operation evaluates its operands in Python's order (left to right,
//! indexing `v[k]` as Python reaches it), so the exception that wins is the
//! one Python raises first. `recompute` converts `KeyError`, `TypeError`,
//! `ValueError`, `ZeroDivisionError` and `OverflowError` into `None`; every
//! other exception escapes, as in Python (notably `IndexError` when a fact
//! has fewer inputs than its operation reads, and `AttributeError` when
//! `ccc` receives non-dict params).
//!
//! Float rules: plain IEEE `+ - * /` in the written order (no FMA), Python's
//! compensated `sum()` (`crate::pysum`), and CPython `float_pow` for `cagr`,
//! whose platform `pow` is the one place a 1-ulp difference is tolerated.

use crate::error::{PyError, PyErrorKind, PyResult};
use crate::pyfloat;
use crate::pysum::{py_sum, py_sum_value};
use crate::value::{get, index, py_add, py_mul, require_hashable, to_float, PyDict, PyValue};

/// One entry of Python's `OPS` table.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Op {
    Ratio,
    Diff,
    Sum,
    Growth,
    Cagr,
    PpChange,
    SumRatio,
    ShareOfSum,
    Count,
    First,
    Residual,
    SignedDiff,
    ResidualSum,
    Product,
    Rollforward,
    Days,
    RatioOfRatios,
    Aqi,
    Depi,
    Lvgi,
    Beneish,
    DiffOver,
    Ccc,
    Constant,
    RatioToAvg,
    Roic,
    Product3,
    RatioSums,
}

impl Op {
    /// All operations in the order of Python's `OPS` dict.
    pub const ALL: [Op; 28] = [
        Op::Ratio,
        Op::Diff,
        Op::Sum,
        Op::Growth,
        Op::Cagr,
        Op::PpChange,
        Op::SumRatio,
        Op::ShareOfSum,
        Op::Count,
        Op::First,
        Op::Residual,
        Op::SignedDiff,
        Op::ResidualSum,
        Op::Product,
        Op::Rollforward,
        Op::Days,
        Op::RatioOfRatios,
        Op::Aqi,
        Op::Depi,
        Op::Lvgi,
        Op::Beneish,
        Op::DiffOver,
        Op::Ccc,
        Op::Constant,
        Op::RatioToAvg,
        Op::Roic,
        Op::Product3,
        Op::RatioSums,
    ];

    /// The key in Python's `OPS`.
    pub fn name(self) -> &'static str {
        match self {
            Op::Ratio => "ratio",
            Op::Diff => "diff",
            Op::Sum => "sum",
            Op::Growth => "growth",
            Op::Cagr => "cagr",
            Op::PpChange => "pp_change",
            Op::SumRatio => "sum_ratio",
            Op::ShareOfSum => "share_of_sum",
            Op::Count => "count",
            Op::First => "first",
            Op::Residual => "residual",
            Op::SignedDiff => "signed_diff",
            Op::ResidualSum => "residual_sum",
            Op::Product => "product",
            Op::Rollforward => "rollforward",
            Op::Days => "days",
            Op::RatioOfRatios => "ratio_of_ratios",
            Op::Aqi => "aqi",
            Op::Depi => "depi",
            Op::Lvgi => "lvgi",
            Op::Beneish => "beneish",
            Op::DiffOver => "diff_over",
            Op::Ccc => "ccc",
            Op::Constant => "constant",
            Op::RatioToAvg => "ratio_to_avg",
            Op::Roic => "roic",
            Op::Product3 => "product3",
            Op::RatioSums => "ratio_sums",
        }
    }

    /// `OPS.get(name)`.
    pub fn from_name(name: &str) -> Option<Op> {
        Op::ALL.into_iter().find(|op| op.name() == name)
    }
}

/// `v[k]` on the float inputs.
fn at(v: &[f64], k: usize) -> PyResult<f64> {
    v.get(k).copied().ok_or_else(|| PyError::new(PyErrorKind::IndexError, "list index out of range"))
}

/// Python float division: dividing by zero raises instead of returning inf/NaN.
pub fn div(a: f64, b: f64) -> PyResult<f64> {
    if b == 0.0 {
        Err(PyError::zero_division("float division by zero"))
    } else {
        Ok(a / b)
    }
}

/// `numerator / value` where `numerator` is a float and `value` any object.
fn div_by_value(numerator: f64, value: &PyValue) -> PyResult<f64> {
    let denominator = match value {
        PyValue::Bool(b) => f64::from(u8::from(*b)),
        PyValue::Int(i) => *i as f64,
        PyValue::Float(f) => *f,
        other => {
            return Err(PyError::type_error(format!(
                "unsupported operand type(s) for /: 'float' and '{}'",
                other.type_name()
            )))
        }
    };
    div(numerator, denominator)
}

/// `p[key]` for params of any type.
fn param<'a>(params: &'a PyValue, key: &str) -> PyResult<&'a PyValue> {
    match params {
        PyValue::Dict(dict) => index(dict, key),
        other => Err(PyError::type_error(format!("'{}' object is not subscriptable by str", other.type_name()))),
    }
}

/// `p.get(key)` for params of any type (`AttributeError` unless a dict).
fn param_get<'a>(params: &'a PyValue, key: &str) -> PyResult<&'a PyValue> {
    match params {
        PyValue::Dict(dict) => Ok(get(dict, key)),
        other => Err(PyError::new(
            PyErrorKind::AttributeError,
            format!("'{}' object has no attribute 'get'", other.type_name()),
        )),
    }
}

/// `iter(value)` for the iterables the ported code meets (list items, string
/// characters, dict keys); `TypeError` otherwise.
pub(crate) fn py_iter(value: &PyValue) -> PyResult<Vec<PyValue>> {
    match value {
        PyValue::List(items) => Ok(items.clone()),
        PyValue::Str(text) => Ok(text.chars().map(|c| PyValue::Str(c.to_string())).collect()),
        PyValue::Dict(dict) => Ok(dict.keys().map(|k| PyValue::Str(k.as_str().to_owned())).collect()),
        other => Err(PyError::type_error(format!("'{}' object is not iterable", other.type_name()))),
    }
}

fn float(value: f64) -> PyResult<PyValue> {
    Ok(PyValue::Float(value))
}

/// The operation itself, before `recompute`'s `float(...)`: most results are
/// floats; `constant` returns its parameter and `beneish` may return the
/// intercept's type when there are no weights.
pub fn evaluate(op: Op, v: &[f64], p: &PyValue) -> PyResult<PyValue> {
    match op {
        Op::Ratio => div(at(v, 0)?, at(v, 1)?).map(PyValue::Float),
        Op::Diff => float(at(v, 0)? - at(v, 1)?),
        Op::Sum => Ok(py_sum_value(v)),
        Op::Growth => {
            let change = at(v, 0)? - at(v, 1)?;
            div(change, at(v, 1)?.abs()).map(PyValue::Float)
        }
        Op::Cagr => {
            let base = div(at(v, 0)?, at(v, 1)?)?;
            let exponent = div_by_value(1.0, param(p, "years")?)?;
            float(pyfloat::pow(base, exponent)? - 1.0)
        }
        Op::PpChange => float((at(v, 0)? - at(v, 1)?) * 100.0),
        Op::SumRatio => {
            let top = at(v, 0)? + at(v, 1)?;
            div(top, at(v, 2)?).map(PyValue::Float)
        }
        Op::ShareOfSum => {
            let part = at(v, 0)?;
            let rest = v.get(1..).unwrap_or(&[]);
            div(part, to_float(&py_sum_value(rest))?).map(PyValue::Float)
        }
        Op::Count => float(v.len() as f64),
        Op::First => float(at(v, 0)?),
        Op::Residual => {
            let change = at(v, 0)? - at(v, 1)?;
            let explained = at(v, 2)? - at(v, 3)? - at(v, 4)?;
            float(change - explained)
        }
        Op::SignedDiff => {
            let sign = param(p, "sign")?;
            let change = at(v, 0)? - at(v, 1)?;
            py_mul(sign, &PyValue::Float(change))
        }
        Op::ResidualSum => {
            let total = at(v, 0)?;
            let rest = v.get(1..).unwrap_or(&[]);
            float(total - py_sum(rest))
        }
        Op::Product => float(at(v, 0)? * at(v, 1)?),
        Op::Rollforward => {
            let change = at(v, 0)? - at(v, 1)?;
            let flows = at(v, 2)? - at(v, 3)?;
            float(change - flows)
        }
        Op::Days => {
            let quotient = div(at(v, 0)?, at(v, 1)?)?;
            py_mul(&PyValue::Float(quotient), param(p, "days")?)
        }
        Op::RatioOfRatios => {
            let now = div(at(v, 0)?, at(v, 1)?)?;
            let then = div(at(v, 2)?, at(v, 3)?)?;
            div(now, then).map(PyValue::Float)
        }
        Op::Aqi => {
            let now = 1.0 - div(at(v, 0)? + at(v, 1)?, at(v, 2)?)?;
            let then = 1.0 - div(at(v, 3)? + at(v, 4)?, at(v, 5)?)?;
            div(now, then).map(PyValue::Float)
        }
        Op::Depi => {
            let first = at(v, 0)?;
            let then = div(first, at(v, 0)? + at(v, 1)?)?;
            let third = at(v, 2)?;
            let now = div(third, at(v, 2)? + at(v, 3)?)?;
            div(then, now).map(PyValue::Float)
        }
        Op::Lvgi => {
            let now = div(at(v, 0)? + at(v, 1)?, at(v, 2)?)?;
            let then = div(at(v, 3)? + at(v, 4)?, at(v, 5)?)?;
            div(now, then).map(PyValue::Float)
        }
        Op::Beneish => {
            let intercept = param(p, "intercept")?;
            let weights = py_iter(param(p, "weights")?)?;
            let mut products = Vec::with_capacity(weights.len().min(v.len()));
            for (weight, x) in weights.iter().zip(v) {
                products.push(to_float(&py_mul(weight, &PyValue::Float(*x))?)?);
            }
            py_add(intercept, &py_sum_value(&products))
        }
        Op::DiffOver => {
            let change = at(v, 0)? - at(v, 1)?;
            div(change, at(v, 2)?).map(PyValue::Float)
        }
        Op::Ccc => {
            if param_get(p, "with_inventory")?.truthy() {
                float(at(v, 0)? + at(v, 1)? - at(v, 2)?)
            } else {
                float(at(v, 0)? - at(v, 1)?)
            }
        }
        Op::Constant => Ok(param(p, "value")?.clone()),
        Op::RatioToAvg => {
            let flow = at(v, 0)?;
            let average = (at(v, 1)? + at(v, 2)?) / 2.0;
            div(flow, average).map(PyValue::Float)
        }
        Op::Roic => {
            let after_tax = at(v, 0)? * (1.0 - at(v, 1)?);
            div(after_tax, at(v, 2)? + at(v, 3)?).map(PyValue::Float)
        }
        Op::Product3 => float(at(v, 0)? * at(v, 1)? * at(v, 2)?),
        Op::RatioSums => {
            let top = at(v, 0)? + at(v, 1)?;
            div(top, at(v, 2)? + at(v, 3)?).map(PyValue::Float)
        }
    }
}

/// `float(OPS[op](v, p))`.
pub fn apply(op: Op, v: &[f64], params: &PyValue) -> PyResult<f64> {
    to_float(&evaluate(op, v, params)?)
}

/// Params for operations that read none (`{}`).
pub fn no_params() -> PyValue {
    PyValue::Dict(PyDict::default())
}

fn caught_by_recompute(kind: PyErrorKind) -> bool {
    matches!(
        kind,
        PyErrorKind::KeyError
            | PyErrorKind::TypeError
            | PyErrorKind::ValueError
            | PyErrorKind::ZeroDivisionError
            | PyErrorKind::OverflowError
            | PyErrorKind::IllegalMonthError
    )
}

/// `recompute(fact, values)`: evaluate `fact["op"]` over `values[id]` for each
/// id in `fact["inputs"]`. `Ok(None)` where Python returns `None`; `Err` for
/// the exceptions Python lets escape.
pub fn recompute(fact: &PyDict, values: &PyDict) -> PyResult<Option<f64>> {
    let op_value = get(fact, "op");
    // `OPS.get(str(fact.get("op") or ""))`: only a string can name an op.
    let Some(op) = op_value.as_str().and_then(Op::from_name) else {
        return Ok(None);
    };
    let attempt = || -> PyResult<f64> {
        let inputs_value = get(fact, "inputs");
        let ids = if inputs_value.truthy() { py_iter(inputs_value)? } else { Vec::new() };
        let mut inputs = Vec::with_capacity(ids.len());
        for id in &ids {
            let value = match id {
                PyValue::Str(key) => index(values, key)?,
                other => {
                    require_hashable(other)?;
                    return Err(PyError::key(other.py_repr()));
                }
            };
            inputs.push(to_float(value)?);
        }
        let params_value = get(fact, "params");
        if params_value.truthy() {
            apply(op, &inputs, params_value)
        } else {
            apply(op, &inputs, &no_params())
        }
    };
    match attempt() {
        Ok(value) => Ok(Some(value)),
        Err(error) if caught_by_recompute(error.kind) => Ok(None),
        Err(error) => Err(error),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fact(op: &str, inputs: &[&str]) -> PyDict {
        let mut fact = PyDict::default();
        fact.insert("op".into(), PyValue::str(op));
        fact.insert("inputs".into(), PyValue::List(inputs.iter().map(|s| PyValue::str(*s)).collect()));
        fact.insert("params".into(), no_params());
        fact
    }

    fn values(pairs: &[(&str, f64)]) -> PyDict {
        pairs.iter().map(|(k, v)| ((*k).into(), PyValue::Float(*v))).collect()
    }

    // tests/test_analytics.py::test_recompute_returns_none_for_a_missing_input_or_unknown_op
    #[test]
    fn recompute_returns_none_for_a_missing_input_or_unknown_op() {
        let ratio = fact("ratio", &["F1", "F2"]);
        assert_eq!(recompute(&ratio, &values(&[("F1", 1.0)])).unwrap(), None);
        assert_eq!(recompute(&fact("magic", &["F1"]), &values(&[("F1", 1.0)])).unwrap(), None);
        assert_eq!(recompute(&ratio, &values(&[("F1", 1.0), ("F2", 0.0)])).unwrap(), None);
    }

    #[test]
    fn too_few_inputs_escape_as_index_error_like_python() {
        let error = recompute(&fact("ratio", &["F1"]), &values(&[("F1", 1.0)])).unwrap_err();
        assert_eq!(error.class_name(), "IndexError");
    }

    #[test]
    fn ccc_with_list_params_escapes_as_attribute_error() {
        let mut ccc = fact("ccc", &["F1"]);
        ccc.insert("params".into(), PyValue::List(vec![PyValue::Int(1)]));
        assert_eq!(recompute(&ccc, &values(&[("F1", 1.0)])).unwrap_err().class_name(), "AttributeError");
    }

    #[test]
    fn every_python_op_name_is_known() {
        assert_eq!(Op::ALL.len(), 28);
        for op in Op::ALL {
            assert_eq!(Op::from_name(op.name()), Some(op));
        }
    }
}
