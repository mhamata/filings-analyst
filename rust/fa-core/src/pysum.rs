//! CPython's builtin `sum()` (3.12+), bit for bit.
//!
//! `sum(iterable)` starts from the int `0` and has three paths
//! (`Python/bltinmodule.c`, `builtin_sum_impl`):
//!
//! 1. **Int prefix.** While items are `int`/`bool` and the running total fits a
//!    C `long` (i64), they are added exactly. The first other item is added
//!    with the generic `+`, which for a float converts the integer total to the
//!    nearest double.
//! 2. **Float path.** While the running total is a float, float items are
//!    added with Neumaier's compensated (Kahan-Babuska) summation:
//!    `t = f + x; c += if |f| >= |x| { (f - t) + x } else { (x - t) + f }; f = t`.
//!    At the end (or before leaving the path) the compensation is added only
//!    when it is non-zero and finite, so an infinite or overflowed total never
//!    becomes NaN and `-0.0` handling is preserved.
//!    *Version difference:* an `int` item met on this path is added
//!    **uncompensated** (`f += (double)i`) by CPython 3.12, and compensated by
//!    3.14 (`cs_add(PyLong_AsDouble(i))`). Pure-float sums are identical.
//! 3. **Generic path** for everything else (`Decimal`, overflowed ints):
//!    left-to-right `+`, so a `Decimal` total rounds each step to the context
//!    precision and `Decimal + float` raises `TypeError`.

use crate::error::PyResult;
use crate::value::{py_add, PyValue};

/// Which CPython `sum()` to reproduce when ints meet the float path.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SumSemantics {
    /// CPython 3.12 (production image 3.12.10).
    Py312,
    /// CPython 3.13/3.14 (the golden files are generated with 3.14.6).
    Py314,
}

impl SumSemantics {
    /// The interpreter the golden files were generated with.
    pub const GOLDEN: SumSemantics = SumSemantics::Py314;
}

/// Neumaier accumulator, exactly as CPython writes it.
#[derive(Clone, Copy, Debug)]
struct Compensated {
    hi: f64,
    lo: f64,
}

impl Compensated {
    fn new(start: f64) -> Self {
        Self { hi: start, lo: 0.0 }
    }

    fn add(&mut self, x: f64) {
        let t = self.hi + x;
        if self.hi.abs() >= x.abs() {
            self.lo += (self.hi - t) + x;
        } else {
            self.lo += (x - t) + self.hi;
        }
        self.hi = t;
    }

    fn finish(self) -> f64 {
        if self.lo != 0.0 && self.lo.is_finite() {
            self.hi + self.lo
        } else {
            self.hi
        }
    }
}

/// `sum(values)` for a list of floats, as a float (`float(sum([]))` is `0.0`).
pub fn py_sum(values: &[f64]) -> f64 {
    py_sum_iter(values.iter().copied())
}

/// `sum(...)` over a generator of floats (for example `w * x for ...`).
pub fn py_sum_iter(values: impl IntoIterator<Item = f64>) -> f64 {
    let mut iter = values.into_iter();
    let Some(first) = iter.next() else {
        return 0.0;
    };
    // `0 + first` takes the generic path: int 0 becomes 0.0 (so -0.0 -> 0.0).
    let mut total = Compensated::new(0.0 + first);
    for x in iter {
        total.add(x);
    }
    total.finish()
}

/// `sum(values)` for floats, keeping Python's result type: the int `0` when
/// empty, otherwise a float.
pub fn py_sum_value(values: &[f64]) -> PyValue {
    if values.is_empty() {
        PyValue::Int(0)
    } else {
        PyValue::Float(py_sum(values))
    }
}

fn as_small_int(value: &PyValue) -> Option<i64> {
    match value {
        PyValue::Bool(b) => Some(i64::from(*b)),
        PyValue::Int(i) => i64::try_from(*i).ok(),
        _ => None,
    }
}

/// `sum(items)` over arbitrary Python numbers, following all three paths.
pub fn py_sum_values(items: &[PyValue], semantics: SumSemantics) -> PyResult<PyValue> {
    let mut rest = items.iter();
    // Path 1: exact int prefix in a C long.
    let mut int_total: i64 = 0;
    let mut result = loop {
        let Some(item) = rest.next() else {
            return Ok(PyValue::Int(i128::from(int_total)));
        };
        if let Some(value) = as_small_int(item) {
            if let Some(next) = int_total.checked_add(value) {
                int_total = next;
                continue;
            }
        }
        break py_add(&PyValue::Int(i128::from(int_total)), item)?;
    };
    // Path 2: compensated floats.
    if let PyValue::Float(start) = result {
        let mut total = Compensated::new(start);
        loop {
            let Some(item) = rest.next() else {
                return Ok(PyValue::Float(total.finish()));
            };
            match item {
                PyValue::Float(x) => {
                    total.add(*x);
                    continue;
                }
                PyValue::Int(_) | PyValue::Bool(_) => match semantics {
                    SumSemantics::Py314 => {
                        let value = match item {
                            PyValue::Int(i) => *i as f64,
                            PyValue::Bool(b) => f64::from(u8::from(*b)),
                            _ => unreachable!(),
                        };
                        total.add(value);
                        continue;
                    }
                    SumSemantics::Py312 => {
                        if let Some(value) = as_small_int(item) {
                            total.hi += value as f64;
                            continue;
                        }
                    }
                },
                _ => {}
            }
            result = py_add(&PyValue::Float(total.finish()), item)?;
            break;
        }
    }
    // Path 3: generic left-to-right addition.
    for item in rest {
        result = py_add(&result, item)?;
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_tenth_ten_times_is_exactly_one() {
        // inventory finding 5: sum([0.1] * 10) == 1.0 in Python 3.12+
        assert_eq!(py_sum(&[0.1; 10]), 1.0);
        let naive: f64 = [0.1f64; 10].iter().fold(0.0, |a, b| a + b);
        assert_ne!(naive, 1.0);
    }

    #[test]
    fn negative_zero_sums_to_positive_zero() {
        assert_eq!(py_sum(&[-0.0]).to_bits(), 0.0f64.to_bits());
        assert_eq!(py_sum(&[]).to_bits(), 0.0f64.to_bits());
    }

    #[test]
    fn ints_on_the_float_path_differ_between_312_and_314() {
        let items = [PyValue::Float(1e16), PyValue::Int(1), PyValue::Int(1)];
        assert_eq!(py_sum_values(&items, SumSemantics::Py312).unwrap(), PyValue::Float(1e16));
        assert_eq!(py_sum_values(&items, SumSemantics::Py314).unwrap(), PyValue::Float(1.0000000000000002e16));
    }

    #[test]
    fn an_empty_sum_is_the_int_zero() {
        assert_eq!(py_sum_values(&[], SumSemantics::GOLDEN).unwrap(), PyValue::Int(0));
        assert_eq!(py_sum_value(&[]), PyValue::Int(0));
    }
}
