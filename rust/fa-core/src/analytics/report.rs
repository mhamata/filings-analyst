//! The report card `analyze` returns beside the facts: data-quality notes
//! (`data_notes`), the latest quarter's largest movers, the headline rows
//! and the chart series. All read the gated facts and the grid only.

use std::collections::BTreeSet;

use serde_json::{Map, Value};

use crate::catalog::STATEMENTS;
use crate::codec;
use crate::error::PyResult;
use crate::pysort::sort_indices;
use crate::pysum::SumSemantics;
use crate::labels::year_ago_label;
use crate::value::{get, index, PyDict, PyValue};

use crate::date::Date;

use super::{
    as_text, axis_statement, by_key, find_line_item, index_get, line_item, statement_table, table_periods,
    unsupported, DerivedFact, Grid, HEADLINE_ROWS, SERIES_LINES,
};

/// `f"{v:,.0f}"` for a float: round half to even on the exact binary value,
/// thousands separated by commas, `-0` for negative values that round to
/// zero, and `nan` / `inf` / `-inf`.
pub fn format_thousands(value: f64) -> String {
    if value.is_nan() {
        return "nan".into();
    }
    if value.is_infinite() {
        return if value > 0.0 { "inf".into() } else { "-inf".into() };
    }
    // An integral double prints exactly with `{:.0}`.
    let digits = format!("{:.0}", value.round_ties_even().abs());
    let mut grouped = String::with_capacity(digits.len() + digits.len() / 3 + 1);
    if value.is_sign_negative() {
        grouped.push('-');
    }
    for (position, digit) in digits.chars().enumerate() {
        if position > 0 && (digits.len() - position) % 3 == 0 {
            grouped.push(',');
        }
        grouped.push(digit);
    }
    grouped
}

/// `f"{value:,.0f}"` for the Python value a restatement entry carries.
fn format_amount(value: &PyValue) -> PyResult<String> {
    match value {
        PyValue::Float(f) => Ok(format_thousands(*f)),
        // int.__format__ with 'f' converts to float first.
        PyValue::Int(i) => Ok(format_thousands(*i as f64)),
        PyValue::Bool(b) => Ok(format_thousands(f64::from(u8::from(*b)))),
        other => Err(unsupported(format!("formatting a {} with ',.0f'", other.type_name()))),
    }
}

fn list(value: &PyValue, what: &str) -> PyResult<Vec<PyValue>> {
    match value {
        PyValue::List(items) => Ok(items.clone()),
        other => Err(unsupported(format!("{what} is a {}, not a list", other.type_name()))),
    }
}

fn dict(value: &PyValue, what: &str) -> PyResult<PyDict> {
    match value {
        PyValue::Dict(dict) => Ok(dict.clone()),
        other => Err(unsupported(format!("{what} is a {}, not a dict", other.type_name()))),
    }
}

/// `_SPINE_LINES[statement]`: the line whose periods are the statement's
/// columns (`fa/statements.py`, `spine=True`).
fn spine_line(statement: &str) -> &'static str {
    match statement {
        "income" => "revenue",
        "balance" => "total_assets",
        _ => "operating_cash_flow",
    }
}

/// `_TRUNCATION_DAYS`: more days than one fiscal quarter (13 or 14 weeks).
const TRUNCATION_DAYS: i64 = 100;

/// `_iso_date(value)`: an exact `YYYY-MM-DD` string as a date.
fn iso_date(value: &PyValue) -> Option<Date> {
    match value {
        PyValue::Str(text) => Date::parse_iso_strict(text),
        _ => None,
    }
}

/// `_latest_column(table)`: the latest parseable column end.
fn latest_column(table: &PyDict) -> PyResult<Option<Date>> {
    let mut latest: Option<Date> = None;
    for period in table_periods(table)? {
        if let Some(end) = iso_date(get(period, "end")) {
            latest = Some(latest.map_or(end, |seen| seen.max(end)));
        }
    }
    Ok(latest)
}

/// `_unshown_note(table, statement, unshown)`: why lines the filer reports
/// are missing from a statement whose spine has no column for them.
fn unshown_note(table: &PyDict, statement: &str, unshown: &[&str]) -> PyResult<Option<String>> {
    if unshown.is_empty() {
        return Ok(None);
    }
    let name = as_text(index(table, "label")?, "a table label")?.to_lowercase();
    let spine = line_item(spine_line(statement))?.label_lower;
    let lines = unshown.join(", ");
    if table_periods(table)?.is_empty() {
        return Ok(Some(format!(
            "The {name} has no columns: the catalog finds no quarterly or annual {spine} figure under a concept it \
             recognises in the periods read. These lines are filed but not shown, and figures derived from them are \
             not computed: {lines}."
        )));
    }
    let when = match latest_column(table)? {
        Some(latest) => format!(" ({})", latest.isoformat()),
        None => String::new(),
    };
    Ok(Some(format!(
        "Filed for periods after the {name}'s latest column{when} but not shown, because the catalog finds no \
         quarterly or annual {spine} figure for those periods: {lines}."
    )))
}

