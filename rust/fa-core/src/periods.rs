//! Period proofs and canonical facts:
//! - `trailing_window` (`fa/analytics.py`): the TTM start/end proof over four cells;
//! - `trailing_year_start` (`api/services/financial_values.py`): the second TTM proof;
//! - `pick_canonical`, `derive_q4`, `source_snapshot` (`fa/facts.py`).
//!
//! Two day-count conventions are reproduced as written: the TTM proofs count
//! both ends (`(end - start).days + 1` in 80..=100 and 350..=380) while
//! `derive_q4` uses `(end - start).days` in 80..=100 (`_DURATION_DAYS`).
//! `derive_q4` runs in whichever numeric lane its rows carry: `Decimal`
//! (live rows), `float` (fixtures) or `int`, with Python's mixed-type rules.

use crate::date::Date;
use crate::earnings::{compatible_earnings_dicts, earnings_metadata_dict, is_earnings_dict, Scope};
use crate::error::{PyError, PyErrorKind, PyResult};
use crate::pydecimal::PyDecimal;
use crate::pysum::{py_sum_values, SumSemantics};
use crate::value::{get, index, is_finite_number, py_compare, py_eq, py_sub, tuple_lt, CompareOp, PyDict, PyValue};

/// `facts._DURATION_DAYS`: `(end - start).days` bounds, no `+1`.
pub const QUARTER_DURATION_DAYS: (i64, i64) = (80, 100);
/// `facts._DURATION_DAYS["annual"]`.
pub const ANNUAL_DURATION_DAYS: (i64, i64) = (350, 380);

// -------------------------------------------------------- trailing windows --

/// `analytics.trailing_window(cells)`: four normalized USD quarters in
/// chronological order, each 80..=100 days counting both ends, contiguous,
/// spanning 350..=380 days, with strict ISO dates and compatible earnings
/// attribution. Returns the first start and last end. The only escaping
/// error is Python's `OverflowError` when a non-final quarter ends 9999-12-31.
pub fn trailing_window(cells: &[PyValue]) -> PyResult<Option<(String, String)>> {
    if cells.len() != 4 {
        return Ok(None);
    }
    let mut dicts: Vec<&PyDict> = Vec::with_capacity(4);
    for cell in cells {
        let Some(dict) = cell.as_dict() else { return Ok(None) };
        dicts.push(dict);
    }
    trailing_window_dicts(&dicts)
}

/// [`trailing_window`] over cells already known to be dicts (the statement
/// grid's cells), so callers need not clone them into [`PyValue`]s.
pub fn trailing_window_dicts(cells: &[&PyDict]) -> PyResult<Option<(String, String)>> {
    if cells.len() != 4 {
        return Ok(None);
    }
    for dict in cells {
        if get(dict, "unit").as_str() != Some("USD") {
            return Ok(None);
        }
        let value = get(dict, "value");
        if !matches!(value, PyValue::Int(_) | PyValue::Float(_)) || !is_finite_number(value) {
            return Ok(None);
        }
    }
    let mut ranges: Vec<(Date, Date)> = Vec::with_capacity(4);
    for dict in cells {
        let (Some(start), Some(end)) = (
            dict.get("start").and_then(PyValue::as_str),
            dict.get("end").and_then(PyValue::as_str),
        ) else {
            return Ok(None);
        };
        // `date.fromisoformat(text)` succeeding and `isoformat() == text`
        // (Python checks both, and either failure gives None) is exactly
        // `parse_iso_strict`; it formats no string per cell.
        let (Some(start_date), Some(end_date)) = (Date::parse_iso_strict(start), Date::parse_iso_strict(end)) else {
            return Ok(None);
        };
        ranges.push((start_date, end_date));
    }
    if ranges.iter().any(|(start, end)| !(80..=100).contains(&(end.days_since(*start) + 1))) {
        return Ok(None);
    }
    for pair in ranges.windows(2) {
        if pair[0].1.add_days(1)? != pair[1].0 {
            return Ok(None);
        }
    }
    if !(350..=380).contains(&(ranges[3].1.days_since(ranges[0].0) + 1)) {
        return Ok(None);
    }
    if cells.iter().any(|dict| is_earnings_dict(dict)) && !compatible_earnings_dicts(cells.iter().copied()) {
        return Ok(None);
    }
    Ok(Some((ranges[0].0.isoformat(), ranges[3].1.isoformat())))
}

/// `financial_values.trailing_year_start(ranges)`: four contiguous ranges
/// (lenient `date.fromisoformat`, so compact dates pass) spanning 350..=380
/// days counting both ends; returns the first start *as given*. Quarter
/// lengths are not checked here (unlike `trailing_window`).
pub fn trailing_year_start(ranges: &[(Option<&str>, Option<&str>)]) -> PyResult<Option<String>> {
    let text = |value: Option<&str>| value.map_or(PyValue::None, PyValue::str);
    let ranges: Vec<PyValue> = ranges.iter().map(|(start, end)| PyValue::List(vec![text(*start), text(*end)])).collect();
    Ok(trailing_year_start_py(&ranges)?.and_then(|start| start.as_str().map(str::to_string)))
}

/// Python's `for start, end in ranges` unpacking of one range.
fn unpack_pair(range: &PyValue) -> PyResult<(PyValue, PyValue)> {
    let items = crate::ops::py_iter(range)?;
    match <[PyValue; 2]>::try_from(items) {
        Ok([start, end]) => Ok((start, end)),
        Err(items) => Err(PyError::value(format!("expected 2 values to unpack, got {}", items.len()))),
    }
}

