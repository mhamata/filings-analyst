//! PyO3 bindings for `fa-core`: the `fa_core_native` extension module that
//! `fa/core_backend.py` dispatches to when `FA_CORE=rust` or `FA_CORE=shadow`.
//! See docs/rust/PHASE1-SPEC.md ("The FA_CORE switch").
//!
//! Boundary contract (direct object conversion, no JSON in between):
//! - Arguments become `fa_core::PyValue` only when the conversion is exact:
//!   `None`, `bool`, `int` (|n| < 2^127), `float`, `str`, `datetime.date`,
//!   `decimal.Decimal` (only when `fa-core` prints it back identically), `list`,
//!   and `dict` with `str` keys. Exact types only: a subclass (`datetime`
//!   is a `date` subclass, `IntEnum` an `int` subclass) is not converted.
//! - A dict that repeats one of its own ancestors becomes
//!   `PyValue::AncestorRef`, which is how `fa-core` models Python's `id()`
//!   cycle checks. A list that contains itself is not converted.
//! - A tuple becomes a list only where the Python function merely iterates
//!   it (named per function below). Elsewhere `isinstance(x, list)`, `==` and
//!   `repr` tell tuples from lists, so a tuple there is not converted.
//! - Anything not converted, and every `fa-core` `Unsupported` result, raises
//!   `fa_core_native.Unsupported`: the caller must use the Python function.
//! - Results are built as the exact Python types the Python function returns
//!   (tuple vs list, `datetime.date`, `Decimal`). Where Python returns one of
//!   its arguments (`pick_canonical`'s rows, `trailing_year_start`'s start),
//!   the same object is returned.
//! - Other `fa-core` errors raise the same Python exception class.

use std::sync::atomic::{AtomicBool, Ordering};

use pyo3::create_exception;
use pyo3::exceptions::{
    PyAttributeError, PyException, PyIndexError, PyKeyError, PyOverflowError, PyTypeError, PyValueError,
    PyZeroDivisionError,
};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyNone, PyString, PyTuple, PyType};

use fa_core::value::PyDict as CoreDict;
use fa_core::valuation::EvToEbitdaArgs;
use fa_core::{fiscal, labels, ops, periods, valuation};
use fa_core::{Date, PyDecimal, PyError as CoreError, PyErrorKind, PyValue, SumSemantics};

create_exception!(
    fa_core_native,
    Unsupported,
    PyException,
    "The input is outside what the Rust core represents exactly; use the Python implementation."
);

static DATE_TYPE: PyOnceLock<Py<PyType>> = PyOnceLock::new();
static DECIMAL_TYPE: PyOnceLock<Py<PyType>> = PyOnceLock::new();
static ILLEGAL_MONTH_ERROR: PyOnceLock<Py<PyType>> = PyOnceLock::new();
static INVALID_OPERATION: PyOnceLock<Py<PyType>> = PyOnceLock::new();

/// Which CPython `sum()` to reproduce: `true` for 3.12, `false` for 3.13+.
/// Set from the running interpreter at import; `set_sum_semantics` overrides.
static SUM_PY312: AtomicBool = AtomicBool::new(false);

/// Deepest argument nesting converted (deeper inputs use Python).
const MAX_DEPTH: usize = 512;
/// Most argument nodes converted in one call (shared objects count each time).
const MAX_NODES: usize = 4_000_000;

/// Functions this module binds, by the name `fa/core_backend.py` dispatches.
const BOUND: [&str; 17] = [
    "fiscal_year_end_month",
    "nominal_year_month",
    "fiscal_label",
    "in_fiscal_quarter",
    "in_fiscal_year",
    "label_is_calendar",
    "fiscal_year_bounds",
    "parse_label",
    "year_ago_label",
    "prior_quarter_label",
    "recompute",
    "trailing_window",
    "trailing_year_start",
    "pick_canonical",
    "derive_q4",
    "ev_to_ebitda",
    "analyze",
];

fn sum_semantics() -> SumSemantics {
    if SUM_PY312.load(Ordering::Relaxed) {
        SumSemantics::Py312
    } else {
        SumSemantics::Py314
    }
}

fn unsupported(reason: impl Into<String>) -> PyErr {
    Unsupported::new_err(reason.into())
}

// ------------------------------------------------------------ errors --

fn class_error(py: Python<'_>, cell: &PyOnceLock<Py<PyType>>, module: &str, name: &str, message: String) -> PyErr {
    match cell.import(py, module, name).and_then(|class| class.call1((message,))) {
        Ok(instance) => PyErr::from_value(instance),
        Err(error) => error,
    }
}

