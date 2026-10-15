//! Port of `fa/analytics.py` tiers 2c-2f: deterministic analytics over built
//! statement tables (no model, no database).
//!
//! Every computed figure is a [`DerivedFact`] with an evidence id (`D1`,
//! `D2`, ...), a value, a unit, the formula in words, a machine operation
//! ([`crate::ops`]) and the ids of its inputs, so the verifier can recompute
//! it. [`analyze`] builds them in Python's fixed creation order (ids are
//! allocated at creation, before any gating, so withheld facts never
//! renumber the survivors), gates them ([`gating`]) and adds the report card
//! ([`report`]): notes, movers, headline rows and chart series.
//!
//! Parity rules followed throughout (docs/rust/PHASE1-SPEC.md):
//! - evaluation order is copied literally (`a / b * c` is `(a / b) * c`), no
//!   FMA; Python's `sum()` is [`crate::pysum`]; `**` is [`crate::pyfloat::pow`];
//! - every float division goes through [`div`], which raises
//!   `ZeroDivisionError` exactly where Python's `/` would (the unguarded
//!   divisions in ROA, asset turnover, the equity multiplier and the Beneish
//!   indices included), so an error class matches too;
//! - dicts keep insertion order ([`IndexMap`]), `d[k] = v` keeps the first
//!   position and the last value, `setdefault` keeps the first value;
//! - formula and label text is verbatim (`÷ − × ·`, `f"{days:g}"`,
//!   `f"{v:,.0f}"`).
//!
//! Inputs are the statement tables exactly as `statements.build_from_rows` +
//! `number_cells` produce them (their JSON form is the `statements_*` golden
//! encoding). Values that Python would accept but this port does not model
//! (non-string period labels, keys or evidence ids) raise
//! [`PyErrorKind::Unsupported`]; a binding must fall back to Python then.

mod families;
pub mod gating;
pub mod input;
pub mod report;

use std::borrow::Cow;
use std::cell::Cell as Counter;
use std::cell::RefCell;
use std::collections::HashSet;
use std::hash::{Hash, Hasher};

use indexmap::{Equivalent, IndexMap};
use serde_json::{Map, Value};

use crate::catalog::{LineItem, LINE_ITEMS, STATEMENTS};
use crate::codec;
use crate::earnings::RatioContext;
use crate::error::{PyError, PyErrorKind, PyResult};
use crate::fasthash::FastHash;
use crate::labels::parse_label;
use crate::pysum::SumSemantics;
use crate::value::{get, index, to_float, PyDict, PyValue};

pub use families::{
    amount_facts, change_facts, conversion_and_liquidity_facts, dependent_ratio_facts, expense_ratio_facts,
    growth_facts, margin_facts, returns_and_credit_facts, seasonality_facts, streak_and_inflection_facts,
    tax_rate_facts, trailing_labels, ttm_facts,
};
pub use gating::{attribution_safe_facts, period_safe_facts};
pub use report::{data_notes, headline, largest_movers, series};

// ------------------------------------------------------------- constants --

/// `GROWTH_LINES`: lines whose growth the report cares about (prompt order).
pub const GROWTH_LINES: [&str; 17] = [
    "revenue", "gross_profit", "operating_income", "net_income", "eps_diluted",
    "operating_cash_flow", "capex", "rnd", "sga", "total_operating_expenses",
    "shares_diluted", "net_interest_income", "cash", "total_assets",
    "total_liabilities", "long_term_debt", "stockholders_equity",
];
/// `QOQ_LINES`.
pub const QOQ_LINES: [&str; 5] = ["revenue", "operating_income", "net_income", "eps_diluted", "operating_cash_flow"];