/// `trailing_year_start(ranges)` for any Python objects: an unpacking error
/// is `ValueError` and a non-string date is `TypeError`, both escaping (only
/// `ValueError` from `fromisoformat` itself is caught), as in Python.
pub fn trailing_year_start_py(ranges: &[PyValue]) -> PyResult<Option<PyValue>> {
    if ranges.len() != 4 {
        return Ok(None);
    }
    let mut pairs = Vec::with_capacity(4);
    for range in ranges {
        let (start, end) = unpack_pair(range)?;
        if !start.truthy() || !end.truthy() {
            return Ok(None);
        }
        pairs.push((start, end));
    }
    let mut dates = Vec::with_capacity(4);
    for (start, end) in &pairs {
        let parse = |value: &PyValue| -> PyResult<Result<Date, PyError>> {
            match value {
                PyValue::Str(text) => Ok(Date::fromisoformat(text)),
                other => Err(PyError::type_error(format!("fromisoformat: argument must be str, not {}", other.type_name()))),
            }
        };
        let (Ok(start), Ok(end)) = (parse(start)?, parse(end)?) else {
            return Ok(None);
        };
        dates.push((start, end));
    }
    if dates.iter().any(|(start, end)| end < start) {
        return Ok(None);
    }
    for index in 1..4 {
        if dates[index].0 != dates[index - 1].1.add_days(1)? {
            return Ok(None);
        }
    }
    if !(350..=380).contains(&(dates[3].1.days_since(dates[0].0) + 1)) {
        return Ok(None);
    }
    Ok(Some(pairs[0].0.clone()))
}

// ------------------------------------------------------------ sorting --

/// Stable merge sort with Python's `list.sort` contract: only `lt` is
/// consulted, ties keep input order, and the first comparison error aborts.
fn stable_sort_by<T: Clone>(items: &mut Vec<T>, lt: &mut impl FnMut(&T, &T) -> PyResult<bool>) -> PyResult<()> {
    if items.len() < 2 {
        return Ok(());
    }
    let mut right = items.split_off(items.len() / 2);
    stable_sort_by(items, lt)?;
    stable_sort_by(&mut right, lt)?;
    let left = std::mem::take(items);
    let (mut i, mut j) = (0, 0);
    while i < left.len() && j < right.len() {
        if lt(&right[j], &left[i])? {
            items.push(right[j].clone());
            j += 1;
        } else {
            items.push(left[i].clone());
            i += 1;
        }
    }
    items.extend_from_slice(&left[i..]);
    items.extend_from_slice(&right[j..]);
    Ok(())
}

// ------------------------------------------------------- pick_canonical --

/// `facts.pick_canonical(rows, concepts)` as indices into `rows`, in output
/// order (newest end first, one row per distinct `end_date`).
///
/// Sort key, descending: `(end_date, concept_rank, frame is not None,
/// filed or date.min, accession or "")`, where `concept_rank` is
/// `len(concepts) - index` (a repeated concept keeps its last index) and 0 for
/// an unknown concept. `sorted(reverse=True)` is stable, so exact ties keep
/// input order. Raises `KeyError` for a row without `end_date` and
/// `TypeError` when the first differing key elements cannot be ordered.
pub fn pick_canonical_indices(rows: &[PyDict], concepts: Option<&[&str]>) -> PyResult<Vec<usize>> {
    let concepts = concepts.unwrap_or(&[]);
    let mut rank: indexmap::IndexMap<&str, i128> = indexmap::IndexMap::new();
    for (position, concept) in concepts.iter().enumerate() {
        rank.insert(concept, (concepts.len() - position) as i128);
    }
    let mut keys: Vec<[PyValue; 5]> = Vec::with_capacity(rows.len());
    for row in rows {
        let end = index(row, "end_date")?.clone();
        let concept = get(row, "concept");
        crate::value::require_hashable(concept)?;
        let concept_rank = concept.as_str().and_then(|name| rank.get(name)).copied().unwrap_or(0);
        let filed = get(row, "filed");
        let accession = get(row, "accession");
        keys.push([
            end,
            PyValue::Int(concept_rank),
            PyValue::Bool(!get(row, "frame").is_none()),
            if filed.truthy() { filed.clone() } else { PyValue::Date(Date::MIN) },
            if accession.truthy() { accession.clone() } else { PyValue::str("") },
        ]);
    }
    let mut order: Vec<usize> = (0..rows.len()).collect();
    // reverse=True: x precedes y when key(y) < key(x); ties keep input order.
    stable_sort_by(&mut order, &mut |x: &usize, y: &usize| tuple_lt(&keys[*y], &keys[*x]))?;
    let mut seen: Vec<&PyValue> = Vec::new();
    let mut seen_dates: std::collections::HashSet<Date> = std::collections::HashSet::new();
    let mut seen_strings: std::collections::HashSet<&str> = std::collections::HashSet::new();
    let mut canonical = Vec::new();
    for position in order {
        let end = &keys[position][0];
        crate::value::require_hashable(end)?;
        let duplicate = match end {
            PyValue::Date(date) => !seen_dates.insert(*date),
            PyValue::Str(text) => !seen_strings.insert(text.as_str()),
            other => {
                let found = seen.iter().any(|value| py_eq(value, other));
                if !found {
                    seen.push(other);
                }
                found
            }
        };
        if !duplicate {
            canonical.push(position);
        }
    }
    Ok(canonical)
}