/// The Python exception `fa-core` says the Python code would raise.
fn raise(py: Python<'_>, error: CoreError) -> PyErr {
    let message = error.message;
    #[allow(unreachable_patterns)]
    match error.kind {
        PyErrorKind::KeyError => PyKeyError::new_err(message),
        PyErrorKind::TypeError => PyTypeError::new_err(message),
        PyErrorKind::ValueError => PyValueError::new_err(message),
        PyErrorKind::IndexError => PyIndexError::new_err(message),
        PyErrorKind::AttributeError => PyAttributeError::new_err(message),
        PyErrorKind::ZeroDivisionError => PyZeroDivisionError::new_err(message),
        PyErrorKind::OverflowError => PyOverflowError::new_err(message),
        PyErrorKind::IllegalMonthError => class_error(py, &ILLEGAL_MONTH_ERROR, "calendar", "IllegalMonthError", message),
        PyErrorKind::InvalidOperation => class_error(py, &INVALID_OPERATION, "decimal", "InvalidOperation", message),
        PyErrorKind::Unsupported => unsupported(message),
        // A class added to fa-core later is not mapped yet: use Python.
        _ => unsupported(format!("unmapped fa-core error: {message}")),
    }
}

fn core<T>(py: Python<'_>, result: fa_core::PyResult<T>) -> PyResult<T> {
    result.map_err(|error| raise(py, error))
}

// -------------------------------------------------- Python -> PyValue --

struct Converter<'py> {
    py: Python<'py>,
    date: Bound<'py, PyType>,
    decimal: Bound<'py, PyType>,
    ancestors: Vec<*mut pyo3::ffi::PyObject>,
    nodes: usize,
}

fn text(value: &Bound<'_, PyString>) -> PyResult<String> {
    // A lone surrogate cannot become a Rust string.
    value.to_str().map(str::to_owned).map_err(|_| unsupported("string with a lone surrogate"))
}

impl<'py> Converter<'py> {
    fn new(py: Python<'py>) -> PyResult<Self> {
        Ok(Self {
            py,
            date: DATE_TYPE.import(py, "datetime", "date")?.clone(),
            decimal: DECIMAL_TYPE.import(py, "decimal", "Decimal")?.clone(),
            ancestors: Vec::new(),
            nodes: 0,
        })
    }

    /// Strict conversion: a tuple is not a list.
    fn value(&mut self, obj: &Bound<'_, PyAny>) -> PyResult<PyValue> {
        self.nodes += 1;
        if self.nodes > MAX_NODES {
            return Err(unsupported("argument graph too large"));
        }
        if obj.is_none() {
            return Ok(PyValue::None);
        }
        if let Ok(flag) = obj.cast_exact::<PyBool>() {
            return Ok(PyValue::Bool(flag.is_true()));
        }
        if obj.is_exact_instance_of::<PyInt>() {
            return obj.extract::<i128>().map(PyValue::Int).map_err(|_| unsupported("int beyond i128"));
        }
        if let Ok(number) = obj.cast_exact::<PyFloat>() {
            return Ok(PyValue::Float(number.value()));
        }
        if let Ok(string) = obj.cast_exact::<PyString>() {
            return text(string).map(PyValue::Str);
        }
        if let Ok(dict) = obj.cast_exact::<PyDict>() {
            return self.dict(dict, None);
        }
        if let Ok(list) = obj.cast_exact::<PyList>() {
            let pointer = obj.as_ptr();
            if self.ancestors.contains(&pointer) {
                return Err(unsupported("a list that contains itself"));
            }
            self.enter(pointer)?;
            let items = list.iter().map(|item| self.value(&item)).collect::<PyResult<Vec<_>>>()?;
            self.ancestors.pop();
            return Ok(PyValue::List(items));
        }
        let kind = obj.get_type();
        if kind.as_ptr() == self.date.as_ptr() {
            return self.date_value(obj).map(PyValue::Date);
        }
        if kind.as_ptr() == self.decimal.as_ptr() {
            return decimal_value(obj).map(PyValue::Decimal);
        }
        Err(unsupported(format!("argument of type {}", kind.name().map(|n| n.to_string()).unwrap_or_default())))
    }

    fn enter(&mut self, pointer: *mut pyo3::ffi::PyObject) -> PyResult<()> {
        if self.ancestors.len() >= MAX_DEPTH {
            return Err(unsupported("argument nesting too deep"));
        }
        self.ancestors.push(pointer);
        Ok(())
    }

