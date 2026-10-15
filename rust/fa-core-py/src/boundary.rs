//! The coarse boundary for `analytics.analyze` and `analytics.ttm_facts`
//! (docs/rust/PHASE-5-SPEC.md R9, slice 5.P): one conversion in, one
//! computation, one conversion out per call.
//!
//! In: the statement tables are walked once, by position, and only the parts
//! the calculation reads are converted (`fa_core::analytics::input`: a
//! table's `fiscal_identities`, a period's `fiscal_identity`, a cell's
//! `frame`, `filed`, `primary_doc` and `derived_from`, and the unread keys
//! of derivation sources are skipped). Everything converted follows the
//! module's strict rules (exact types, `AncestorRef` for a dict cycle,
//! `Unsupported` for anything else).
//!
//! Out: results are built straight from fa-core's typed structs
//! (`Analysis`, `DerivedFact`, `HeadlineRow`, `Chart`) into the Python
//! objects Python returns, with no JSON in between. Values follow the golden
//! encoding the previous binding decoded through (a `Date` becomes its ISO
//! string, an int beyond i64 is `Unsupported`), so the Python results are
//! the same objects as before.

use std::time::Instant;

use pyo3::exceptions::PyTypeError;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyNone, PyString, PyTuple, PyType};

use fa_core::analytics::input::{CELL_SKIPPED_KEYS, PERIOD_SKIPPED_KEYS, SOURCE_KEYS, TABLE_SKIPPED_KEYS};
use fa_core::analytics::report::{Chart, HeadlineRow, Summary};
use fa_core::analytics::{analyze_with, ttm_facts, Analysis, ChangeRequest, Grid, TTM_LINES};
use fa_core::value::PyDict as CoreDict;
use fa_core::{DerivedFact, PyValue};

use super::{core, items, sum_semantics, text, unsupported, Converter};

static ANALYSIS_TYPE: PyOnceLock<Py<PyType>> = PyOnceLock::new();
static DERIVED_FACT_TYPE: PyOnceLock<Py<PyType>> = PyOnceLock::new();

type Child<'py> = fn(&mut Converter<'py>, &str, &Bound<'_, PyAny>) -> PyResult<Option<PyValue>>;

// ------------------------------------------------------- tables -> Rust --

impl<'py> Converter<'py> {
    /// `dict()` with a per-key rule: `child` converts a value or skips its key.
    fn dict_with(&mut self, dict: &Bound<'_, PyDict>, child: Child<'py>) -> PyResult<PyValue> {
        self.nodes += 1;
        let pointer = dict.as_ptr();
        if self.ancestors.contains(&pointer) {
            return Ok(PyValue::AncestorRef);
        }
        self.enter(pointer)?;
        let mut out = fa_core::value::dict_with_capacity(dict.len());
        for (key, value) in dict.iter() {
            let Ok(key) = key.cast_exact::<PyString>() else {
                return Err(unsupported("dict key that is not a str"));
            };
            let key = key.to_str().map_err(|_| unsupported("string with a lone surrogate"))?;
            if let Some(converted) = child(self, key, &value)? {
                out.insert(fa_core::value::Key::new(key), converted);
            }
        }
        self.ancestors.pop();
        Ok(PyValue::Dict(out))
    }