/// `facts.pick_canonical(rows, concepts)`: the selected rows, cloned.
pub fn pick_canonical(rows: &[PyDict], concepts: Option<&[&str]>) -> PyResult<Vec<PyDict>> {
    Ok(pick_canonical_indices(rows, concepts)?.into_iter().map(|position| rows[position].clone()).collect())
}

// ------------------------------------------------------- source_snapshot --

/// `source_snapshot`'s visit budget.
pub const SNAPSHOT_BUDGET: i64 = 256;
/// `source_snapshot`'s deepest level.
pub const SNAPSHOT_MAX_DEPTH: usize = 16;

fn snapshot_error(message: &str) -> PyError {
    PyError::value(message)
}

/// `iso(value)` inside `source_snapshot`.
fn iso(value: &PyValue) -> String {
    match value {
        PyValue::Date(date) => date.isoformat(),
        other if !other.truthy() => String::new(),
        other => other.py_str(),
    }
}

/// `Decimal(str(value))` for an int, float or Decimal snapshot value.
fn decimal_of(value: &PyValue) -> PyResult<PyDecimal> {
    match value {
        PyValue::Int(i) => PyDecimal::from_int(*i),
        PyValue::Float(f) => PyDecimal::from_float_repr(*f),
        PyValue::Decimal(d) => Ok(*d),
        other => Err(PyError::type_error(format!("unexpected snapshot value {}", other.type_name()))),
    }
}

fn snapshot_walk(row: &PyValue, unit: &PyValue, depth: usize, budget: &mut i64) -> PyResult<PyDict> {
    match row {
        PyValue::Dict(dict) => snapshot_dict(dict, unit, depth, budget),
        // Not a dict, or `id(row) in path` (a cycle back to an ancestor).
        _ => Err(snapshot_error("The calculation source graph is cyclic or exceeds its bound.")),
    }
}

fn snapshot_dict(dict: &PyDict, unit: &PyValue, depth: usize, budget: &mut i64) -> PyResult<PyDict> {
    if depth > SNAPSHOT_MAX_DEPTH || *budget <= 0 {
        return Err(snapshot_error("The calculation source graph is cyclic or exceeds its bound."));
    }
    *budget -= 1;
    let value = if dict.contains_key("val") { get(dict, "val") } else { get(dict, "value") };
    if !matches!(value, PyValue::Int(_) | PyValue::Float(_) | PyValue::Decimal(_)) || !is_finite_number(value) {
        return Err(snapshot_error("A calculation source value is missing or nonfinite."));
    }
    let own_unit = get(dict, "unit");
    let source_unit = if own_unit.truthy() { own_unit.clone() } else { unit.clone() };
    if unit.truthy() && !py_eq(&source_unit, unit) {
        return Err(snapshot_error("Calculation source units do not match."));
    }
    let first_truthy = |a: &str, b: &str| {
        let value = get(dict, a);
        if value.truthy() { value.clone() } else { get(dict, b).clone() }
    };
    let derived = get(dict, "derived").truthy();
    let mut snapshot = PyDict::default();
    snapshot.insert("concept".into(), get(dict, "concept").clone());
    snapshot.insert("value".into(), value.clone());
    snapshot.insert("start".into(), PyValue::Str(iso(&first_truthy("start_date", "start"))));
    snapshot.insert("end".into(), PyValue::Str(iso(&first_truthy("end_date", "end"))));
    snapshot.insert("form".into(), get(dict, "form").clone());
    snapshot.insert("filed".into(), PyValue::Str(iso(get(dict, "filed"))));
    snapshot.insert("accession".into(), get(dict, "accession").clone());
    snapshot.insert("primary_doc".into(), get(dict, "primary_doc").clone());
    snapshot.insert("unit".into(), source_unit.clone());
    snapshot.insert("derived".into(), PyValue::Bool(derived));
    let children = get(dict, "derivation_sources");
    if derived {
        let PyValue::List(children) = children else {
            return Err(snapshot_error("A derived source is missing its calculation inputs."));
        };
        if children.len() < 2 {
            return Err(snapshot_error("A derived source is missing its calculation inputs."));
        }
        let derived_from = get(dict, "derived_from");
        let derived_from = if derived_from.truthy() { derived_from.clone() } else { PyValue::str("annual") };
        snapshot.insert("derived_from".into(), derived_from.clone());
        if !matches!(derived_from.as_str(), Some("annual" | "year_to_date")) {
            return Err(snapshot_error("The calculation source operation is unsupported."));
        }
        let mut nodes = Vec::with_capacity(children.len());
        for child in children {
            nodes.push(PyValue::Dict(snapshot_walk(child, &source_unit, depth + 1, budget)?));
        }
        let values: Vec<PyDecimal> = nodes
            .iter()
            .map(|node| decimal_of(get(node.as_dict().expect("snapshot"), "value")))
            .collect::<PyResult<_>>()?;
        let mut rest = PyDecimal::zero();
        for value in &values[1..] {
            rest = rest.plus(*value)?;
        }
        let expected = values[0].minus(rest)?;
        let actual = decimal_of(value)?;
        let gap = expected.minus(actual)?.abs();
        // max(Decimal("0.000001"), abs(actual) * Decimal("0.000000001")): the
        // product can only exceed the floor when |actual| > 1000, so it is
        // computed only then (its exact value needs scale + 9 digits).
        let floor = PyDecimal::parse("0.000001")?;
        let tolerance = if actual.abs().compare(PyDecimal::from_int(1000)?)?.is_gt() {
            let scaled = actual.abs().times(PyDecimal::parse("0.000000001")?)?;
            if scaled.compare(floor)?.is_gt() { scaled } else { floor }
        } else {
            floor
        };
        snapshot.insert("derivation_sources".into(), PyValue::List(nodes));
        if gap.compare(tolerance)?.is_gt() {
            return Err(snapshot_error("A derived source cannot be recomputed from its inputs."));
        }
    } else if children.truthy() {
        return Err(snapshot_error("A filed source cannot contain calculation inputs."));
    }
    let as_value = PyValue::Dict(snapshot);
    let metadata = earnings_metadata_dict(&as_value);
    let PyValue::Dict(mut snapshot) = as_value else { unreachable!() };
    if derived {
        let scope = metadata.get("earnings_scope").and_then(PyValue::as_str).and_then(Scope::parse);
        if matches!(scope, Some(Scope::Unknown | Scope::Mixed)) {
            return Err(snapshot_error("A derived earnings amount requires the same known attribution on every original input."));
        }
    }
    snapshot.extend(metadata);
    Ok(snapshot)
}