    /// A dict, every key or only `keys` (the keys a function reads).
    fn dict(&mut self, dict: &Bound<'_, PyDict>, keys: Option<&[&str]>) -> PyResult<PyValue> {
        let pointer = dict.as_ptr();
        if self.ancestors.contains(&pointer) {
            return Ok(PyValue::AncestorRef);
        }
        self.enter(pointer)?;
        let mut out = CoreDict::with_capacity(keys.map_or(dict.len(), <[&str]>::len));
        for (key, value) in dict.iter() {
            let Ok(key) = key.cast_exact::<PyString>() else {
                return Err(unsupported("dict key that is not a str"));
            };
            let key = key.to_str().map_err(|_| unsupported("string with a lone surrogate"))?;
            if keys.is_some_and(|wanted| !wanted.contains(&key)) {
                continue;
            }
            let key = key.to_owned();
            let value = self.value(&value)?;
            out.insert(key, value);
        }
        self.ancestors.pop();
        Ok(PyValue::Dict(out))
    }

    /// A dict argument (`Unsupported` for anything else).
    fn dict_arg(&mut self, obj: &Bound<'_, PyAny>, keys: Option<&[&str]>) -> PyResult<CoreDict> {
        let Ok(dict) = obj.cast_exact::<PyDict>() else {
            return Err(unsupported("argument is not a dict"));
        };
        match self.dict(dict, keys)? {
            PyValue::Dict(dict) => Ok(dict),
            _ => Err(unsupported("argument is not a dict")),
        }
    }

    /// A list or tuple the Python function only iterates, as a list.
    fn iterated(&mut self, obj: &Bound<'_, PyAny>) -> PyResult<PyValue> {
        if obj.is_exact_instance_of::<PyTuple>() {
            let members = items(obj)?;
            return members.iter().map(|item| self.value(item)).collect::<PyResult<Vec<_>>>().map(PyValue::List);
        }
        self.value(obj)
    }

    /// A scalar argument (containers use Python: `str()` of them is not modelled).
    fn scalar(&mut self, obj: &Bound<'_, PyAny>) -> PyResult<PyValue> {
        match self.value(obj)? {
            PyValue::List(_) | PyValue::Dict(_) | PyValue::AncestorRef => Err(unsupported("container argument")),
            value => Ok(value),
        }
    }

    fn date_value(&self, obj: &Bound<'_, PyAny>) -> PyResult<Date> {
        let py = self.py;
        let year: i64 = obj.getattr(intern!(py, "year"))?.extract()?;
        let month: i64 = obj.getattr(intern!(py, "month"))?.extract()?;
        let day: i64 = obj.getattr(intern!(py, "day"))?.extract()?;
        Date::new(year, month, day).map_err(|_| unsupported("date outside the core's range"))
    }

    /// An exact `datetime.date` argument.
    fn date_arg(&self, obj: &Bound<'_, PyAny>) -> PyResult<Date> {
        if obj.get_type().as_ptr() != self.date.as_ptr() {
            return Err(unsupported("argument is not a datetime.date"));
        }
        self.date_value(obj)
    }
}

/// The items of a list or tuple the Python function only iterates.
fn items<'a>(obj: &Bound<'a, PyAny>) -> PyResult<Vec<Bound<'a, PyAny>>> {
    if let Ok(list) = obj.cast_exact::<PyList>() {
        return Ok(list.iter().collect());
    }
    if let Ok(tuple) = obj.cast_exact::<PyTuple>() {
        return Ok(tuple.iter().collect());
    }
    Err(unsupported("argument is not a list or tuple"))
}

fn decimal_value(obj: &Bound<'_, PyAny>) -> PyResult<PyDecimal> {
    let printed = obj.str()?;
    let printed = printed.to_str()?;
    let value = PyDecimal::parse(printed).map_err(|_| unsupported("Decimal outside the core's exact range"))?;
    // Only a value fa-core prints back identically is exact.
    if value.to_py_string() != printed {
        return Err(unsupported("Decimal outside the core's exact range"));
    }
    Ok(value)
}

/// An `int` (or `bool`) argument the Python code uses in arithmetic.
fn int_arg(obj: &Bound<'_, PyAny>) -> PyResult<i64> {
    if let Ok(flag) = obj.cast_exact::<PyBool>() {
        return Ok(i64::from(flag.is_true()));
    }
    if obj.is_exact_instance_of::<PyInt>() {
        return obj.extract::<i64>().map_err(|_| unsupported("int beyond i64"));
    }
    Err(unsupported("argument is not an int"))
}

// -------------------------------------------------- PyValue -> Python --