/// A `(key, label, line, aliases)` row of `MARGINS` / `EXPENSE_RATIOS`.
pub type RatioSpec = (&'static str, &'static str, &'static str, &'static [&'static str]);

/// `MARGINS`.
pub const MARGINS: [RatioSpec; 3] = [
    ("gross_margin", "gross margin", "gross_profit", &["gross margin", "gross profit margin"]),
    ("operating_margin", "operating margin", "operating_income", &["operating margin", "operating profit margin"]),
    ("net_margin", "net margin", "net_income", &["net margin", "net income margin", "net profit margin"]),
];
/// `EXPENSE_RATIOS`.
pub const EXPENSE_RATIOS: [RatioSpec; 4] = [
    ("rnd_to_revenue", "R&D as a share of revenue", "rnd",
     &["r&d as a share of revenue", "r&d as a percentage of revenue", "r&d intensity",
       "research and development as a share of revenue", "r&d to revenue",
       "r&d as a percent of revenue", "r&d as a percentage of sales"]),
    ("sga_to_revenue", "SG&A as a share of revenue", "sga",
     &["sg&a as a share of revenue", "sg&a as a percentage of revenue", "sg&a to revenue",
       "sg&a as a percent of revenue", "selling, general and administrative as a share of revenue"]),
    ("opex_to_revenue", "operating expenses as a share of revenue", "total_operating_expenses",
     &["operating expenses as a share of revenue", "opex as a share of revenue",
       "operating expenses as a percentage of revenue", "opex ratio", "operating expense ratio"]),
    ("capex_to_revenue", "capital expenditures as a share of revenue", "capex",
     &["capex as a share of revenue", "capital expenditures as a share of revenue",
       "capex as a percentage of revenue", "capex intensity", "capex to revenue"]),
];

const REVENUE_GAP_ALIASES: [&str; 13] = [
    "faster than revenue", "slower than revenue", "outpaced revenue", "outgrew revenue",
    "lagged revenue", "than revenue", "ahead of revenue", "behind revenue", "operating leverage",
    "points faster", "points slower", "than sales", "gap",
];
/// `GROWTH_GAPS`: `(key, first line, second line, aliases)`.
pub const GROWTH_GAPS: [(&str, &str, &str, &[&str]); 4] = [
    ("gross_profit_vs_revenue_growth", "gross_profit", "revenue", &REVENUE_GAP_ALIASES),
    ("operating_income_vs_revenue_growth", "operating_income", "revenue", &REVENUE_GAP_ALIASES),
    ("opex_vs_revenue_growth", "total_operating_expenses", "revenue",
     &["faster than revenue", "slower than revenue", "outpaced revenue", "outgrew revenue",
       "lagged revenue", "than revenue", "ahead of revenue", "behind revenue", "cost discipline",
       "points faster", "points slower", "than sales", "gap"]),
    ("eps_vs_net_income_growth", "eps_diluted", "net_income",
     &["faster than net income", "than net income", "ahead of net income", "buyback effect",
       "share count", "fewer shares", "points faster", "points slower", "gap", "per-share"]),
];
/// `HEADLINE_ROWS`.
pub const HEADLINE_ROWS: [(&str, &str); 10] = [
    ("revenue", "Revenue"), ("gross_margin", "Gross margin"),
    ("operating_income", "Operating income"), ("net_income", "Net income"),
    ("eps_diluted", "Diluted EPS"), ("operating_cash_flow", "Operating cash flow"),
    ("free_cash_flow", "Free cash flow"), ("cash", "Cash and equivalents"),
    ("long_term_debt", "Long-term debt"), ("stockholders_equity", "Shareholders' equity"),
];
/// `SERIES_LINES`, in chart order.
pub const SERIES_LINES: [(&str, &[&str]); 4] = [
    ("income", &["revenue", "gross_profit", "operating_income", "net_income"]),
    ("margins", &["gross_margin", "operating_margin", "net_margin"]),
    ("balance", &["cash", "total_assets", "total_liabilities", "long_term_debt", "stockholders_equity"]),
    ("cash_flow", &["operating_cash_flow", "capex", "free_cash_flow", "share_repurchases", "dividends_paid"]),
];
/// `TTM_LINES`: lines summed over the trailing four quarters.
pub const TTM_LINES: [&str; 11] = [
    "operating_cash_flow", "capex", "net_income", "share_repurchases", "dividends_paid",
    "revenue", "operating_income", "depreciation_amortization", "interest_expense", "income_tax",
    "pretax_income",
];
/// `_TTM_ALIASES`.
pub const TTM_ALIASES: [&str; 13] = [
    "trailing four quarters", "last four quarters", "past four quarters",
    "trailing twelve months", "trailing 12 months", "ttm", "over the past year",
    "over the last year", "over the last twelve months", "four-quarter",
    "twelve-month", "12-month", "annualized",
];
/// `MULTIPLE_KEYS`: ratios a reader expects as a multiple (1.0x).
pub const MULTIPLE_KEYS: [&str; 11] = [
    "current_ratio", "cash_to_debt", "ocf_to_debt", "cash_conversion", "asset_turnover",
    "equity_multiplier", "net_debt_to_ebitda", "debt_to_ebitda", "interest_coverage",
    "reinvestment_rate", "dividend_coverage",
];

// --------------------------------------------------------------- catalog --

/// `fa.statements.line_item(key)`: `KeyError` for an unknown key.
pub fn line_item(key: &str) -> PyResult<&'static LineItem> {
    find_line_item(key).ok_or_else(|| PyError::key(format!("{key:?}")))
}

/// `LINE_ITEMS_BY_KEY.get(key)` (`key in _LINE_KEYS`).
pub fn find_line_item(key: &str) -> Option<&'static LineItem> {
    LINE_ITEMS.iter().find(|item| item.key == key)
}