/// `_truncation_note(tables)`: the income statement's columns stop more than
/// a quarter before the balance sheet's.
fn truncation_note(tables: &PyDict) -> PyResult<Option<String>> {
    let (Some(income), Some(balance)) = (statement_table(tables, "income")?, statement_table(tables, "balance")?) else {
        return Ok(None);
    };
    let (Some(income_end), Some(balance_end)) = (latest_column(income)?, latest_column(balance)?) else {
        return Ok(None);
    };
    if balance_end.days_since(income_end) <= TRUNCATION_DAYS {
        return Ok(None);
    }
    let name = as_text(index(income, "label")?, "a table label")?.to_lowercase();
    let spine = line_item(spine_line("income"))?.label_lower;
    let end = income_end.isoformat();
    let balance_name = as_text(index(balance, "label")?, "a table label")?.to_lowercase();
    let mut note = format!(
        "The {name}'s latest column ends {end} but the {balance_name}'s ends {}: the catalog finds no quarterly or \
         annual {spine} figure after {end}, so later {name} periods are not shown.",
        balance_end.isoformat()
    );
    // The income statement is built here, so there is always an axis.
    let axis = axis_statement(tables)?.ok_or_else(|| unsupported("no axis statement"))?;
    if axis == "income" {
        note.push_str(&format!(" Derived figures follow the {name}'s columns and do not extend past {end}."));
    } else {
        let axis_table = statement_table(tables, axis)?.ok_or_else(|| unsupported("no axis statement"))?;
        let axis_name = as_text(index(axis_table, "label")?, "a table label")?.to_lowercase();
        note.push_str(&format!(" Derived figures use the {axis_name}'s columns, so no {name} figure is derived after {end}."));
    }
    Ok(Some(note))
}