fn object<'py>(conv: &Converter<'py>, value: &PyValue) -> PyResult<Bound<'py, PyAny>> {
    let py = conv.py;
    Ok(match value {
        PyValue::None => PyNone::get(py).to_owned().into_any(),
        PyValue::Bool(flag) => PyBool::new(py, *flag).to_owned().into_any(),
        PyValue::Int(number) => (*number).into_pyobject(py)?.into_any(),
        PyValue::Float(number) => PyFloat::new(py, *number).into_any(),
        PyValue::Decimal(number) => conv.decimal.call1((number.to_py_string(),))?,
        PyValue::Str(string) => PyString::new(py, string).into_any(),
        PyValue::Date(date) => date_object(conv, *date)?,
        PyValue::List(items) => {
            let items = items.iter().map(|item| object(conv, item)).collect::<PyResult<Vec<_>>>()?;
            PyList::new(py, items)?.into_any()
        }
        PyValue::Dict(dict) => dict_object(conv, dict)?.into_any(),
        PyValue::AncestorRef => return Err(unsupported("cyclic result")),
    })
}

fn dict_object<'py>(conv: &Converter<'py>, dict: &CoreDict) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(conv.py);
    for (key, value) in dict {
        out.set_item(key, object(conv, value)?)?;
    }
    Ok(out)
}

fn date_object<'py>(conv: &Converter<'py>, date: Date) -> PyResult<Bound<'py, PyAny>> {
    conv.date.call1((date.year(), date.month(), date.day()))
}

// ------------------------------------------------------- fa/fiscal.py --

/// `fiscal.fiscal_year_end_month(mmdd)`.
#[pyfunction]
fn fiscal_year_end_month(py: Python<'_>, mmdd: &Bound<'_, PyAny>) -> PyResult<Option<u32>> {
    let mut conv = Converter::new(py)?;
    let mmdd = conv.scalar(mmdd)?;
    core(py, fiscal::fiscal_year_end_month_py(&mmdd))
}

/// `fiscal.nominal_year_month(period_end)`.
#[pyfunction]
fn nominal_year_month(py: Python<'_>, period_end: &Bound<'_, PyAny>) -> PyResult<(i64, i64)> {
    let conv = Converter::new(py)?;
    Ok(fiscal::nominal_year_month(conv.date_arg(period_end)?))
}

/// `fiscal.fiscal_label(period_end, year_end_month)`.
#[pyfunction]
fn fiscal_label(py: Python<'_>, period_end: &Bound<'_, PyAny>, year_end_month: &Bound<'_, PyAny>) -> PyResult<(i64, i64)> {
    let conv = Converter::new(py)?;
    Ok(fiscal::fiscal_label(conv.date_arg(period_end)?, int_arg(year_end_month)?))
}

/// `fiscal.in_fiscal_quarter(period_end, year_end_month, fiscal_year, quarter)`.
#[pyfunction]
fn in_fiscal_quarter(
    py: Python<'_>,
    period_end: &Bound<'_, PyAny>,
    year_end_month: &Bound<'_, PyAny>,
    fiscal_year: &Bound<'_, PyAny>,
    quarter: &Bound<'_, PyAny>,
) -> PyResult<bool> {
    let mut conv = Converter::new(py)?;
    let (end, month) = (conv.date_arg(period_end)?, int_arg(year_end_month)?);
    let (year, quarter) = (conv.scalar(fiscal_year)?, conv.scalar(quarter)?);
    core(py, fiscal::in_fiscal_quarter_py(end, month, &year, &quarter))
}

/// `fiscal.in_fiscal_year(period_end, year_end_month, fiscal_year)`.
#[pyfunction]
fn in_fiscal_year(
    py: Python<'_>,
    period_end: &Bound<'_, PyAny>,
    year_end_month: &Bound<'_, PyAny>,
    fiscal_year: &Bound<'_, PyAny>,
) -> PyResult<bool> {
    let mut conv = Converter::new(py)?;
    let (end, month) = (conv.date_arg(period_end)?, int_arg(year_end_month)?);
    let year = conv.scalar(fiscal_year)?;
    core(py, fiscal::in_fiscal_year_py(end, month, &year))
}

/// `fiscal.label_is_calendar(question)`: `question or ""`; a truthy
/// non-string makes Python's `re.search` raise, so Python handles it.
#[pyfunction]
fn label_is_calendar(py: Python<'_>, question: &Bound<'_, PyAny>) -> PyResult<bool> {
    let mut conv = Converter::new(py)?;
    match conv.value(question)? {
        PyValue::Str(text) => Ok(fiscal::label_is_calendar(Some(&text))),
        other if !other.truthy() => Ok(fiscal::label_is_calendar(None)),
        _ => Err(unsupported("truthy non-string question")),
    }
}