/// `facts.source_snapshot(row, unit)`: a bounded, re-verified, JSON-ready
/// source tree (`ValueError` on cycles, depth > 16, more than 256 nodes, a
/// non-numeric or non-finite value, a unit mismatch, a derived row with fewer
/// than two inputs or an unsupported `derived_from`, a filed row with inputs,
/// a derived value that does not recompute within
/// `max(1e-6, |actual| * 1e-9)` in Decimal, or derived earnings whose inputs
/// do not share one known attribution).
pub fn source_snapshot(row: &PyValue, unit: Option<&PyValue>) -> PyResult<PyDict> {
    let mut budget = SNAPSHOT_BUDGET;
    snapshot_walk(row, unit.unwrap_or(&PyValue::None), 0, &mut budget)
}

// ------------------------------------------------------------ derive_q4 --

fn days_between(end: &PyValue, start: &PyValue) -> PyResult<i64> {
    match (end, start) {
        (PyValue::Date(end), PyValue::Date(start)) => Ok(end.days_since(*start)),
        _ => Err(PyError::type_error(format!(
            "unsupported operand type(s) for -: '{}' and '{}'",
            end.type_name(),
            start.type_name()
        ))),
    }
}

fn next_day(value: &PyValue) -> PyResult<PyValue> {
    match value {
        PyValue::Date(date) => Ok(PyValue::Date(date.add_days(1)?)),
        other => Err(PyError::type_error(format!(
            "unsupported operand type(s) for +: '{}' and 'datetime.timedelta'",
            other.type_name()
        ))),
    }
}

/// `facts.derive_q4(annual, quarters, original)` with the golden interpreter's `sum()`.
pub fn derive_q4(annual: &PyDict, quarters: &[PyDict], original: Option<&PyDict>) -> PyResult<Option<PyDict>> {
    derive_q4_with(annual, quarters, original, SumSemantics::GOLDEN)
}

/// `facts.restated_after_quarters(annual, inside, original)`: the year is a
/// restatement its quarters do not share when the annual row was filed after
/// at least one quarter row and its value differs from `original`, the
/// issuer's first as-filed row for the year. No `original`, or an annual row
/// without a filing date, makes no such finding. Python's `any()` order and
/// short-circuit are kept, so a comparison error surfaces at the same quarter.
pub fn restated_after_quarters(annual: &PyDict, inside: &[&PyDict], original: Option<&PyDict>) -> PyResult<bool> {
    let Some(original) = original else { return Ok(false) };
    let filed = get(annual, "filed");
    if filed.is_none() {
        return Ok(false);
    }
    let mut filed_after_a_quarter = false;
    for quarter in inside {
        let quarter_filed = get(quarter, "filed");
        if !quarter_filed.is_none() && py_compare(quarter_filed, filed, CompareOp::Lt)? {
            filed_after_a_quarter = true;
            break;
        }
    }
    if !filed_after_a_quarter {
        return Ok(false);
    }
    Ok(!py_eq(index(annual, "val")?, index(original, "val")?))
}