/// `data_notes(tables)`: plain-language notes for derived Q4 and YTD
/// quarters, untagged lines, missing quarters, restatements, unit changes,
/// a stale income axis and lines filed outside the columns, in Python's order.
pub fn data_notes(tables: &PyDict) -> PyResult<Vec<String>> {
    let mut notes: Vec<String> = Vec::new();
    let mut derived_annual: Vec<String> = Vec::new();
    let mut derived_ytd: Vec<String> = Vec::new();
    let mut not_tagged: Vec<String> = Vec::new();
    let mut coverage: Vec<String> = Vec::new();
    for statement in STATEMENTS {
        let Some(table) = statement_table(tables, statement)? else { continue };
        let flags = dict(index(table, "flags")?, "flags")?;
        let periods = table_periods(table)?;
        let mut tagged_lines = 0usize;
        for line in list(index(table, "lines")?, "lines")? {
            if index(&dict(&line, "a line")?, "tagged")?.truthy() {
                tagged_lines += 1;
            }
        }
        // `table['label'].lower()`, read only where a phrase needs it.
        let table_label = || as_text(index(table, "label")?, "a table label").map(str::to_lowercase);
        let derived_quarters = list(index(&flags, "derived_quarters")?, "derived_quarters")?;
        for (source, bucket) in [("annual", &mut derived_annual), ("year_to_date", &mut derived_ytd)] {
            let entries: Vec<PyDict> = derived_quarters
                .iter()
                .map(|entry| dict(entry, "a derived-quarter entry"))
                .collect::<PyResult<Vec<_>>>()?
                .into_iter()
                .filter(|entry| get(entry, "from").as_str() == Some(source))
                .collect();
            if entries.is_empty() {
                continue;
            }
            let mut lines: BTreeSet<String> = BTreeSet::new();
            let mut period_keys: Vec<PyValue> = Vec::new();
            for entry in &entries {
                lines.insert(as_text(index(entry, "line")?, "a line key")?.to_string());
                period_keys.push(index(entry, "period")?.clone());
            }
            let mut labels: Vec<&str> = Vec::new();
            for period in &periods {
                if period_keys.contains(index(period, "key")?) {
                    labels.push(as_text(index(period, "label")?, "a period label")?);
                }
            }
            let which = if tagged_lines > 0 && (lines.len() as f64) >= 0.7 * (tagged_lines as f64) {
                format!("every {} line", table_label()?)
            } else {
                let names = lines.iter().map(|line| line_item(line).map(|item| item.label_lower)).collect::<PyResult<Vec<_>>>()?;
                format!("{}: {}", table_label()?, names.join(", "))
            };
            bucket.push(format!("{which} for {}", labels.join(", ")));
        }
        // A line the filer reports for periods the columns do not reach is not
        // "not tagged"; it gets its own note. `flags.get("filed_after_columns") or []`.
        let filed: Vec<PyValue> = match get(&flags, "filed_after_columns") {
            value if !value.truthy() => Vec::new(),
            value => list(value, "filed_after_columns")?,
        };
        for line in list(index(&flags, "not_tagged")?, "not_tagged")? {
            let item = line_item(as_text(&line, "a line key")?)?;
            if !item.optional && !filed.contains(&line) {
                not_tagged.push(item.label_lower.to_string());
            }
        }
        let mut unshown: BTreeSet<&str> = BTreeSet::new();
        for line in &filed {
            let item = line_item(as_text(line, "a line key")?)?;
            if !item.optional {
                unshown.insert(item.label_lower);
            }
        }
        let unshown: Vec<&str> = unshown.into_iter().collect();
        if let Some(note) = unshown_note(table, statement, &unshown)? {
            coverage.push(note);
        }
        for entry in list(index(&flags, "missing_quarters")?, "missing_quarters")? {
            let entry = dict(&entry, "a missing-quarter entry")?;
            let entry_periods = list(index(&entry, "periods")?, "periods")?;
            let mut labels: Vec<&str> = Vec::new();
            for period in &periods {
                if entry_periods.contains(index(period, "key")?) {
                    labels.push(as_text(index(period, "label")?, "a period label")?);
                }
            }
            let item = line_item(as_text(index(&entry, "line")?, "a line key")?)?;
            notes.push(format!("{} is not tagged for {}.", item.label, labels.join(", ")));
        }
        // A fourth quarter withheld because its year was restated after its
        // quarters is filed, not untagged; the statement builder wrote its note.
        // `flags.get("withheld_quarters") or []`.
        let withheld: Vec<PyValue> = match get(&flags, "withheld_quarters") {
            value if !value.truthy() => Vec::new(),
            value => list(value, "withheld_quarters")?,
        };
        for entry in withheld {
            let entry = dict(&entry, "a withheld-quarter entry")?;
            notes.push(as_text(index(&entry, "note")?, "a withheld-quarter note")?.to_string());
        }
        for entry in list(index(&flags, "restatements")?, "restatements")? {
            let entry = dict(&entry, "a restatement entry")?;
            let wanted = index(&entry, "period")?;
            let mut label: Option<String> = None;
            for period in &periods {
                if index(period, "key")? == wanted {
                    label = Some(as_text(index(period, "label")?, "a period label")?.to_string());
                    break;
                }
            }
            let label = match label {
                Some(label) => label,
                None => wanted.py_str(),
            };
            let mut versions: Vec<String> = Vec::new();
            for version in list(index(&entry, "values")?, "values")? {
                let version = dict(&version, "a restated value")?;
                versions.push(format!("{} filed {}", format_amount(index(&version, "value")?)?, index(&version, "filed")?.py_str()));
            }
            let item = line_item(as_text(index(&entry, "line")?, "a line key")?)?;
            notes.push(format!(
                "{} for {label} was restated in a later filing ({}); the latest filed value is used.",
                item.label,
                versions.join("; ")
            ));
        }
        for entry in list(index(&flags, "unit_changes")?, "unit_changes")? {
            let entry = dict(&entry, "a unit-change entry")?;
            let units = list(index(&entry, "units")?, "units")?
                .iter()
                .map(|unit| as_text(unit, "a unit").map(str::to_string))
                .collect::<PyResult<Vec<_>>>()?;
            let item = line_item(as_text(index(&entry, "line")?, "a line key")?)?;
            notes.push(format!(
                "{} is also tagged in {}; only {} values are used.",
                item.label,
                units.join(", "),
                item.unit
            ));
        }
    }
    if !derived_ytd.is_empty() {
        notes.insert(
            0,
            format!(
                "Quarterly figures are derived from the year-to-date amounts the filer reports ({}).",
                derived_ytd.join("; ")
            ),
        );
    }
    if !derived_annual.is_empty() {
        notes.insert(
            0,
            format!(
                "Fourth-quarter figures are derived as the fiscal year minus the first three quarters ({}).",
                derived_annual.join("; ")
            ),
        );
    }
    if !not_tagged.is_empty() {
        let unique: BTreeSet<String> = not_tagged.into_iter().collect();
        notes.push(format!(
            "Not tagged by the filer in these statements: {}.",
            unique.into_iter().collect::<Vec<_>>().join(", ")
        ));
    }
    if let Some(note) = truncation_note(tables)? {
        notes.push(note);
    }
    notes.extend(coverage);
    Ok(notes)
}