/// `fiscal.fiscal_year_bounds(year_end_month, fiscal_year)` -> `(date, date)`.
#[pyfunction]
fn fiscal_year_bounds<'py>(
    py: Python<'py>,
    year_end_month: &Bound<'py, PyAny>,
    fiscal_year: &Bound<'py, PyAny>,
) -> PyResult<(Bound<'py, PyAny>, Bound<'py, PyAny>)> {
    let mut conv = Converter::new(py)?;
    let (month, year) = (conv.scalar(year_end_month)?, conv.scalar(fiscal_year)?);
    let (start, end) = core(py, fiscal::fiscal_year_bounds_py(&month, &year))?;
    Ok((date_object(&conv, start)?, date_object(&conv, end)?))
}

// ------------------------------------------- fa/analytics.py helpers --

/// `analytics.parse_label(label)`.
#[pyfunction]
fn parse_label(py: Python<'_>, label: &Bound<'_, PyAny>) -> PyResult<Option<(i64, Option<u8>)>> {
    let label = Converter::new(py)?.value(label)?;
    core(py, labels::parse_label_py(&label))
}

/// `analytics.year_ago_label(label)`.
#[pyfunction]
fn year_ago_label(py: Python<'_>, label: &Bound<'_, PyAny>) -> PyResult<Option<String>> {
    let label = Converter::new(py)?.value(label)?;
    core(py, labels::year_ago_label_py(&label))
}

/// `analytics.prior_quarter_label(label)`.
#[pyfunction]
fn prior_quarter_label(py: Python<'_>, label: &Bound<'_, PyAny>) -> PyResult<Option<String>> {
    let label = Converter::new(py)?.value(label)?;
    core(py, labels::prior_quarter_label_py(&label))
}

/// `analytics.recompute(fact, values)`.
///
/// `fa-core` reads only `fact["op"]`, `fact["inputs"]` and `fact["params"]`,
/// and `values[id]` for each id in the inputs, so only those are converted
/// (a derived fact's other fields cannot change the result). `inputs` is only
/// iterated, so a tuple there is a list. A non-string input id could match a
/// non-string key of `values`, which `fa-core` does not model: Python handles it.
#[pyfunction]
fn recompute(py: Python<'_>, fact: &Bound<'_, PyAny>, values: &Bound<'_, PyAny>) -> PyResult<Option<f64>> {
    let mut conv = Converter::new(py)?;
    let Ok(fact) = fact.cast_exact::<PyDict>() else {
        return Err(unsupported("fact is not a dict"));
    };
    let Ok(values) = values.cast_exact::<PyDict>() else {
        return Err(unsupported("values is not a dict"));
    };
    let mut reduced = CoreDict::new();
    for key in ["op", "inputs", "params"] {
        if let Some(value) = fact.get_item(key)? {
            let value = if key == "inputs" { conv.iterated(&value)? } else { conv.value(&value)? };
            reduced.insert(key.to_string(), value);
        }
    }
    let mut wanted = CoreDict::new();
    if let Some(PyValue::List(ids)) = reduced.get("inputs") {
        for id in ids {
            let PyValue::Str(id) = id else {
                return Err(unsupported("input id that is not a str"));
            };
            if wanted.contains_key(id) {
                continue;
            }
            if let Some(value) = values.get_item(id)? {
                let value = conv.value(&value)?;
                wanted.insert(id.clone(), value);
            }
        }
    } else if reduced.get("inputs").is_some_and(PyValue::truthy) {
        // A string or dict of ids: Python iterates it; keep fa-core's view.
        if !matches!(reduced.get("inputs"), Some(PyValue::Str(_) | PyValue::Dict(_))) {
            return Err(unsupported("inputs that are not a list"));
        }
        let ids: Vec<String> = match reduced.get("inputs") {
            Some(PyValue::Str(text)) => text.chars().map(|c| c.to_string()).collect(),
            Some(PyValue::Dict(dict)) => dict.keys().cloned().collect(),
            _ => Vec::new(),
        };
        for id in ids {
            if let Some(value) = values.get_item(&id)? {
                let value = conv.value(&value)?;
                wanted.insert(id, value);
            }
        }
    }
    core(py, ops::recompute(&reduced, &wanted))
}

/// `analytics.trailing_window(cells)`; `cells` is only iterated.
#[pyfunction]
fn trailing_window(py: Python<'_>, cells: &Bound<'_, PyAny>) -> PyResult<Option<(String, String)>> {
    let mut conv = Converter::new(py)?;
    let cell_objects = items(cells)?;
    if cell_objects.len() != 4 {
        return Ok(None);
    }
    let cells = cell_objects.iter().map(|cell| conv.value(cell)).collect::<PyResult<Vec<_>>>()?;
    core(py, periods::trailing_window(&cells))
}