/// A catalogue item known to exist (the analytics constants name only
/// catalogue lines).
pub(crate) fn item(key: &str) -> &'static LineItem {
    find_line_item(key).unwrap_or_else(|| panic!("line {key} is not in the catalogue"))
}

pub(crate) fn unsupported(message: impl Into<String>) -> PyError {
    PyError::new(PyErrorKind::Unsupported, message)
}

/// Python float `/`: `ZeroDivisionError` on a zero divisor.
pub(crate) fn div(a: f64, b: f64) -> PyResult<f64> {
    crate::ops::div(a, b)
}

/// `bool(x)` for a float (NaN is truthy).
pub(crate) fn truthy(x: f64) -> bool {
    x != 0.0
}

// ------------------------------------------------------------ fact type --

/// `analytics.DerivedFact`. `valid_period` is internal admission state and
/// is never serialized.
#[derive(Clone, Debug, PartialEq)]
pub struct DerivedFact {
    pub key: String,
    pub label: String,
    pub kind: &'static str,
    pub value: f64,
    pub unit: &'static str,
    pub formula: String,
    pub op: &'static str,
    pub inputs: Vec<String>,
    pub period_key: PyValue,
    pub end: PyValue,
    pub period_label: String,
    pub start: PyValue,
    pub line: Option<&'static str>,
    pub note: Option<String>,
    pub aliases: Vec<Cow<'static, str>>,
    pub params: PyDict,
    pub evidence_id: String,
    pub display: &'static str,
    pub earnings_scope: Option<&'static str>,
    pub earnings_scope_basis: Option<&'static str>,
    pub earnings_context: Option<RatioContext>,
    pub valid_period: bool,
}

impl DerivedFact {
    /// `line=`.
    pub(crate) fn line(mut self, line: &'static str) -> Self {
        self.line = Some(line);
        self
    }

    /// `line=` when it may be `None`.
    pub(crate) fn line_opt(mut self, line: Option<&'static str>) -> Self {
        self.line = line;
        self
    }

    /// `aliases=`.
    pub(crate) fn aliases(mut self, aliases: Vec<Cow<'static, str>>) -> Self {
        self.aliases = aliases;
        self
    }

    /// `params=`.
    pub(crate) fn params(mut self, params: PyDict) -> Self {
        self.params = params;
        self
    }

    /// `start=`: `start if start is not None else period.get("start")`.
    pub(crate) fn start(mut self, start: PyValue) -> Self {
        if !start.is_none() {
            self.start = start;
        }
        self
    }

    /// `valid_period=`.
    pub(crate) fn valid(mut self, valid: bool) -> Self {
        self.valid_period = valid;
        self
    }

    /// `to_dict()`, in Python's key order. `earnings_scope` and
    /// `earnings_scope_basis` appear only when a scope is set, and
    /// `earnings_context` only when it is set.
    pub fn to_json(&self) -> PyResult<Value> {
        let mut out = Map::new();
        out.insert("evidence_id".into(), Value::String(self.evidence_id.clone()));
        out.insert("key".into(), Value::String(self.key.clone()));
        out.insert("label".into(), Value::String(self.label.clone()));
        out.insert("kind".into(), Value::String(self.kind.into()));
        out.insert("value".into(), codec::float(self.value));
        out.insert("unit".into(), Value::String(self.unit.into()));
        out.insert("formula".into(), Value::String(self.formula.clone()));
        out.insert("op".into(), Value::String(self.op.into()));
        out.insert("inputs".into(), Value::Array(self.inputs.iter().cloned().map(Value::String).collect()));
        out.insert("period_key".into(), codec::encode(&self.period_key)?);
        out.insert("end".into(), codec::encode(&self.end)?);
        out.insert("start".into(), codec::encode(&self.start)?);
        out.insert("period_label".into(), Value::String(self.period_label.clone()));
        out.insert("line".into(), self.line.map_or(Value::Null, |line| Value::String(line.into())));
        out.insert("note".into(), self.note.clone().map_or(Value::Null, Value::String));
        out.insert("aliases".into(), Value::Array(self.aliases.iter().map(|a| Value::String(a.to_string())).collect()));
        out.insert("params".into(), codec::encode_dict(&self.params)?);
        out.insert("derived".into(), Value::Bool(true));
        out.insert("display".into(), Value::String(self.display.into()));
        if let Some(scope) = self.earnings_scope.filter(|scope| !scope.is_empty()) {
            out.insert("earnings_scope".into(), Value::String(scope.into()));
            out.insert(
                "earnings_scope_basis".into(),
                self.earnings_scope_basis.map_or(Value::Null, |basis| Value::String(basis.into())),
            );
        }
        if let Some(context) = &self.earnings_context {
            let mut map = Map::new();
            map.insert("scope".into(), Value::String(context.scope.clone()));
            map.insert("role".into(), Value::String(context.role.clone()));
            map.insert("label".into(), Value::String(context.label.clone()));
            map.insert("note".into(), Value::String(context.note.clone()));
            out.insert("earnings_context".into(), Value::Object(map));
        }
        Ok(Value::Object(out))
    }
}