    /// A list whose members follow `member`; anything else converts as usual.
    fn list_with(&mut self, obj: &Bound<'_, PyAny>, member: fn(&mut Self, &Bound<'_, PyAny>) -> PyResult<PyValue>) -> PyResult<PyValue> {
        let Ok(list) = obj.cast_exact::<PyList>() else { return self.value(obj) };
        self.nodes += 1;
        let pointer = obj.as_ptr();
        if self.ancestors.contains(&pointer) {
            return Err(unsupported("a list that contains itself"));
        }
        self.enter(pointer)?;
        let mut out = Vec::with_capacity(list.len());
        for item in list.iter() {
            out.push(member(self, &item)?);
        }
        self.ancestors.pop();
        Ok(PyValue::List(out))
    }

    fn table(&mut self, obj: &Bound<'_, PyAny>) -> PyResult<PyValue> {
        let Ok(dict) = obj.cast_exact::<PyDict>() else { return self.value(obj) };
        self.dict_with(dict, |conv, key, value| match key {
            _ if TABLE_SKIPPED_KEYS.contains(&key) => Ok(None),
            "periods" => conv.list_with(value, Self::period).map(Some),
            "lines" => conv.list_with(value, Self::line).map(Some),
            _ => conv.value(value).map(Some),
        })
    }

    fn period(&mut self, obj: &Bound<'_, PyAny>) -> PyResult<PyValue> {
        let Ok(dict) = obj.cast_exact::<PyDict>() else { return self.value(obj) };
        self.dict_with(dict, |conv, key, value| {
            if PERIOD_SKIPPED_KEYS.contains(&key) {
                return Ok(None);
            }
            conv.value(value).map(Some)
        })
    }

    fn line(&mut self, obj: &Bound<'_, PyAny>) -> PyResult<PyValue> {
        let Ok(dict) = obj.cast_exact::<PyDict>() else { return self.value(obj) };
        self.dict_with(dict, |conv, key, value| match key {
            "cells" => match value.cast_exact::<PyDict>() {
                Ok(cells) => conv.dict_with(cells, |conv, _, cell| conv.cell(cell).map(Some)).map(Some),
                Err(_) => conv.value(value).map(Some),
            },
            _ => conv.value(value).map(Some),
        })
    }

    fn cell(&mut self, obj: &Bound<'_, PyAny>) -> PyResult<PyValue> {
        let Ok(dict) = obj.cast_exact::<PyDict>() else { return self.value(obj) };
        self.dict_with(dict, |conv, key, value| match key {
            "derivation_sources" => conv.list_with(value, Self::source).map(Some),
            _ if CELL_SKIPPED_KEYS.contains(&key) => Ok(None),
            _ => conv.value(value).map(Some),
        })
    }

    fn source(&mut self, obj: &Bound<'_, PyAny>) -> PyResult<PyValue> {
        let Ok(dict) = obj.cast_exact::<PyDict>() else { return self.value(obj) };
        self.dict_with(dict, |conv, key, value| match key {
            "derivation_sources" => conv.list_with(value, Self::source).map(Some),
            _ if SOURCE_KEYS.contains(&key) => conv.value(value).map(Some),
            _ => Ok(None),
        })
    }

    /// `analyze`'s `tables`: a dict of statement tables.
    fn tables_arg(&mut self, obj: &Bound<'_, PyAny>) -> PyResult<CoreDict> {
        let Ok(dict) = obj.cast_exact::<PyDict>() else {
            return Err(unsupported("argument is not a dict"));
        };
        match self.dict_with(dict, |conv, _, table| conv.table(table).map(Some))? {
            PyValue::Dict(tables) => Ok(tables),
            _ => Err(unsupported("argument is not a dict")),
        }
    }
}

// ------------------------------------------------------- Rust -> Python --

/// A result value as the golden encoding round trip gave it: a `Date` is its
/// ISO string, an int beyond i64 or a cycle has no encoding.
fn result_object<'py>(conv: &Converter<'py>, value: &PyValue) -> PyResult<Bound<'py, PyAny>> {
    let py = conv.py;
    Ok(match value {
        PyValue::None => PyNone::get(py).to_owned().into_any(),
        PyValue::Bool(flag) => PyBool::new(py, *flag).to_owned().into_any(),
        PyValue::Int(number) => {
            let number = i64::try_from(*number).map_err(|_| unsupported(format!("integer out of range: {number}")))?;
            number.into_pyobject(py)?.into_any()
        }
        PyValue::Float(number) => PyFloat::new(py, *number).into_any(),
        PyValue::Decimal(number) => conv.decimal.call1((number.to_py_string(),))?,
        PyValue::Str(string) => PyString::new(py, string).into_any(),
        PyValue::Date(date) => PyString::new(py, &date.isoformat()).into_any(),
        PyValue::List(members) => {
            let members = members.iter().map(|member| result_object(conv, member)).collect::<PyResult<Vec<_>>>()?;
            PyList::new(py, members)?.into_any()
        }
        PyValue::Dict(dict) => result_dict(conv, dict)?.into_any(),
        PyValue::AncestorRef => return Err(unsupported("a cyclic value has no JSON encoding")),
    })
}