/// `largest_movers(grid, facts, limit=4)`: evidence ids of the latest
/// quarter's largest year-over-year moves, `sort(key=abs(value),
/// reverse=True)` (stable; NaN keys ordered as the interpreter's timsort
/// orders them), excluding diluted shares.
pub fn largest_movers(grid: &Grid, facts: &[DerivedFact], interpreter: SumSemantics) -> PyResult<Vec<String>> {
    const LIMIT: usize = 4;
    let Some(latest) = grid.quarters.last() else { return Ok(Vec::new()) };
    let candidates: Vec<&DerivedFact> = facts
        .iter()
        .filter(|fact| fact.key.ends_with("_yoy") && &fact.period_label == latest && fact.line != Some("shares_diluted"))
        .collect();
    let keys: Vec<f64> = candidates.iter().map(|fact| fact.value.abs()).collect();
    let order = sort_indices(&keys, true, interpreter)?;
    Ok(order.into_iter().take(LIMIT).map(|position| candidates[position].evidence_id.clone()).collect())
}

/// One side of a headline row (`_cell_summary` or a derived fact's).
#[derive(Clone, Debug, PartialEq)]
pub struct Summary {
    pub value: f64,
    pub unit: &'static str,
    pub period_label: String,
    pub evidence_id: PyValue,
}

impl Summary {
    fn to_json(&self) -> Value {
        let mut out = Map::new();
        out.insert("value".into(), codec::float(self.value));
        out.insert("unit".into(), Value::String(self.unit.into()));
        out.insert("period_label".into(), Value::String(self.period_label.clone()));
        out.insert("evidence_id".into(), codec::encode(&self.evidence_id).unwrap_or(Value::Null));
        Value::Object(out)
    }
}