/// `facts.derive_q4(annual, quarters, original)`: FY minus the three quarters
/// inside it, only with full structural proof (exactly three quarters
/// starting at the annual start, each 80..=100 days, contiguous, leaving an
/// 80..=100-day remainder, compatible earnings, and every source snapshot
/// valid), and only when the year is not a restatement filed after its
/// quarters (`restated_after_quarters`).
/// `semantics` selects CPython 3.12 or 3.14 `sum()` for int values met after
/// a float (the only lane where the versions differ).
pub fn derive_q4_with(
    annual: &PyDict,
    quarters: &[PyDict],
    original: Option<&PyDict>,
    semantics: SumSemantics,
) -> PyResult<Option<PyDict>> {
    if get(annual, "start_date").is_none() {
        return Ok(None);
    }
    let mut inside: Vec<&PyDict> = Vec::new();
    for quarter in quarters {
        if !get(quarter, "start_date").truthy() {
            continue;
        }
        if !py_compare(index(annual, "start_date")?, index(quarter, "start_date")?, CompareOp::Le)? {
            continue;
        }
        if py_compare(index(quarter, "end_date")?, index(annual, "end_date")?, CompareOp::Lt)? {
            inside.push(quarter);
        }
    }
    if inside.len() != 3 {
        return Ok(None);
    }
    if is_earnings_dict(annual) && !compatible_earnings_dicts(std::iter::once(annual).chain(inside.iter().copied())) {
        return Ok(None);
    }
    stable_sort_by(&mut inside, &mut |x: &&PyDict, y: &&PyDict| {
        py_compare(index(x, "end_date")?, index(y, "end_date")?, CompareOp::Lt)
    })?;
    let (low, high) = QUARTER_DURATION_DAYS;
    let mut expected_start = index(annual, "start_date")?.clone();
    for quarter in &inside {
        let start = index(quarter, "start_date")?;
        if !py_eq(start, &expected_start) {
            return Ok(None);
        }
        let end = index(quarter, "end_date")?;
        if !(low..=high).contains(&days_between(end, start)?) {
            return Ok(None);
        }
        expected_start = next_day(end)?;
    }
    if !(low..=high).contains(&days_between(index(annual, "end_date")?, &expected_start)?) {
        return Ok(None);
    }
    if restated_after_quarters(annual, &inside, original)? {
        return Ok(None);
    }
    let annual_value = index(annual, "val")?;
    let mut quarter_values = Vec::with_capacity(3);
    for quarter in &inside {
        match index(quarter, "val") {
            Ok(value) => quarter_values.push(value.clone()),
            Err(missing) => {
                // The generator feeds sum() lazily: earlier additions run first.
                py_sum_values(&quarter_values, semantics)?;
                return Err(missing);
            }
        }
    }
    let value = py_sub(annual_value, &py_sum_values(&quarter_values, semantics)?)?;
    let unit = get(annual, "unit");
    let unit = if unit.truthy() { unit.clone() } else { PyValue::str("USD") };
    let mut sources = Vec::with_capacity(4);
    for source in std::iter::once(annual).chain(inside.iter().copied()) {
        let mut budget = SNAPSHOT_BUDGET;
        match snapshot_dict(source, &unit, 0, &mut budget) {
            Ok(snapshot) => sources.push(PyValue::Dict(snapshot)),
            Err(error) if error.kind == PyErrorKind::ValueError => return Ok(None),
            Err(error) => return Err(error),
        }
    }
    let mut result = PyDict::default();
    result.insert("concept".into(), index(annual, "concept")?.clone());
    result.insert("val".into(), value);
    result.insert("start_date".into(), expected_start);
    result.insert("end_date".into(), index(annual, "end_date")?.clone());
    result.insert("frame".into(), PyValue::None);
    result.insert("form".into(), get(annual, "form").clone());
    result.insert("filed".into(), get(annual, "filed").clone());
    result.insert("accession".into(), get(annual, "accession").clone());
    result.insert("primary_doc".into(), get(annual, "primary_doc").clone());
    result.insert("derivation_sources".into(), PyValue::List(sources));
    result.insert("derived".into(), PyValue::Bool(true));
    Ok(Some(result))
}

#[cfg(test)]
mod tests {
    use super::*;
    use rust_decimal::Decimal;
    use std::str::FromStr;

    fn date(text: &str) -> PyValue {
        PyValue::Date(Date::parse_iso_strict(text).unwrap())
    }

    /// tests/test_facts_logic.py::row
    fn row(end: &str, val: f64, start: Option<&str>, frame: Option<&str>, filed: Option<&str>, concept: &str) -> PyDict {
        let mut row = PyDict::default();
        row.insert("concept".into(), PyValue::str(concept));
        row.insert("val".into(), PyValue::Float(val));
        row.insert("start_date".into(), start.map_or(PyValue::None, date));
        row.insert("end_date".into(), date(end));
        row.insert("frame".into(), frame.map_or(PyValue::None, PyValue::str));
        row.insert("filed".into(), filed.map_or(PyValue::None, date));
        row.insert("form".into(), PyValue::str("10-Q"));
        row.insert("accession".into(), PyValue::str("acc"));
        row
    }

    // tests/test_facts_logic.py::test_bank_net_revenues_count_as_revenue_without_outranking_standard_tags
    #[test]
    fn bank_net_revenues_do_not_outrank_standard_tags() {
        let concepts = [
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "RevenuesNetOfInterestExpense",
        ];
        let standard = row("2026-06-30", 90.0, None, Some("CY2026Q2"), None, "Revenues");
        let bank = row("2026-06-30", 94.0, None, Some("CY2026Q2"), None, "RevenuesNetOfInterestExpense");
        let picked = pick_canonical(&[bank, standard], Some(&concepts)).unwrap();
        assert_eq!(get(&picked[0], "concept").as_str(), Some("Revenues"));
    }

    // tests/test_facts_logic.py::test_framed_occurrence_beats_a_later_filed_comparative
    #[test]
    fn framed_occurrence_beats_a_later_filed_comparative() {
        let original = row("2026-06-27", 94.0, None, Some("CY2026Q2"), Some("2026-07-31"), "Revenues");
        let comparative = row("2026-06-27", 94.0, None, None, Some("2026-10-30"), "Revenues");
        let picked = pick_canonical(&[comparative, original], None).unwrap();
        assert_eq!(picked.len(), 1);
        assert_eq!(get(&picked[0], "frame").as_str(), Some("CY2026Q2"));
    }