fn result_dict<'py>(conv: &Converter<'py>, dict: &CoreDict) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(conv.py);
    for (key, value) in dict {
        out.set_item(key.as_str(), result_object(conv, value)?)?;
    }
    Ok(out)
}

fn optional_text<'py>(py: Python<'py>, value: Option<&str>) -> Bound<'py, PyAny> {
    match value {
        Some(text) => PyString::new(py, text).into_any(),
        None => PyNone::get(py).to_owned().into_any(),
    }
}

fn strings<'py, S: AsRef<str>>(py: Python<'py>, values: &[S]) -> PyResult<Bound<'py, PyList>> {
    PyList::new(py, values.iter().map(|value| PyString::new(py, value.as_ref())))
}

fn context_dict<'py>(py: Python<'py>, fact: &DerivedFact) -> PyResult<Bound<'py, PyAny>> {
    let Some(context) = &fact.earnings_context else { return Ok(PyNone::get(py).to_owned().into_any()) };
    let out = PyDict::new(py);
    out.set_item(intern!(py, "scope"), &context.scope)?;
    out.set_item(intern!(py, "role"), &context.role)?;
    out.set_item(intern!(py, "label"), &context.label)?;
    out.set_item(intern!(py, "note"), &context.note)?;
    Ok(out.into_any())
}

/// `DerivedFact.to_dict()`, in its key order.
fn fact_dict<'py>(conv: &Converter<'py>, fact: &DerivedFact) -> PyResult<Bound<'py, PyDict>> {
    let py = conv.py;
    let out = PyDict::new(py);
    out.set_item(intern!(py, "evidence_id"), &fact.evidence_id)?;
    out.set_item(intern!(py, "key"), &fact.key)?;
    out.set_item(intern!(py, "label"), &fact.label)?;
    out.set_item(intern!(py, "kind"), fact.kind)?;
    out.set_item(intern!(py, "value"), fact.value)?;
    out.set_item(intern!(py, "unit"), fact.unit)?;
    out.set_item(intern!(py, "formula"), &fact.formula)?;
    out.set_item(intern!(py, "op"), fact.op)?;
    out.set_item(intern!(py, "inputs"), strings(py, &fact.inputs)?)?;
    out.set_item(intern!(py, "period_key"), result_object(conv, &fact.period_key)?)?;
    out.set_item(intern!(py, "end"), result_object(conv, &fact.end)?)?;
    out.set_item(intern!(py, "start"), result_object(conv, &fact.start)?)?;
    out.set_item(intern!(py, "period_label"), &fact.period_label)?;
    out.set_item(intern!(py, "line"), optional_text(py, fact.line))?;
    out.set_item(intern!(py, "note"), optional_text(py, fact.note.as_deref()))?;
    out.set_item(intern!(py, "aliases"), strings(py, &fact.aliases)?)?;
    out.set_item(intern!(py, "params"), result_dict(conv, &fact.params)?)?;
    out.set_item(intern!(py, "derived"), true)?;
    out.set_item(intern!(py, "display"), fact.display)?;
    if let Some(scope) = fact.earnings_scope.filter(|scope| !scope.is_empty()) {
        out.set_item(intern!(py, "earnings_scope"), scope)?;
        out.set_item(intern!(py, "earnings_scope_basis"), optional_text(py, fact.earnings_scope_basis))?;
    }
    if fact.earnings_context.is_some() {
        out.set_item(intern!(py, "earnings_context"), context_dict(py, fact)?)?;
    }
    Ok(out)
}