// --------------------------------- api/services/financial_values.py --

/// `financial_values.trailing_year_start(ranges)`: `ranges` and each range
/// are only iterated (unpacked); the result is `ranges[0][0]` itself.
#[pyfunction]
fn trailing_year_start<'py>(py: Python<'py>, ranges: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyAny>>> {
    let mut conv = Converter::new(py)?;
    let range_objects = items(ranges)?;
    if range_objects.len() != 4 {
        return Ok(None);
    }
    let values = range_objects.iter().map(|range| conv.iterated(range)).collect::<PyResult<Vec<_>>>()?;
    match core(py, periods::trailing_year_start_py(&values))? {
        Some(_) => Ok(Some(range_objects[0].get_item(0)?)),
        None => Ok(None),
    }
}

// --------------------------------------------------------- fa/facts.py --

/// The row keys `pick_canonical` reads.
const CANONICAL_KEYS: [&str; 5] = ["end_date", "concept", "frame", "filed", "accession"];

/// `facts.pick_canonical(rows, concepts=None)`: the selected row objects
/// themselves, in Python's order. `rows` and `concepts` are only iterated.
#[pyfunction]
#[pyo3(signature = (rows, concepts=None))]
fn pick_canonical<'py>(
    py: Python<'py>,
    rows: &Bound<'py, PyAny>,
    concepts: Option<&Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyList>> {
    let mut conv = Converter::new(py)?;
    let row_objects = items(rows)?;
    // Only these keys are read (`r[...]`, `r.get(...)`), so look them up directly.
    let names = CANONICAL_KEYS.map(|key| PyString::intern(py, key));
    let mut converted = Vec::with_capacity(row_objects.len());
    for row in &row_objects {
        let Ok(row) = row.cast_exact::<PyDict>() else {
            return Err(unsupported("row is not a dict"));
        };
        let mut fields = CoreDict::with_capacity(CANONICAL_KEYS.len());
        for (key, name) in CANONICAL_KEYS.iter().zip(&names) {
            if let Some(value) = row.get_item(name)? {
                fields.insert((*key).to_string(), conv.value(&value)?);
            }
        }
        converted.push(fields);
    }
    // `concepts or []`
    let names: Vec<String> = match concepts {
        None => Vec::new(),
        Some(value) if !value.is_truthy()? => Vec::new(),
        Some(value) => items(value)?
            .iter()
            .map(|name| match name.cast_exact::<PyString>() {
                Ok(name) => text(name),
                Err(_) => Err(unsupported("concept that is not a str")),
            })
            .collect::<PyResult<Vec<_>>>()?,
    };
    let names: Vec<&str> = names.iter().map(String::as_str).collect();
    let order = core(py, periods::pick_canonical_indices(&converted, Some(&names)))?;
    PyList::new(py, order.into_iter().map(|position| row_objects[position].clone()))
}

/// `facts.derive_q4(annual, quarters, original=None)` with the running interpreter's `sum()`.
#[pyfunction]
#[pyo3(signature = (annual, quarters, original=None))]
fn derive_q4<'py>(
    py: Python<'py>,
    annual: &Bound<'py, PyAny>,
    quarters: &Bound<'py, PyAny>,
    original: Option<&Bound<'py, PyAny>>,
) -> PyResult<Option<Bound<'py, PyDict>>> {
    let mut conv = Converter::new(py)?;
    let annual = conv.dict_arg(annual, None)?;
    let quarter_objects = items(quarters)?;
    let quarters = quarter_objects.iter().map(|row| conv.dict_arg(row, None)).collect::<PyResult<Vec<_>>>()?;
    let original = match original {
        Some(row) if !row.is_none() => Some(conv.dict_arg(row, None)?),
        _ => None,
    };
    match core(py, periods::derive_q4_with(&annual, &quarters, original.as_ref(), sum_semantics()))? {
        Some(row) => Ok(Some(dict_object(&conv, &row)?)),
        None => Ok(None),
    }
}

// ----------------------------------------------------- fa/valuation.py --