    // tests/test_facts_logic.py::test_without_a_frame_the_most_recently_filed_wins
    #[test]
    fn without_a_frame_the_most_recently_filed_wins() {
        let early = row("2026-06-27", 93.9, None, None, Some("2026-07-31"), "Revenues");
        let restated = row("2026-06-27", 94.1, None, None, Some("2026-10-30"), "Revenues");
        assert_eq!(get(&pick_canonical(&[early, restated], None).unwrap()[0], "val"), &PyValue::Float(94.1));
    }

    // tests/test_facts_logic.py::test_distinct_period_ends_all_survive_newest_first
    #[test]
    fn distinct_period_ends_all_survive_newest_first() {
        let rows = [
            row("2026-03-28", 100.0, None, None, None, "Revenues"),
            row("2026-06-27", 100.0, None, None, None, "Revenues"),
            row("2025-12-27", 100.0, None, None, None, "Revenues"),
        ];
        let ends: Vec<_> = pick_canonical(&rows, None).unwrap().iter().map(|r| get(r, "end_date").clone()).collect();
        assert_eq!(ends, vec![date("2026-06-27"), date("2026-03-28"), date("2025-12-27")]);
    }

    // tests/test_fact_identity.py::test_preferred_alias_wins_even_when_secondary_alias_is_framed_and_newer
    // and ::test_alias_ties_are_broken_by_frame_then_filed_date
    #[test]
    fn alias_rank_then_frame_then_filed() {
        let concepts = ["NetIncomeLoss", "ProfitLoss"];
        let preferred = row("2026-03-31", 10.0, Some("2026-01-01"), None, Some("2026-04-20"), "NetIncomeLoss");
        let secondary = row("2026-03-31", 11.0, Some("2026-01-01"), Some("CY2026Q1"), Some("2026-04-30"), "ProfitLoss");
        let picked = pick_canonical(&[secondary, preferred], Some(&concepts)).unwrap();
        assert_eq!(get(&picked[0], "concept").as_str(), Some("NetIncomeLoss"));
        let older_framed = row("2026-03-31", 10.0, Some("2026-01-01"), Some("CY2026Q1"), Some("2026-04-20"), "Revenues");
        let newer_unframed = row("2026-03-31", 11.0, Some("2026-01-01"), None, Some("2026-05-20"), "Revenues");
        let picked = pick_canonical(&[newer_unframed, older_framed], Some(&["Revenues"])).unwrap();
        assert_eq!(get(&picked[0], "frame").as_str(), Some("CY2026Q1"));
    }

    #[test]
    fn exact_ties_keep_input_order_like_a_stable_reverse_sort() {
        let mut first = row("2026-03-31", 1.0, None, None, None, "Revenues");
        first.insert("tag".into(), PyValue::str("first"));
        let second = row("2026-03-31", 2.0, None, None, None, "Revenues");
        let picked = pick_canonical(&[first, second], None).unwrap();
        assert_eq!(get(&picked[0], "tag").as_str(), Some("first"));
    }

    fn apple_like_annual() -> PyDict {
        row("2025-09-27", 400.0, Some("2024-09-29"), None, None, "Revenues")
    }

    // tests/test_facts_logic.py::test_q4_is_full_year_minus_the_three_quarters_inside_it
    #[test]
    fn q4_is_full_year_minus_the_three_quarters_inside_it() {
        let quarters = [
            row("2024-12-28", 120.0, Some("2024-09-29"), None, None, "Revenues"),
            row("2025-03-29", 95.0, Some("2024-12-29"), None, None, "Revenues"),
            row("2025-06-28", 90.0, Some("2025-03-30"), None, None, "Revenues"),
        ];
        let q4 = derive_q4(&apple_like_annual(), &quarters, None).unwrap().unwrap();
        assert_eq!(get(&q4, "val"), &PyValue::Float(95.0));
        assert_eq!(get(&q4, "end_date"), &date("2025-09-27"));
        assert_eq!(get(&q4, "start_date"), &date("2025-06-29"));
        assert_eq!(get(&q4, "derived"), &PyValue::Bool(true));
    }

    // tests/test_facts_logic.py::test_q4_is_not_derived_when_a_quarter_is_missing
    #[test]
    fn q4_is_not_derived_when_a_quarter_is_missing() {
        let only_two = [
            row("2024-12-28", 120.0, Some("2024-09-29"), None, None, "Revenues"),
            row("2025-03-29", 95.0, Some("2024-12-29"), None, None, "Revenues"),
        ];
        assert_eq!(derive_q4(&apple_like_annual(), &only_two, None).unwrap(), None);
    }

    // tests/test_facts_logic.py::test_quarters_from_another_fiscal_year_do_not_leak_into_q4
    #[test]
    fn quarters_from_another_fiscal_year_do_not_leak_into_q4() {
        let quarters = [
            row("2024-06-29", 80.0, Some("2024-03-31"), None, None, "Revenues"),
            row("2024-12-28", 120.0, Some("2024-09-29"), None, None, "Revenues"),
            row("2025-03-29", 95.0, Some("2024-12-29"), None, None, "Revenues"),
            row("2025-06-28", 90.0, Some("2025-03-30"), None, None, "Revenues"),
        ];
        let q4 = derive_q4(&apple_like_annual(), &quarters, None).unwrap().unwrap();
        assert_eq!(get(&q4, "val"), &PyValue::Float(95.0));
    }