fn summary_dict<'py>(conv: &Converter<'py>, summary: &Summary) -> PyResult<Bound<'py, PyDict>> {
    let py = conv.py;
    let out = PyDict::new(py);
    out.set_item(intern!(py, "value"), summary.value)?;
    out.set_item(intern!(py, "unit"), summary.unit)?;
    out.set_item(intern!(py, "period_label"), &summary.period_label)?;
    // `codec::encode(..).unwrap_or(null)`: a value with no encoding is None.
    let evidence = result_object(conv, &summary.evidence_id).unwrap_or_else(|_| PyNone::get(py).to_owned().into_any());
    out.set_item(intern!(py, "evidence_id"), evidence)?;
    Ok(out)
}

fn headline_dict<'py>(conv: &Converter<'py>, row: &HeadlineRow) -> PyResult<Bound<'py, PyDict>> {
    let py = conv.py;
    let out = PyDict::new(py);
    out.set_item(intern!(py, "key"), row.key)?;
    out.set_item(intern!(py, "label"), row.label)?;
    out.set_item(intern!(py, "latest"), summary_dict(conv, &row.latest)?)?;
    match &row.prior {
        Some(prior) => out.set_item(intern!(py, "prior"), summary_dict(conv, prior)?)?,
        None => out.set_item(intern!(py, "prior"), PyNone::get(py))?,
    }
    match row.change {
        Some((value, unit)) => {
            let change = PyDict::new(py);
            change.set_item(intern!(py, "value"), value)?;
            change.set_item(intern!(py, "unit"), unit)?;
            out.set_item(intern!(py, "change"), change)?;
        }
        None => out.set_item(intern!(py, "change"), PyNone::get(py))?,
    }
    Ok(out)
}

fn chart_dict<'py>(py: Python<'py>, chart: &Chart) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(py);
    out.set_item(intern!(py, "periods"), strings(py, &chart.periods)?)?;
    let lines = PyList::empty(py);
    for line in &chart.lines {
        let entry = PyDict::new(py);
        entry.set_item(intern!(py, "key"), line.key)?;
        entry.set_item(intern!(py, "label"), &line.label)?;
        entry.set_item(intern!(py, "unit"), line.unit)?;
        entry.set_item(intern!(py, "values"), PyList::new(py, line.values.iter().copied())?)?;
        lines.append(entry)?;
    }
    out.set_item(intern!(py, "lines"), lines)?;
    Ok(out)
}

/// `fa.analytics.Analysis(derived=[to_dict()...], notes, movers, headline, series)`.
fn analysis_object<'py>(conv: &Converter<'py>, analysis: &Analysis) -> PyResult<Bound<'py, PyAny>> {
    let py = conv.py;
    let derived = PyList::empty(py);
    for fact in &analysis.derived {
        derived.append(fact_dict(conv, fact)?)?;
    }
    let headline = PyList::empty(py);
    for row in &analysis.headline {
        headline.append(headline_dict(conv, row)?)?;
    }
    let series = PyDict::new(py);
    for chart in &analysis.series {
        series.set_item(chart.chart, chart_dict(py, chart)?)?;
    }
    let kwargs = PyDict::new(py);
    kwargs.set_item(intern!(py, "derived"), derived)?;
    kwargs.set_item(intern!(py, "notes"), strings(py, &analysis.notes)?)?;
    kwargs.set_item(intern!(py, "movers"), strings(py, &analysis.movers)?)?;
    kwargs.set_item(intern!(py, "headline"), headline)?;
    kwargs.set_item(intern!(py, "series"), series)?;
    ANALYSIS_TYPE.import(py, "fa.analytics", "Analysis")?.call((), Some(&kwargs))
}