/// `valuation.ev_to_ebitda(...)`; `source_filed_dates` is only iterated.
/// `Decimal` amounts use Python (it would return a `Decimal`, `fa-core` a float).
#[pyfunction]
#[pyo3(signature = (
    market_cap, total_debt, cash_and_securities, ttm_ebitda, *, price, currency, observed_on,
    debt_period_end, cash_period_end, ebitda_period_end, sources_complete, source_filed_dates
))]
#[allow(clippy::too_many_arguments)]
fn ev_to_ebitda(
    py: Python<'_>,
    market_cap: &Bound<'_, PyAny>,
    total_debt: &Bound<'_, PyAny>,
    cash_and_securities: &Bound<'_, PyAny>,
    ttm_ebitda: &Bound<'_, PyAny>,
    price: &Bound<'_, PyAny>,
    currency: &Bound<'_, PyAny>,
    observed_on: &Bound<'_, PyAny>,
    debt_period_end: &Bound<'_, PyAny>,
    cash_period_end: &Bound<'_, PyAny>,
    ebitda_period_end: &Bound<'_, PyAny>,
    sources_complete: &Bound<'_, PyAny>,
    source_filed_dates: &Bound<'_, PyAny>,
) -> PyResult<(Option<f64>, Option<&'static str>)> {
    let mut conv = Converter::new(py)?;
    let mut scalar = |obj: &Bound<'_, PyAny>| -> PyResult<PyValue> {
        match conv.scalar(obj)? {
            PyValue::Decimal(_) => Err(unsupported("Decimal valuation input")),
            value => Ok(value),
        }
    };
    let mut args = EvToEbitdaArgs {
        market_cap: scalar(market_cap)?,
        total_debt: scalar(total_debt)?,
        cash_and_securities: scalar(cash_and_securities)?,
        ttm_ebitda: scalar(ttm_ebitda)?,
        price: scalar(price)?,
        currency: scalar(currency)?,
        observed_on: scalar(observed_on)?,
        debt_period_end: scalar(debt_period_end)?,
        cash_period_end: scalar(cash_period_end)?,
        ebitda_period_end: scalar(ebitda_period_end)?,
        sources_complete: scalar(sources_complete)?,
        source_filed_dates: Vec::new(),
    };
    let filed_objects = items(source_filed_dates)?;
    args.source_filed_dates = filed_objects.iter().map(|item| conv.value(item)).collect::<PyResult<Vec<_>>>()?;
    core(py, valuation::ev_to_ebitda_py(&args))
}

// ----------------------------------------------------- fa/analytics.py --
//
// `analytics.analyze` goes straight to `fa_core::analyze_with` (the function
// `analyze_json_with` wraps) with the tables converted object by object, so
// no JSON encoding can blur a date, tuple or Decimal on the way in; the
// running interpreter's semantics choose the NaN movers ordering (S1.2). The
// result is decoded from `Analysis::to_json()`: its fields hold only str, int,
// float, bool, None, lists and dicts, which `tests/test_core_backend.py`
// checks type-exact against Python on every `analytics_*` golden case.

mod analyze_binding {
    use super::*;
    use fa_core::analytics::{analyze_with, ChangeRequest};
    use fa_core::codec;
    use serde_json::Value;

    static ANALYSIS_TYPE: PyOnceLock<Py<PyType>> = PyOnceLock::new();

    const PARAMETERS: [&str; 4] = ["tables", "start", "change", "review"];