    /// GPN's shape (S4.9): the year was restated in a 10-K filed after its
    /// quarters, which keep the earlier presentation.
    fn restated_year() -> (PyDict, PyDict, [PyDict; 3]) {
        let annual = row("2024-12-31", 7_736.0, Some("2024-01-01"), None, Some("2026-02-20"), "Revenues");
        let original = row("2024-12-31", 10_106.0, Some("2024-01-01"), None, Some("2025-02-13"), "Revenues");
        let quarters = [
            row("2024-03-31", 2_420.0, Some("2024-01-01"), None, Some("2025-04-30"), "Revenues"),
            row("2024-06-30", 2_570.0, Some("2024-04-01"), None, Some("2025-07-30"), "Revenues"),
            row("2024-09-30", 1_998.0, Some("2024-07-01"), None, Some("2025-10-30"), "Revenues"),
        ];
        (annual, original, quarters)
    }

    // tests/test_restated_fourth_quarter.py::test_a_year_restated_after_its_quarters_withholds_the_derived_fourth_quarter
    #[test]
    fn a_year_restated_after_its_quarters_withholds_the_derived_fourth_quarter() {
        let (annual, original, quarters) = restated_year();
        assert_eq!(derive_q4(&annual, &quarters, Some(&original)).unwrap(), None);
        let inside: Vec<&PyDict> = quarters.iter().collect();
        assert!(restated_after_quarters(&annual, &inside, Some(&original)).unwrap());
    }

    // tests/test_restated_fourth_quarter.py::test_a_year_equal_to_its_original_amount_still_derives_the_fourth_quarter
    #[test]
    fn a_year_equal_to_its_original_amount_still_derives_the_fourth_quarter() {
        let (annual, _original, quarters) = restated_year();
        let same = row("2024-12-31", 7_736.0, Some("2024-01-01"), None, Some("2025-02-13"), "Revenues");
        let q4 = derive_q4(&annual, &quarters, Some(&same)).unwrap().unwrap();
        assert_eq!(get(&q4, "val"), &PyValue::Float(748.0));
    }

    // tests/test_restated_fourth_quarter.py::test_quarters_restated_in_the_same_filing_as_the_year_still_derive_the_fourth_quarter
    #[test]
    fn quarters_restated_in_the_same_filing_as_the_year_still_derive_the_fourth_quarter() {
        let (annual, original, mut quarters) = restated_year();
        for quarter in quarters.iter_mut() {
            quarter.insert("filed".into(), date("2026-02-20"));
        }
        let q4 = derive_q4(&annual, &quarters, Some(&original)).unwrap().unwrap();
        assert_eq!(get(&q4, "val"), &PyValue::Float(748.0));
    }

    // tests/test_restated_fourth_quarter.py::test_without_an_original_row_the_fourth_quarter_is_derived_as_before
    #[test]
    fn without_an_original_row_the_fourth_quarter_is_derived_as_before() {
        let (annual, _original, quarters) = restated_year();
        let q4 = derive_q4(&annual, &quarters, None).unwrap().unwrap();
        assert_eq!(get(&q4, "val"), &PyValue::Float(748.0));
    }

    fn decimal(text: &str) -> PyValue {
        PyValue::Decimal(PyDecimal::Finite(Decimal::from_str(text).unwrap()))
    }

    /// tests/test_source_provenance.py::ytd_rows (Decimal lane)
    fn ytd_rows() -> Vec<PyDict> {
        [("2025-03-31", "10"), ("2025-06-30", "35"), ("2025-09-30", "77"), ("2025-12-31", "140")]
            .iter()
            .enumerate()
            .map(|(position, (end, value))| {
                let index = position + 1;
                let mut row = PyDict::default();
                row.insert("concept".into(), PyValue::str("Revenues"));
                row.insert("unit".into(), PyValue::str("USD"));
                row.insert("val".into(), decimal(value));
                row.insert("start_date".into(), date("2025-01-01"));
                row.insert("end_date".into(), date(end));
                row.insert("filed".into(), date("2026-02-15"));
                row.insert("form".into(), PyValue::str(if index == 4 { "10-K" } else { "10-Q" }));
                row.insert("accession".into(), PyValue::str(format!("0000000001-25-00000{index}")));
                row.insert("primary_doc".into(), PyValue::str(format!("source-{index}.htm")));
                row
            })
            .collect()
    }

    // tests/test_source_provenance.py::test_q4_cannot_be_calculated_when_the_remaining_period_is_not_a_quarter
    // (shape: three contiguous quarters, then an annual that ends too early)
    #[test]
    fn decimal_q4_subtracts_exactly_and_rejects_a_short_remainder() {
        let rows = ytd_rows();
        let quarter = |start: &str, end: &str, value: &str| {
            let mut q = rows[0].clone();
            q.insert("start_date".into(), date(start));
            q.insert("end_date".into(), date(end));
            q.insert("val".into(), decimal(value));
            q
        };
        let quarters = [
            quarter("2025-01-01", "2025-03-31", "10"),
            quarter("2025-04-01", "2025-06-30", "25"),
            quarter("2025-07-01", "2025-09-30", "42"),
        ];
        let q4 = derive_q4(&rows[3], &quarters, None).unwrap().unwrap();
        assert_eq!(get(&q4, "val"), &decimal("63"));
        let mut short = rows[3].clone();
        short.insert("end_date".into(), date("2025-11-01"));
        assert_eq!(derive_q4(&short, &quarters, None).unwrap(), None);
    }