/// Alias tuple helpers: `a + b + ...` of static tuples.
pub(crate) fn aliases(parts: &[&[&'static str]]) -> Vec<Cow<'static, str>> {
    parts.iter().flat_map(|part| part.iter().map(|alias| Cow::Borrowed(*alias))).collect()
}

/// `{name: value, ...}` params.
pub(crate) fn params<const N: usize>(entries: [(&str, PyValue); N]) -> PyDict {
    entries.into_iter().map(|(k, v)| (crate::value::Key::new(k), v)).collect()
}

// ------------------------------------------------------------------ grid --

/// A grid cell: the cell dict and its (non-empty, string) evidence id.
#[derive(Clone, Copy, Debug)]
pub struct GridCell<'t> {
    pub dict: &'t PyDict,
    pub id: &'t str,
}

impl GridCell<'_> {
    /// `float(cell["value"])`.
    pub fn value(&self) -> PyResult<f64> {
        to_float(index(self.dict, "value")?)
    }
}

/// A `(key, label)` lookup that borrows, hashing exactly as the owned
/// `(String, String)` key does.
#[derive(Clone, Copy)]
pub(crate) struct Key<'a>(pub &'a str, pub &'a str);

impl Hash for Key<'_> {
    fn hash<H: Hasher>(&self, state: &mut H) {
        (self.0, self.1).hash(state);
    }
}

impl Equivalent<(String, String)> for Key<'_> {
    fn equivalent(&self, key: &(String, String)) -> bool {
        self.0 == key.0 && self.1 == key.1
    }
}

/// An index of derived facts by `(key, period label)`; values are positions
/// in the creation-ordered fact list. Assignment keeps the first position
/// and the last value, as a Python dict does.
pub type FactIndex = IndexMap<(String, String), usize, FastHash>;

pub(crate) fn index_get(index: &FactIndex, key: &str, label: &str) -> Option<usize> {
    index.get(&Key(key, label)).copied()
}

pub(crate) fn index_set(index: &mut FactIndex, key: &str, label: &str, position: usize) {
    index.insert((key.to_string(), label.to_string()), position);
}

/// `_by_key(facts)`: last wins on duplicates.
pub fn by_key(facts: &[DerivedFact]) -> FactIndex {
    let mut out = FactIndex::with_capacity_and_hasher(facts.len(), FastHash::default());
    for (position, fact) in facts.iter().enumerate() {
        index_set(&mut out, &fact.key, &fact.period_label, position);
    }
    out
}

/// `index.update(_by_key(facts))`.
pub(crate) fn update_by_key(index: &mut FactIndex, facts: &[DerivedFact]) {
    for (position, fact) in facts.iter().enumerate() {
        index_set(index, &fact.key, &fact.period_label, position);
    }
}

/// `analytics._Grid`: every built statement's cells by `(line, period
/// label)`, the period dicts by label (first statement wins), and the
/// quarter / year axes of the primary statement.
pub struct Grid<'t> {
    pub tables: &'t PyDict,
    counter: Counter<i64>,
    pub(crate) cells: IndexMap<(String, String), GridCell<'t>, FastHash>,
    pub(crate) periods: IndexMap<String, &'t PyDict, FastHash>,
    pub quarters: Vec<String>,
    pub years: Vec<String>,
    quarter_set: HashSet<String, FastHash>,
    /// `grid.reconciliation_notes`: one note per fiscal-year TTM that
    /// `ttm_facts` withholds because its quarters do not reconcile to the
    /// filed year; `analyze` reports them.
    pub(crate) reconciliation_notes: RefCell<Vec<String>>,
    /// `grid.unreconciled_years`, in the order `ttm_facts` records them.
    pub(crate) unreconciled_years: RefCell<Vec<UnreconciledYear>>,
}

/// One `grid.unreconciled_years[(line, label)]` entry: `{"total": total,
/// "window": window, "year": year, "annual": grid.cell(line, year)}`.
#[derive(Clone, Debug, PartialEq)]
pub struct UnreconciledYear {
    pub line: &'static str,
    pub label: String,
    pub total: f64,
    pub window: (String, String),
    pub year: String,
}