    fn json_object<'py>(conv: &Converter<'py>, value: &Value) -> PyResult<Bound<'py, PyAny>> {
        let value = core(conv.py, codec::decode(value))?;
        object(conv, &value)
    }

    /// `analytics.analyze(tables, start=1, change=None, review=False)` ->
    /// `fa.analytics.Analysis` (its `derived` are `DerivedFact.to_dict()` dicts,
    /// as Python returns them). Arguments are bound as Python binds them, so an
    /// explicit `start=None` or a `bool` start (Python prints `DTrue`) uses Python.
    #[pyfunction]
    #[pyo3(signature = (*args, **kwargs))]
    pub fn analyze<'py>(
        py: Python<'py>,
        args: &Bound<'py, PyTuple>,
        kwargs: Option<&Bound<'py, PyDict>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let mut bound: [Option<Bound<'py, PyAny>>; 4] = [None, None, None, None];
        if args.len() > PARAMETERS.len() {
            return Err(PyTypeError::new_err("analyze() takes from 1 to 4 positional arguments"));
        }
        for (slot, value) in bound.iter_mut().zip(args.iter()) {
            *slot = Some(value);
        }
        if let Some(kwargs) = kwargs {
            for (key, value) in kwargs.iter() {
                let key: String = key.extract()?;
                let Some(position) = PARAMETERS.iter().position(|name| *name == key) else {
                    return Err(PyTypeError::new_err(format!("analyze() got an unexpected keyword argument '{key}'")));
                };
                if bound[position].replace(value).is_some() {
                    return Err(PyTypeError::new_err(format!("analyze() got multiple values for argument '{key}'")));
                }
            }
        }
        let [tables, start, change, review] = bound;
        let tables = tables.ok_or_else(|| PyTypeError::new_err("analyze() missing 1 required positional argument: 'tables'"))?;
        let mut conv = Converter::new(py)?;
        let tables = conv.dict_arg(&tables, None)?;
        let start = match start {
            None => 1,
            Some(value) if value.is_exact_instance_of::<PyInt>() => value.extract::<i64>().map_err(|_| unsupported("start beyond i64"))?,
            Some(_) => return Err(unsupported("start that is not an int")),
        };
        let change_text: Option<Vec<String>> = match change {
            None => None,
            Some(value) if value.is_none() => None,
            Some(value) => {
                let parts = items(&value)?;
                if parts.len() != 3 {
                    return Err(unsupported("change that is not three labels"));
                }
                Some(parts.iter().map(|part| match part.cast_exact::<PyString>() {
                    Ok(part) => text(part),
                    Err(_) => Err(unsupported("change label that is not a str")),
                }).collect::<PyResult<Vec<_>>>()?)
            }
        };
        let change = change_text.as_ref().map(|parts| ChangeRequest { line: &parts[0], earlier: &parts[1], later: &parts[2] });
        let review = match review {
            None => false,
            Some(value) => value.is_truthy()?,
        };
        let analysis = core(py, analyze_with(&tables, start, change, review, sum_semantics()))?;
        let Value::Object(fields) = core(py, analysis.to_json())? else {
            return Err(unsupported("analysis did not encode as an object"));
        };
        let kwargs = PyDict::new(py);
        for name in ["derived", "notes", "movers", "headline", "series"] {
            let value = fields.get(name).ok_or_else(|| unsupported(format!("analysis without {name}")))?;
            kwargs.set_item(name, json_object(&conv, value)?)?;
        }
        ANALYSIS_TYPE.import(py, "fa.analytics", "Analysis")?.call((), Some(&kwargs))
    }
}

// ----------------------------------------------------------- module --

/// Choose CPython 3.12 (`(3, 12)`) or 3.13+ `sum()` semantics.
#[pyfunction]
fn set_sum_semantics(version: (u32, u32)) {
    SUM_PY312.store(version < (3, 13), Ordering::Relaxed);
}

/// `"py312"` or `"py314"`: the `sum()` the Q4 derivation reproduces.
#[pyfunction]
fn sum_semantics_name() -> &'static str {
    match sum_semantics() {
        SumSemantics::Py312 => "py312",
        SumSemantics::Py314 => "py314",
    }
}

#[pymodule]
fn fa_core_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let py = m.py();
    SUM_PY312.store(py.version_info() < (3, 13), Ordering::Relaxed);
    m.add("Unsupported", py.get_type::<Unsupported>())?;
    m.add("BOUND", BOUND.to_vec())?;
    m.add_function(wrap_pyfunction!(fiscal_year_end_month, m)?)?;
    m.add_function(wrap_pyfunction!(nominal_year_month, m)?)?;
    m.add_function(wrap_pyfunction!(fiscal_label, m)?)?;
    m.add_function(wrap_pyfunction!(in_fiscal_quarter, m)?)?;
    m.add_function(wrap_pyfunction!(in_fiscal_year, m)?)?;
    m.add_function(wrap_pyfunction!(label_is_calendar, m)?)?;
    m.add_function(wrap_pyfunction!(fiscal_year_bounds, m)?)?;
    m.add_function(wrap_pyfunction!(parse_label, m)?)?;
    m.add_function(wrap_pyfunction!(year_ago_label, m)?)?;
    m.add_function(wrap_pyfunction!(prior_quarter_label, m)?)?;
    m.add_function(wrap_pyfunction!(recompute, m)?)?;
    m.add_function(wrap_pyfunction!(trailing_window, m)?)?;
    m.add_function(wrap_pyfunction!(trailing_year_start, m)?)?;
    m.add_function(wrap_pyfunction!(pick_canonical, m)?)?;
    m.add_function(wrap_pyfunction!(derive_q4, m)?)?;
    m.add_function(wrap_pyfunction!(ev_to_ebitda, m)?)?;
    m.add_function(wrap_pyfunction!(analyze_binding::analyze, m)?)?;
    m.add_function(wrap_pyfunction!(set_sum_semantics, m)?)?;
    m.add_function(wrap_pyfunction!(sum_semantics_name, m)?)?;
    Ok(())
}