// -------------------------------------------------------------- analyze --

const PARAMETERS: [&str; 4] = ["tables", "start", "change", "review"];

struct AnalyzeCall {
    tables: CoreDict,
    start: i64,
    change: Option<Vec<String>>,
    review: bool,
}

/// Bind `analyze(tables, start=1, change=None, review=False)` as Python
/// binds it and convert the arguments. An explicit `start=None` or a `bool`
/// start (Python prints `DTrue`) uses Python.
fn analyze_call<'py>(conv: &mut Converter<'py>, args: &Bound<'py, PyTuple>, kwargs: Option<&Bound<'py, PyDict>>) -> PyResult<AnalyzeCall> {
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
    let tables = conv.tables_arg(&tables)?;
    let start = match start {
        None => 1,
        Some(value) if value.is_exact_instance_of::<PyInt>() => value.extract::<i64>().map_err(|_| unsupported("start beyond i64"))?,
        Some(_) => return Err(unsupported("start that is not an int")),
    };
    let change = match change {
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
    let review = match review {
        None => false,
        Some(value) => value.is_truthy()?,
    };
    Ok(AnalyzeCall { tables, start, change, review })
}

fn run(py: Python<'_>, call: &AnalyzeCall) -> PyResult<Analysis> {
    let change = call.change.as_ref().map(|parts| ChangeRequest { line: &parts[0], earlier: &parts[1], later: &parts[2] });
    core(py, analyze_with(&call.tables, call.start, change, call.review, sum_semantics()))
}

/// `analytics.analyze(tables, start=1, change=None, review=False)` ->
/// `fa.analytics.Analysis`, in one conversion each way.
#[pyfunction]
#[pyo3(signature = (*args, **kwargs))]
pub fn analyze<'py>(py: Python<'py>, args: &Bound<'py, PyTuple>, kwargs: Option<&Bound<'py, PyDict>>) -> PyResult<Bound<'py, PyAny>> {
    let mut conv = Converter::new(py)?;
    let call = analyze_call(&mut conv, args, kwargs)?;
    let analysis = run(py, &call)?;
    analysis_object(&conv, &analysis)
}

/// Diagnostics for the benchmark: `analyze`'s seconds spent converting the
/// arguments in, computing, and building the result, plus the converted
/// node count. Same arguments and result rules as `analyze`.
#[pyfunction]
#[pyo3(signature = (*args, **kwargs))]
pub fn analyze_phases<'py>(py: Python<'py>, args: &Bound<'py, PyTuple>, kwargs: Option<&Bound<'py, PyDict>>) -> PyResult<(f64, f64, f64, usize)> {
    let started = Instant::now();
    let mut conv = Converter::new(py)?;
    let call = analyze_call(&mut conv, args, kwargs)?;
    let converted = started.elapsed().as_secs_f64();
    let started = Instant::now();
    let analysis = run(py, &call)?;
    let computed = started.elapsed().as_secs_f64();
    let started = Instant::now();
    let result = analysis_object(&conv, &analysis)?;
    let built = started.elapsed().as_secs_f64();
    drop(result);
    Ok((converted, computed, built, conv.nodes))
}

// ------------------------------------------------------------ ttm_facts --