fn as_dict<'t>(value: &'t PyValue, what: &str) -> PyResult<&'t PyDict> {
    match value {
        PyValue::Dict(dict) => Ok(dict),
        other => Err(unsupported(format!("{what} is a {}, not a dict", other.type_name()))),
    }
}

fn as_list<'t>(value: &'t PyValue, what: &str) -> PyResult<&'t [PyValue]> {
    match value {
        PyValue::List(items) => Ok(items),
        other => Err(unsupported(format!("{what} is a {}, not a list", other.type_name()))),
    }
}

pub(crate) fn as_text<'t>(value: &'t PyValue, what: &str) -> PyResult<&'t str> {
    match value {
        PyValue::Str(text) => Ok(text),
        other => Err(unsupported(format!("{what} is a {}, not a string", other.type_name()))),
    }
}

/// `tables.get(statement)` when truthy (`if not table: continue`).
pub(crate) fn statement_table<'t>(tables: &'t PyDict, statement: &str) -> PyResult<Option<&'t PyDict>> {
    let table = get(tables, statement);
    if !table.truthy() {
        return Ok(None);
    }
    as_dict(table, "a statement table").map(Some)
}

/// `table["periods"]` as dicts.
pub(crate) fn table_periods(table: &PyDict) -> PyResult<Vec<&PyDict>> {
    as_list(index(table, "periods")?, "periods")?.iter().map(|period| as_dict(period, "a period")).collect()
}

/// `_axis_statement(tables)`: the first built statement, in `STATEMENTS`
/// order, with at least one column named by fiscal period (`parse_label`);
/// else the first built statement; `None` when nothing is built. The income
/// statement keeps the axis whenever it has one such column.
pub(crate) fn axis_statement(tables: &PyDict) -> PyResult<Option<&'static str>> {
    let mut first: Option<&'static str> = None;
    for statement in STATEMENTS {
        let Some(table) = statement_table(tables, statement)? else { continue };
        first.get_or_insert(statement);
        // `tables[statement].get("periods", [])`.
        let Some(list) = table.get("periods") else { continue };
        for period in as_list(list, "periods")? {
            let label = as_text(index(as_dict(period, "a period")?, "label")?, "a period label")?;
            if parse_label(Some(label)).is_some() {
                return Ok(Some(statement));
            }
        }
    }
    Ok(first)
}