/// A headline row: `{key, label, latest, prior, change}`.
#[derive(Clone, Debug, PartialEq)]
pub struct HeadlineRow {
    pub key: &'static str,
    pub label: &'static str,
    pub latest: Summary,
    pub prior: Option<Summary>,
    /// `(value, unit)`: `pp` for ratios, else `ratio` growth.
    pub change: Option<(f64, &'static str)>,
}

impl HeadlineRow {
    pub fn to_json(&self) -> Value {
        let mut out = Map::new();
        out.insert("key".into(), Value::String(self.key.into()));
        out.insert("label".into(), Value::String(self.label.into()));
        out.insert("latest".into(), self.latest.to_json());
        out.insert("prior".into(), self.prior.as_ref().map_or(Value::Null, Summary::to_json));
        out.insert(
            "change".into(),
            self.change.map_or(Value::Null, |(value, unit)| {
                let mut change = Map::new();
                change.insert("value".into(), codec::float(value));
                change.insert("unit".into(), Value::String(unit.into()));
                Value::Object(change)
            }),
        );
        Value::Object(out)
    }
}

/// `headline(grid, facts)`: the latest quarter, the year-ago quarter (or the
/// previous column when the year-ago one is missing) and the change.
pub fn headline(grid: &Grid, facts: &[DerivedFact]) -> PyResult<Vec<HeadlineRow>> {
    let Some(latest) = grid.quarters.last() else { return Ok(Vec::new()) };
    let mut prior = year_ago_label(Some(latest));
    if !prior.as_deref().is_some_and(|label| grid.has_period(label)) {
        prior = if grid.quarters.len() > 1 { Some(grid.quarters[grid.quarters.len() - 2].clone()) } else { None };
    }
    let index = by_key(facts);
    let mut rows = Vec::new();
    for (key, label) in HEADLINE_ROWS {
        let (now, then) = if let Some(item) = find_line_item(key) {
            let summary = |period_label: &str| -> PyResult<Option<Summary>> {
                grid.cell(key, period_label)
                    .map(|cell| {
                        Ok(Summary {
                            value: cell.value()?,
                            unit: item.unit,
                            period_label: period_label.to_string(),
                            evidence_id: get(cell.dict, "evidence_id").clone(),
                        })
                    })
                    .transpose()
            };
            let now = summary(latest)?;
            let then = match &prior {
                Some(prior) => summary(prior)?,
                None => None,
            };
            (now, then)
        } else {
            let summary = |period_label: &str| {
                index_get(&index, key, period_label).map(|position| {
                    let fact = &facts[position];
                    Summary {
                        value: fact.value,
                        unit: fact.unit,
                        period_label: period_label.to_string(),
                        evidence_id: PyValue::Str(fact.evidence_id.clone()),
                    }
                })
            };
            (summary(latest), prior.as_deref().and_then(summary))
        };
        let Some(now) = now else { continue };
        let change = match &then {
            None => None,
            Some(then) if now.unit == "ratio" => Some(((now.value - then.value) * 100.0, "pp")),
            Some(then) if then.value != 0.0 => Some((super::div(now.value - then.value, then.value.abs())?, "ratio")),
            Some(_) => None,
        };
        rows.push(HeadlineRow { key, label, latest: now, prior: then, change });
    }
    Ok(rows)
}

/// One chart line: `{key, label, unit, values}` (None where untagged).
#[derive(Clone, Debug, PartialEq)]
pub struct SeriesLine {
    pub key: &'static str,
    pub label: String,
    pub unit: &'static str,
    pub values: Vec<Option<f64>>,
}

/// One chart: `{periods, lines}` under its name.
#[derive(Clone, Debug, PartialEq)]
pub struct Chart {
    pub chart: &'static str,
    pub periods: Vec<String>,
    pub lines: Vec<SeriesLine>,
}

impl Chart {
    pub fn to_json(&self) -> Value {
        let mut out = Map::new();
        out.insert("periods".into(), Value::Array(self.periods.iter().cloned().map(Value::String).collect()));
        let lines = self
            .lines
            .iter()
            .map(|line| {
                let mut map = Map::new();
                map.insert("key".into(), Value::String(line.key.into()));
                map.insert("label".into(), Value::String(line.label.clone()));
                map.insert("unit".into(), Value::String(line.unit.into()));
                map.insert("values".into(), Value::Array(line.values.iter().map(|v| v.map_or(Value::Null, codec::float)).collect()));
                Value::Object(map)
            })
            .collect();
        out.insert("lines".into(), Value::Array(lines));
        Value::Object(out)
    }
}

/// `series(grid, facts)`: quarterly values per chart, in column order.
pub fn series(grid: &Grid, facts: &[DerivedFact]) -> PyResult<Vec<Chart>> {
    let index = by_key(facts);
    let mut charts = Vec::new();
    for (chart, keys) in SERIES_LINES {
        let mut lines = Vec::new();
        for key in keys.iter().copied() {
            let (values, unit, label) = if let Some(item) = find_line_item(key) {
                let values = grid
                    .quarters
                    .iter()
                    .map(|label| grid.cell(key, label).map(|cell| cell.value()).transpose())
                    .collect::<PyResult<Vec<_>>>()?;
                (values, item.unit, item.label.to_string())
            } else {
                let found: Vec<Option<&DerivedFact>> =
                    grid.quarters.iter().map(|label| index_get(&index, key, label).map(|position| &facts[position])).collect();
                let values = found.iter().map(|fact| fact.map(|fact| fact.value)).collect();
                let unit = found.iter().flatten().next().map_or("ratio", |fact| fact.unit);
                let label = found.iter().flatten().next().map_or_else(|| key.replace('_', " "), |fact| fact.label.clone());
                (values, unit, label)
            };
            if values.iter().any(Option::is_some) {
                lines.push(SeriesLine { key, label, unit, values });
            }
        }
        if !lines.is_empty() {
            charts.push(Chart { chart, periods: grid.quarters.clone(), lines });
        }
    }
    Ok(charts)
}

#[cfg(test)]
mod tests {
    use super::*;

    // f"{v:,.0f}": half-even on the exact binary value (Python 3.14.6 probe).
    #[test]
    fn thousands_format_matches_python() {
        assert_eq!(format_thousands(2.5), "2");
        assert_eq!(format_thousands(3.5), "4");
        assert_eq!(format_thousands(-0.4), "-0");
        assert_eq!(format_thousands(-0.0), "-0");
        assert_eq!(format_thousands(0.5000000000000001), "1");
        assert_eq!(format_thousands(1234567.5), "1,234,568");
        assert_eq!(format_thousands(999.5), "1,000");
        assert_eq!(format_thousands(-1e22), "-10,000,000,000,000,000,000,000");
        assert_eq!(format_thousands(94_930_000_000.0), "94,930,000,000");
        assert_eq!(format_thousands(f64::NAN), "nan");
        assert_eq!(format_thousands(f64::NEG_INFINITY), "-inf");
        assert_eq!(format_thousands(123.0), "123");
    }
}