/// A `DerivedFact` instance with the fields Python's constructor would set.
fn fact_object<'py>(conv: &Converter<'py>, fact: &DerivedFact) -> PyResult<Bound<'py, PyAny>> {
    let py = conv.py;
    let fields = PyDict::new(py);
    fields.set_item(intern!(py, "key"), &fact.key)?;
    fields.set_item(intern!(py, "label"), &fact.label)?;
    fields.set_item(intern!(py, "kind"), fact.kind)?;
    fields.set_item(intern!(py, "value"), fact.value)?;
    fields.set_item(intern!(py, "unit"), fact.unit)?;
    fields.set_item(intern!(py, "formula"), &fact.formula)?;
    fields.set_item(intern!(py, "op"), fact.op)?;
    fields.set_item(intern!(py, "inputs"), strings(py, &fact.inputs)?)?;
    fields.set_item(intern!(py, "period_key"), conv_object(conv, &fact.period_key)?)?;
    fields.set_item(intern!(py, "end"), conv_object(conv, &fact.end)?)?;
    fields.set_item(intern!(py, "period_label"), &fact.period_label)?;
    fields.set_item(intern!(py, "start"), conv_object(conv, &fact.start)?)?;
    fields.set_item(intern!(py, "line"), optional_text(py, fact.line))?;
    fields.set_item(intern!(py, "note"), optional_text(py, fact.note.as_deref()))?;
    fields.set_item(intern!(py, "aliases"), PyTuple::new(py, fact.aliases.iter().map(|alias| PyString::new(py, alias)))?)?;
    fields.set_item(intern!(py, "params"), super::dict_object(conv, &fact.params)?)?;
    fields.set_item(intern!(py, "evidence_id"), &fact.evidence_id)?;
    fields.set_item(intern!(py, "display"), fact.display)?;
    fields.set_item(intern!(py, "earnings_scope"), optional_text(py, fact.earnings_scope))?;
    fields.set_item(intern!(py, "earnings_scope_basis"), optional_text(py, fact.earnings_scope_basis))?;
    fields.set_item(intern!(py, "earnings_context"), context_dict(py, fact)?)?;
    fields.set_item(intern!(py, "valid_period"), fact.valid_period)?;
    let class = DERIVED_FACT_TYPE.import(py, "fa.analytics", "DerivedFact")?;
    let object = class.call_method1(intern!(py, "__new__"), (class,))?;
    object.setattr(intern!(py, "__dict__"), fields)?;
    Ok(object)
}

/// Grid values (period keys, ends, starts) are the converted Python values,
/// so they come back as the same Python types.
fn conv_object<'py>(conv: &Converter<'py>, value: &PyValue) -> PyResult<Bound<'py, PyAny>> {
    super::object(conv, value)
}

fn exact_text(obj: &Bound<'_, PyAny>, what: &str) -> PyResult<String> {
    match obj.cast_exact::<PyString>() {
        Ok(string) => text(string),
        Err(_) => Err(unsupported(format!("{what} that is not a str"))),
    }
}

fn texts(obj: &Bound<'_, PyAny>, what: &str) -> PyResult<Vec<String>> {
    let Ok(list) = obj.cast_exact::<PyList>() else { return Err(unsupported(format!("{what} that is not a list"))) };
    list.iter().map(|item| exact_text(&item, what)).collect()
}

type TtmState<'py> = (Bound<'py, PyList>, Bound<'py, PyDict>, Bound<'py, PyList>, i64, Bound<'py, PyList>);