impl<'t> Grid<'t> {
    /// `_Grid(tables, start)`.
    pub fn new(tables: &'t PyDict, start: i64) -> PyResult<Grid<'t>> {
        let mut cells: IndexMap<(String, String), GridCell<'t>, FastHash> = IndexMap::default();
        let mut periods: IndexMap<String, &'t PyDict, FastHash> = IndexMap::default();
        for statement in STATEMENTS {
            let Some(table) = statement_table(tables, statement)? else { continue };
            let table_periods = table_periods(table)?;
            for period in &table_periods {
                let label = as_text(index(period, "label")?, "a period label")?;
                periods.entry(label.to_string()).or_insert(period);
            }
            for line in as_list(index(table, "lines")?, "lines")? {
                // Python reads `line["cells"]` per period and `line["key"]`
                // per stored cell, so a table without periods reads neither.
                if table_periods.is_empty() {
                    continue;
                }
                let line = as_dict(line, "a line")?;
                let cells_by_key = as_dict(index(line, "cells")?, "line cells")?;
                for period in &table_periods {
                    let key = as_text(index(period, "key")?, "a period key")?;
                    let cell = get(cells_by_key, key);
                    if cell.is_none() {
                        continue;
                    }
                    let cell = as_dict(cell, "a cell")?;
                    let evidence = get(cell, "evidence_id");
                    if !evidence.truthy() {
                        continue;
                    }
                    let id = as_text(evidence, "an evidence id")?;
                    let line_key = as_text(index(line, "key")?, "a line key")?;
                    let label = as_text(index(period, "label")?, "a period label")?;
                    cells.insert((line_key.to_string(), label.to_string()), GridCell { dict: cell, id });
                }
            }
        }
        // One axis for every chart and comparison: the income statement's
        // columns when it has a fiscal-period column, else the next
        // statement's that does (`axis_statement`).
        let mut labels: Vec<&str> = Vec::new();
        if let Some(axis) = axis_statement(tables)? {
            if let Some(primary) = statement_table(tables, axis)? {
                if let Some(list) = primary.get("periods") {
                    for period in as_list(list, "periods")? {
                        labels.push(as_text(index(as_dict(period, "a period")?, "label")?, "a period label")?);
                    }
                }
            }
        }
        let mut quarters: Vec<(i64, u8, &str)> = Vec::new();
        let mut years: Vec<(i64, &str)> = Vec::new();
        for label in labels {
            match parse_label(Some(label)) {
                Some((year, Some(quarter))) => quarters.push((year, quarter, label)),
                Some((year, None)) => years.push((year, label)),
                None => {}
            }
        }
        quarters.sort_by_key(|(year, quarter, _)| (*year, *quarter));
        years.sort_by_key(|(year, _)| *year);
        let quarters: Vec<String> = quarters.into_iter().map(|(_, _, label)| label.to_string()).collect();
        let years: Vec<String> = years.into_iter().map(|(_, label)| label.to_string()).collect();
        let quarter_set = quarters.iter().cloned().collect();
        Ok(Grid {
            tables,
            counter: Counter::new(start),
            cells,
            periods,
            quarters,
            years,
            quarter_set,
            reconciliation_notes: RefCell::new(Vec::new()),
            unreconciled_years: RefCell::new(Vec::new()),
        })
    }

    /// A grid from an existing `_Grid`'s state: its cells (`(line, label)`,
    /// cell dict, evidence id) and periods in their dict order, its axes and
    /// its counter. `tables` is what `grid.tables` reads (only `analyze`'s
    /// report steps read it; `ttm_facts` does not).
    pub fn from_parts(
        tables: &'t PyDict,
        counter: i64,
        cells: Vec<((String, String), &'t PyDict, &'t str)>,
        periods: Vec<(String, &'t PyDict)>,
        quarters: Vec<String>,
        years: Vec<String>,
    ) -> Grid<'t> {
        let mut cell_index: IndexMap<(String, String), GridCell<'t>, FastHash> =
            IndexMap::with_capacity_and_hasher(cells.len(), FastHash::default());
        for (key, dict, id) in cells {
            cell_index.insert(key, GridCell { dict, id });
        }
        let mut period_index: IndexMap<String, &'t PyDict, FastHash> =
            IndexMap::with_capacity_and_hasher(periods.len(), FastHash::default());
        for (label, period) in periods {
            period_index.insert(label, period);
        }
        let quarter_set = quarters.iter().cloned().collect();
        Grid {
            tables,
            counter: Counter::new(counter),
            cells: cell_index,
            periods: period_index,
            quarters,
            years,
            quarter_set,
            reconciliation_notes: RefCell::new(Vec::new()),
            unreconciled_years: RefCell::new(Vec::new()),
        }
    }

    /// `grid.reconciliation_notes` so far.
    pub fn reconciliation_notes(&self) -> Vec<String> {
        self.reconciliation_notes.borrow().clone()
    }

    /// `grid.unreconciled_years` so far, in insertion order.
    pub fn unreconciled_years(&self) -> Vec<UnreconciledYear> {
        self.unreconciled_years.borrow().clone()
    }

    /// `grid.cell(line, label)`.
    pub fn cell(&self, line: &str, label: &str) -> Option<GridCell<'t>> {
        self.cells.get(&Key(line, label)).copied()
    }

    /// `label in grid.periods`.
    pub fn has_period(&self, label: &str) -> bool {
        self.periods.contains_key(label)
    }

    /// `grid.period(label)`: `KeyError` when it is not a column.
    pub fn period(&self, label: &str) -> PyResult<&'t PyDict> {
        self.periods.get(label).copied().ok_or_else(|| PyError::key(format!("{label:?}")))
    }

    /// `label in grid.quarters`.
    pub fn is_quarter(&self, label: &str) -> bool {
        self.quarter_set.contains(label)
    }

    /// `grid.quarters + grid.years`.
    pub fn columns(&self) -> Vec<String> {
        self.quarters.iter().chain(&self.years).cloned().collect()
    }

    /// `grid.next_id()`: `D{counter}`, then the counter advances.
    pub fn next_id(&self) -> String {
        let id = self.counter.get();
        self.counter.set(id + 1);
        format!("D{id}")
    }

    /// The next id `next_id()` would allocate.
    pub fn counter(&self) -> i64 {
        self.counter.get()
    }

    /// `_fact(grid, key, label, kind, value, unit, formula, op, inputs,
    /// period_label)` with the keyword defaults; the builder methods on
    /// [`DerivedFact`] set the keywords. The id is allocated here.
    #[allow(clippy::too_many_arguments)]
    pub(crate) fn fact(
        &self,
        key: impl Into<String>,
        label: impl Into<String>,
        kind: &'static str,
        value: f64,
        unit: &'static str,
        formula: impl Into<String>,
        op: &'static str,
        inputs: Vec<String>,
        period_label: &str,
    ) -> PyResult<DerivedFact> {
        let period = self.period(period_label)?;
        let key = key.into();
        let display = if MULTIPLE_KEYS.contains(&key.as_str()) { "multiple" } else { "percent" };
        Ok(DerivedFact {
            label: label.into(),
            kind,
            value,
            unit,
            formula: formula.into(),
            op,
            inputs,
            period_key: index(period, "key")?.clone(),
            end: index(period, "end")?.clone(),
            start: get(period, "start").clone(),
            period_label: period_label.to_string(),
            line: None,
            note: None,
            aliases: Vec::new(),
            params: PyDict::default(),
            evidence_id: self.next_id(),
            display,
            earnings_scope: None,
            earnings_scope_basis: None,
            earnings_context: None,
            valid_period: true,
            key,
        })
    }
}

