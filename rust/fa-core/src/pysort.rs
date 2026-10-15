//! CPython's `list.sort(key=..., reverse=...)` over float keys, reproduced
//! comparison for comparison so that NaN keys (which `<` cannot order) give
//! the same permutation as Python.
//!
//! For keys without NaN every stable sort agrees, so a plain stable sort is
//! used. With a NaN key the result depends on timsort's exact sequence of
//! `<` calls. Lists shorter than 64 are one run: `count_run` then binary
//! insertion sort (`binarysort`). `count_run` changed in CPython 3.13 (it now
//! also takes weakly descending runs, reversing runs of equal keys first),
//! so the interpreter is a parameter ([`SumSemantics`] names it). Longer
//! lists with a NaN key would need timsort's merges and are `Unsupported`.
//! `reverse=True` reverses the list, sorts, and reverses again, as CPython
//! does, which keeps equal keys in their original order.

use crate::error::{PyError, PyErrorKind, PyResult};
use crate::pysum::SumSemantics;

/// `MAX_MINRUN`: below this length timsort sorts one run.
const MAX_MINRUN: usize = 64;

/// `sorted(range(len(keys)), key=keys.__getitem__, reverse=reverse)`: the
/// stable order of the indices under float `<`, as the given interpreter
/// produces it.
pub fn sort_indices(keys: &[f64], reverse: bool, interpreter: SumSemantics) -> PyResult<Vec<usize>> {
    let mut items: Vec<(f64, usize)> = keys.iter().copied().enumerate().map(|(i, k)| (k, i)).collect();
    if reverse {
        items.reverse();
    }
    if items.iter().any(|(key, _)| key.is_nan()) {
        if items.len() >= MAX_MINRUN {
            return Err(PyError::new(PyErrorKind::Unsupported, "sorting 64 or more items with a NaN key"));
        }
        timsort_one_run(&mut items, interpreter);
    } else {
        // Total order without NaN: every stable sort gives timsort's result.
        items.sort_by(|a, b| a.0.partial_cmp(&b.0).expect("no NaN"));
    }
    if reverse {
        items.reverse();
    }
    Ok(items.into_iter().map(|(_, index)| index).collect())
}

fn lt(a: &(f64, usize), b: &(f64, usize)) -> bool {
    a.0 < b.0
}

/// A list shorter than `MAX_MINRUN`: minrun is its length, so timsort finds
/// the first run and binary-inserts the rest.
fn timsort_one_run(items: &mut [(f64, usize)], interpreter: SumSemantics) {
    if items.len() < 2 {
        return;
    }
    let run = match interpreter {
        SumSemantics::Py312 => count_run_312(items),
        SumSemantics::Py314 => count_run_313(items),
    };
    if run < items.len() {
        binarysort(items, run);
    }
}

/// CPython <= 3.12 `count_run`: a strictly descending run (reversed in
/// place) or a non-descending one.
fn count_run_312(a: &mut [(f64, usize)]) -> usize {
    let total = a.len();
    let mut n = 2;
    if lt(&a[1], &a[0]) {
        while n < total && lt(&a[n], &a[n - 1]) {
            n += 1;
        }
        a[..n].reverse();
    } else {
        while n < total && !lt(&a[n], &a[n - 1]) {
            n += 1;
        }
    }
    n
}

/// CPython >= 3.13 `count_run`: a non-descending run, or a weakly
/// descending one whose runs of equal keys are reversed before the whole run
/// is reversed (keeping equal keys stable), then extended by any
/// non-descending suffix.
fn count_run_313(a: &mut [(f64, usize)]) -> usize {
    let total = a.len();
    let mut n = 1;
    while n < total && !lt(&a[n], &a[n - 1]) {
        n += 1;
    }
    if n == total {
        return n;
    }
    if n > 1 {
        if lt(&a[0], &a[n - 1]) {
            return n;
        }
        a[..n].reverse();
    }
    n += 1;
    let mut neq = 0;
    while n < total {
        if lt(&a[n], &a[n - 1]) {
            if neq > 0 {
                a[n - neq - 1..n].reverse();
                neq = 0;
            }
        } else if lt(&a[n - 1], &a[n]) {
            break;
        } else {
            neq += 1;
        }
        n += 1;
    }
    if neq > 0 {
        a[n - neq - 1..n].reverse();
    }
    a[..n].reverse();
    while n < total && !lt(&a[n], &a[n - 1]) {
        n += 1;
    }
    n
}

/// `binarysort`: insert `a[ok..]` one at a time after a binary search that
/// uses only `pivot < a[m]`.
fn binarysort(a: &mut [(f64, usize)], ok: usize) {
    let mut ok = ok.max(1);
    while ok < a.len() {
        let pivot = a[ok];
        let (mut left, mut right) = (0, ok);
        while left < right {
            let middle = (left + right) >> 1;
            if lt(&pivot, &a[middle]) {
                right = middle;
            } else {
                left = middle + 1;
            }
        }
        a.copy_within(left..ok, left + 1);
        a[left] = pivot;
        ok += 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn without_nan_it_is_a_stable_sort() {
        let keys = [1.0, 3.0, 1.0, 2.0, 3.0];
        assert_eq!(sort_indices(&keys, false, SumSemantics::Py314).unwrap(), [0, 2, 3, 1, 4]);
        assert_eq!(sort_indices(&keys, true, SumSemantics::Py312).unwrap(), [1, 4, 3, 0, 2]);
    }
}