    // tests/test_source_provenance.py::test_deep_source_graphs_are_bounded_before_serialization
    #[test]
    fn deep_source_graphs_are_bounded() {
        let leaf = source_snapshot(&PyValue::Dict(ytd_rows()[0].clone()), Some(&PyValue::str("USD"))).unwrap();
        let mut zero = leaf.clone();
        zero.insert("value".into(), PyValue::Int(0));
        let mut source = leaf.clone();
        for _ in 0..18 {
            let mut next = leaf.clone();
            next.insert("derived".into(), PyValue::Bool(true));
            next.insert("derivation_sources".into(), PyValue::List(vec![PyValue::Dict(source), PyValue::Dict(zero.clone())]));
            source = next;
        }
        let error = source_snapshot(&PyValue::Dict(source), Some(&PyValue::str("USD"))).unwrap_err();
        assert!(error.message.contains("bound"));
    }

    // tests/test_ttm_periods.py::test_actual_noncalendar_52_and_53_week_dates_determine_the_trailing_window
    // and ::test_unverified_quarter_windows_cannot_become_trailing_years
    fn cells(lengths: [i64; 4]) -> Vec<PyValue> {
        let mut cursor = Date::new(2025, 4, 1).unwrap();
        let mut out = Vec::new();
        for (position, length) in lengths.iter().enumerate() {
            let end = cursor.add_days(length - 1).unwrap();
            let mut cell = PyDict::default();
            cell.insert("start".into(), PyValue::Str(cursor.isoformat()));
            cell.insert("end".into(), PyValue::Str(end.isoformat()));
            cell.insert("value".into(), PyValue::Int(position as i128 + 1));
            cell.insert("unit".into(), PyValue::str("USD"));
            cell.insert("concept".into(), PyValue::str("NetIncomeLoss"));
            cell.insert("evidence_id".into(), PyValue::Str(format!("F{}", position + 1)));
            out.push(PyValue::Dict(cell));
            cursor = end.add_days(1).unwrap();
        }
        out
    }

    #[test]
    fn real_52_and_53_week_quarters_determine_the_trailing_window() {
        for lengths in [[91, 91, 91, 91], [98, 91, 91, 91], [91, 92, 92, 90]] {
            let window = cells(lengths);
            let first = window[0].as_dict().unwrap()["start"].as_str().unwrap().to_string();
            let last = window[3].as_dict().unwrap()["end"].as_str().unwrap().to_string();
            assert_eq!(trailing_window(&window).unwrap(), Some((first, last)));
        }
    }

    #[test]
    fn unverified_quarter_windows_cannot_become_trailing_years() {
        let set = |cells: &mut Vec<PyValue>, position: usize, key: &str, value: PyValue| {
            if let PyValue::Dict(cell) = &mut cells[position] {
                cell.insert(key.into(), value);
            }
        };
        let shifted = |days: i64| {
            let mut window = cells([91; 4]);
            let start = Date::parse_iso_strict(window[1].as_dict().unwrap()["start"].as_str().unwrap()).unwrap();
            set(&mut window, 1, "start", PyValue::Str(start.add_days(days).unwrap().isoformat()));
            window
        };
        let mut cases: Vec<Vec<PyValue>> = vec![shifted(1), shifted(-1)];
        let mut missing_start = cells([91; 4]);
        set(&mut missing_start, 0, "start", PyValue::None);
        cases.push(missing_start);
        let mut reversed = cells([91; 4]);
        reversed.reverse();
        cases.push(reversed);
        let mut missing_quarter = cells([91; 4]);
        missing_quarter.pop();
        cases.push(missing_quarter);
        for (key, value) in [
            ("unit", PyValue::str("EUR")),
            ("unit", PyValue::None),
            ("concept", PyValue::str("ProfitLoss")),
            ("value", PyValue::Bool(true)),
            ("value", PyValue::Float(f64::INFINITY)),
            ("start", PyValue::str("20250401")),
        ] {
            let mut window = cells([91; 4]);
            set(&mut window, 0, key, value);
            cases.push(window);
        }
        let mut unknown_scope = cells([91; 4]);
        set(&mut unknown_scope, 0, "concept", PyValue::str("IssuerUnknownEarnings"));
        set(&mut unknown_scope, 0, "earnings_scope", PyValue::str("unknown"));
        cases.push(unknown_scope);
        for case in cases {
            assert_eq!(trailing_window(&case).unwrap(), None);
        }
    }

    #[test]
    fn trailing_year_start_accepts_compact_dates_and_returns_the_text_given() {
        let ranges = [
            (Some("20250401"), Some("2025-06-30")),
            (Some("2025-07-01"), Some("2025-09-30")),
            (Some("2025-10-01"), Some("2025-12-31")),
            (Some("2026-01-01"), Some("2026-03-31")),
        ];
        assert_eq!(trailing_year_start(&ranges).unwrap().as_deref(), Some("20250401"));
        let mut gap = ranges;
        gap[2].0 = Some("2025-10-02");
        assert_eq!(trailing_year_start(&gap).unwrap(), None);
    }
}