/// `fact.value` / `fact.evidence_id` by position.
pub(crate) fn id_of(facts: &[DerivedFact], position: usize) -> String {
    facts[position].evidence_id.clone()
}

/// Append a fact and return its position.
pub(crate) fn push(facts: &mut Vec<DerivedFact>, fact: DerivedFact) -> usize {
    facts.push(fact);
    facts.len() - 1
}

// -------------------------------------------------------------- analyze --

/// `analytics.Analysis`.
#[derive(Clone, Debug, PartialEq)]
pub struct Analysis {
    pub derived: Vec<DerivedFact>,
    pub notes: Vec<String>,
    pub movers: Vec<String>,
    pub headline: Vec<report::HeadlineRow>,
    pub series: Vec<report::Chart>,
}

impl Analysis {
    /// The dataclass fields in order: `derived` (each `to_dict()`), `notes`,
    /// `movers`, `headline`, `series`.
    pub fn to_json(&self) -> PyResult<Value> {
        let mut out = Map::new();
        out.insert("derived".into(), Value::Array(self.derived.iter().map(DerivedFact::to_json).collect::<PyResult<_>>()?));
        out.insert("notes".into(), Value::Array(self.notes.iter().cloned().map(Value::String).collect()));
        out.insert("movers".into(), Value::Array(self.movers.iter().cloned().map(Value::String).collect()));
        out.insert("headline".into(), Value::Array(self.headline.iter().map(report::HeadlineRow::to_json).collect()));
        let mut charts = Map::new();
        for chart in &self.series {
            charts.insert(chart.chart.to_string(), chart.to_json());
        }
        out.insert("series".into(), Value::Object(charts));
        Ok(Value::Object(out))
    }
}

/// `change=(line, earlier, later)`.
#[derive(Clone, Copy, Debug)]
pub struct ChangeRequest<'a> {
    pub line: &'a str,
    pub earlier: &'a str,
    pub later: &'a str,
}

/// The derived facts before gating, in creation (= id) order, and the index
/// `analyze` keeps alongside them.
fn candidates(grid: &Grid, change: Option<ChangeRequest>, review: bool) -> PyResult<Vec<DerivedFact>> {
    let mut facts: Vec<DerivedFact> = Vec::new();
    growth_facts(grid, &mut facts)?;
    margin_facts(grid, &mut facts)?;
    expense_ratio_facts(grid, &mut facts)?;
    tax_rate_facts(grid, &mut facts)?;
    let mut index = amount_facts(grid, &mut facts)?;
    let ttm_index = ttm_facts(grid, &mut facts)?;
    for (key, position) in ttm_index {
        index.insert(key, position);
    }
    dependent_ratio_facts(grid, &mut facts, &mut index)?;
    update_by_key(&mut index, &facts);
    returns_and_credit_facts(grid, &mut facts, &mut index)?;
    conversion_and_liquidity_facts(grid, &mut facts)?;
    let so_far = by_key(&facts);
    change_facts(grid, &mut facts, &so_far)?;
    let so_far = by_key(&facts);
    streak_and_inflection_facts(grid, &mut facts, &so_far)?;
    seasonality_facts(grid, &mut facts)?;
    if let Some(change) = change {
        let mut full_index = index.clone();
        update_by_key(&mut full_index, &facts);
        crate::bridge::bridge_facts(grid, &mut facts, &full_index, change.line, change.earlier, change.later)?;
    }
    if review {
        let mut full_index = index.clone();
        update_by_key(&mut full_index, &facts);
        crate::review::review_facts(grid, &mut facts, &mut full_index)?;
    }
    Ok(facts)
}