/// `analytics.ttm_facts(grid)` as one call, without touching `grid`:
/// `(facts, index, notes, counter, unreconciled)`, where `notes` are the
/// reconciliation notes Python would append, `counter` is `grid.counter`
/// afterwards and `unreconciled` lists the `(line, label, total, window,
/// year)` entries Python would add to `grid.unreconciled_years`
/// (`fa/analytics.py` applies these to the grid).
///
/// The Rust grid is built from the `_Grid`'s own state (its periods, axes,
/// counter, and its cells for the trailing lines, the only cells
/// `ttm_facts` reads), so it sees exactly what Python's `ttm_facts` sees. A
/// grid that already holds unreconciled years (a second call) uses Python.
#[pyfunction]
pub fn ttm_facts_state<'py>(py: Python<'py>, grid: &Bound<'py, PyAny>) -> PyResult<TtmState<'py>> {
    let mut conv = Converter::new(py)?;
    let unreconciled = grid.getattr(intern!(py, "unreconciled_years"))?;
    if !unreconciled.cast_exact::<PyDict>().is_ok_and(|years| years.is_empty()) {
        return Err(unsupported("a grid with unreconciled years already recorded"));
    }
    let counter = grid.getattr(intern!(py, "counter"))?;
    if !counter.is_exact_instance_of::<PyInt>() {
        return Err(unsupported("a grid counter that is not an int"));
    }
    let counter: i64 = counter.extract().map_err(|_| unsupported("a grid counter beyond i64"))?;
    let quarters = texts(&grid.getattr(intern!(py, "quarters"))?, "a quarter label")?;
    let years = texts(&grid.getattr(intern!(py, "years"))?, "a year label")?;

    let periods_obj = grid.getattr(intern!(py, "periods"))?;
    let Ok(periods_obj) = periods_obj.cast_exact::<PyDict>() else { return Err(unsupported("grid periods that are not a dict")) };
    let mut periods: Vec<(String, PyValue)> = Vec::with_capacity(periods_obj.len());
    for (label, period) in periods_obj.iter() {
        periods.push((exact_text(&label, "a period label")?, conv.period(&period)?));
    }
    let cells_obj = grid.getattr(intern!(py, "cells"))?;
    let Ok(cells_obj) = cells_obj.cast_exact::<PyDict>() else { return Err(unsupported("grid cells that are not a dict")) };
    let mut cells: Vec<((String, String), PyValue)> = Vec::new();
    for (key, cell) in cells_obj.iter() {
        let Ok(key) = key.cast_exact::<PyTuple>() else { return Err(unsupported("a grid key that is not a tuple")) };
        if key.len() != 2 {
            return Err(unsupported("a grid key that is not (line, label)"));
        }
        let line = exact_text(&key.get_item(0)?, "a line key")?;
        if !TTM_LINES.contains(&line.as_str()) {
            continue;
        }
        let label = exact_text(&key.get_item(1)?, "a period label")?;
        cells.push(((line, label), conv.cell(&cell)?));
    }

    let mut period_refs: Vec<(String, &CoreDict)> = Vec::with_capacity(periods.len());
    for (label, period) in &periods {
        let PyValue::Dict(period) = period else { return Err(unsupported("a period that is not a dict")) };
        period_refs.push((label.clone(), period));
    }
    let mut cell_refs: Vec<((String, String), &CoreDict, &str)> = Vec::with_capacity(cells.len());
    for (key, cell) in &cells {
        let PyValue::Dict(cell) = cell else { return Err(unsupported("a cell that is not a dict")) };
        let Some(PyValue::Str(id)) = cell.get("evidence_id") else { return Err(unsupported("a cell without a str evidence id")) };
        cell_refs.push((key.clone(), cell, id.as_str()));
    }
    let no_tables = CoreDict::default();
    let rust_grid = Grid::from_parts(&no_tables, counter, cell_refs, period_refs, quarters, years);
    let mut facts: Vec<DerivedFact> = Vec::new();
    let index = core(py, ttm_facts(&rust_grid, &mut facts))?;

    let objects = facts.iter().map(|fact| fact_object(&conv, fact)).collect::<PyResult<Vec<_>>>()?;
    let index_out = PyDict::new(py);
    for ((key, label), position) in &index {
        index_out.set_item((key, label), &objects[*position])?;
    }
    let notes = strings(py, &rust_grid.reconciliation_notes())?;
    let unreconciled_out = PyList::empty(py);
    for entry in rust_grid.unreconciled_years() {
        let window = PyTuple::new(py, [&entry.window.0, &entry.window.1])?;
        unreconciled_out.append((entry.line, entry.label, entry.total, window, entry.year))?;
    }
    Ok((PyList::new(py, objects)?, index_out, notes, rust_grid.counter(), unreconciled_out))
}