/// `analyze(tables, start, change, review)`: every derived fact for the
/// built statements, numbered `D{start}...`, gated, plus notes, movers,
/// headline rows and chart series.
///
/// Uses the interpreter the goldens were captured with
/// ([`SumSemantics::GOLDEN`]); see [`analyze_with`].
pub fn analyze(tables: &PyDict, start: i64, change: Option<ChangeRequest>, review: bool) -> PyResult<Analysis> {
    analyze_with(tables, start, change, review, SumSemantics::GOLDEN)
}

/// [`analyze`] as a given CPython would run it. The only
/// interpreter-dependent step is `largest_movers` when a growth value is
/// NaN (timsort's run detection changed in 3.13); production runs 3.12.
pub fn analyze_with(
    tables: &PyDict,
    start: i64,
    change: Option<ChangeRequest>,
    review: bool,
    interpreter: SumSemantics,
) -> PyResult<Analysis> {
    let grid = Grid::new(tables, start)?;
    let facts = candidates(&grid, change, review)?;
    let (facts, unavailable_period_count) = period_safe_facts(&grid, facts);
    let (facts, unavailable_scope_count) = attribution_safe_facts(&grid, facts)?;
    let mut notes = data_notes(grid.tables)?;
    let reconciliation = grid.reconciliation_notes.borrow().clone();
    let unreconciled = if reconciliation.is_empty() {
        ""
    } else {
        ", or a fiscal-year trailing sum does not reconcile to the filed year"
    };
    notes.extend(reconciliation);
    if unavailable_period_count > 0 {
        notes.push(format!("{unavailable_period_count} dependent calculations are unavailable because a complete, consecutive trailing currency-flow window, compatible earnings attribution or matching equity dates could not be established{unreconciled}."));
    }
    if unavailable_scope_count > 0 {
        notes.push(format!("{unavailable_scope_count} dependent calculations are unavailable because complete, compatible earnings attribution or required source inputs could not be established."));
    }
    let movers = largest_movers(&grid, &facts, interpreter)?;
    let headline = headline(&grid, &facts)?;
    let series = series(&grid, &facts)?;
    Ok(Analysis { derived: facts, notes, movers, headline, series })
}

/// `analyze(**args)` with `args` in the golden encoding:
/// `{"tables": {...}, "start": 1, "change": null | [line, earlier, later],
/// "review": false}` (missing keys take Python's defaults). Returns the
/// `Analysis` in golden form.
pub fn analyze_value(args: &Value) -> PyResult<Value> {
    analyze_value_with(args, SumSemantics::GOLDEN)
}

/// [`analyze_value`] as a given CPython would run it (see [`analyze_with`]).
pub fn analyze_value_with(args: &Value, interpreter: SumSemantics) -> PyResult<Value> {
    let args = args.as_object().ok_or_else(|| PyError::type_error("analyze arguments must be an object"))?;
    let tables = match args.get("tables") {
        Some(Value::Object(map)) => codec::decode_map(map)?,
        Some(other) => return Err(unsupported(format!("tables must be an object, got {other}"))),
        None => return Err(PyError::type_error("analyze() missing 1 required positional argument: 'tables'")),
    };
    let start = match args.get("start") {
        None => 1,
        Some(value) => value.as_i64().ok_or_else(|| unsupported(format!("start must be an int, got {value}")))?,
    };
    let change_parts: Option<Vec<&str>> = match args.get("change") {
        None | Some(Value::Null) => None,
        Some(Value::Array(items)) if items.len() == 3 => Some(
            items
                .iter()
                .map(|item| item.as_str().ok_or_else(|| unsupported("change parts must be strings")))
                .collect::<PyResult<_>>()?,
        ),
        Some(other) => return Err(unsupported(format!("change must be [line, earlier, later], got {other}"))),
    };
    let change = change_parts.as_ref().map(|parts| ChangeRequest { line: parts[0], earlier: parts[1], later: parts[2] });
    let review = match args.get("review") {
        None | Some(Value::Null) => false,
        Some(Value::Bool(flag)) => *flag,
        Some(other) => return Err(unsupported(format!("review must be a bool, got {other}"))),
    };
    analyze_with(&tables, start, change, review, interpreter)?.to_json()
}

/// [`analyze_value`] over JSON text: one round trip for a binding.
pub fn analyze_json(args: &str) -> PyResult<String> {
    analyze_json_with(args, SumSemantics::GOLDEN)
}

/// [`analyze_json`] as a given CPython would run it (see [`analyze_with`]).
pub fn analyze_json_with(args: &str, interpreter: SumSemantics) -> PyResult<String> {
    let value: Value = serde_json::from_str(args).map_err(|error| unsupported(format!("analyze arguments are not JSON: {error}")))?;
    let result = analyze_value_with(&value, interpreter)?;
    serde_json::to_string(&result).map_err(|error| unsupported(format!("cannot serialize the analysis: {error}")))
}
