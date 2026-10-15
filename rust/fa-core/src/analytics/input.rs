//! The typed boundary of `analyze` and `ttm_facts`: which parts of the
//! statement tables the calculation reads, so a binding converts only those
//! (docs/rust/PHASE-5-SPEC.md R9, slice 5.P).
//!
//! `analyze` reads the tables through [`PyDict`] lookups. Three parts of the
//! numbered tables are never read, and together they are about a third of a
//! company's table nodes:
//!
//! - a table's `fiscal_identities` and a period's `fiscal_identity`: no
//!   calculation module names either key;
//! - a cell's [`CELL_SKIPPED_KEYS`] (`frame`, `filed`, `primary_doc`,
//!   `derived_from`): only `crate::periods`' statement-building functions
//!   name them, and `analyze` reaches `crate::periods` only through
//!   `trailing_window_dicts`, which reads none of them;
//! - inside a cell's `derivation_sources`, every key of a source except
//!   [`SOURCE_KEYS`]: sources are read only by the earnings-scope walk
//!   ([`crate::earnings`]), which reads a source's `concept`, `metric`,
//!   `earnings_scope`, `derived` and `derivation_sources`. The list
//!   structure (lengths, non-dict members, nesting) is kept, because the
//!   walk counts and bounds it.
//!
//! [`prune_tables`] applies the same rule to already converted tables; the
//! test below and `tests/analytics_behaviour.rs` show that `analyze` gives the
//! same result on pruned and full tables, and the binding's corpus shadow run
//! compares every company with Python.

use crate::value::{PyDict, PyValue};

/// Keys of a table dict that no calculation reads.
pub const TABLE_SKIPPED_KEYS: [&str; 1] = ["fiscal_identities"];
/// Keys of a cell dict that `analyze` and `ttm_facts` never read.
pub const CELL_SKIPPED_KEYS: [&str; 4] = ["frame", "filed", "primary_doc", "derived_from"];
/// Keys of a period dict that no calculation reads.
pub const PERIOD_SKIPPED_KEYS: [&str; 1] = ["fiscal_identity"];
/// The only keys read from a derivation source (at any depth).
pub const SOURCE_KEYS: [&str; 5] = ["concept", "metric", "earnings_scope", "derived", "derivation_sources"];

/// A derivation source with only [`SOURCE_KEYS`], recursively.
pub fn prune_source(source: &PyValue) -> PyValue {
    match source {
        PyValue::Dict(dict) => PyValue::Dict(
            dict.iter()
                .filter(|(key, _)| SOURCE_KEYS.contains(&key.as_str()))
                .map(|(key, value)| {
                    let value = if key == "derivation_sources" { prune_sources(value) } else { value.clone() };
                    (key.clone(), value)
                })
                .collect(),
        ),
        other => other.clone(),
    }
}

/// A `derivation_sources` value: a list keeps its members, each pruned.
pub fn prune_sources(value: &PyValue) -> PyValue {
    match value {
        PyValue::List(items) => PyValue::List(items.iter().map(prune_source).collect()),
        other => other.clone(),
    }
}

/// A cell without [`CELL_SKIPPED_KEYS`], its `derivation_sources` pruned.
pub fn prune_cell(cell: &PyValue) -> PyValue {
    match cell {
        PyValue::Dict(dict) => PyValue::Dict(
            dict.iter()
                .filter(|(key, _)| !CELL_SKIPPED_KEYS.contains(&key.as_str()))
                .map(|(key, value)| {
                    let value = if key == "derivation_sources" { prune_sources(value) } else { value.clone() };
                    (key.clone(), value)
                })
                .collect(),
        ),
        other => other.clone(),
    }
}

/// A period dict without [`PERIOD_SKIPPED_KEYS`].
pub fn prune_period(period: &PyValue) -> PyValue {
    match period {
        PyValue::Dict(dict) => PyValue::Dict(
            dict.iter()
                .filter(|(key, _)| !PERIOD_SKIPPED_KEYS.contains(&key.as_str()))
                .map(|(key, value)| (key.clone(), value.clone()))
                .collect(),
        ),
        other => other.clone(),
    }
}

fn prune_line(line: &PyValue) -> PyValue {
    match line {
        PyValue::Dict(dict) => PyValue::Dict(
            dict.iter()
                .map(|(key, value)| {
                    let value = match (key.as_str(), value) {
                        ("cells", PyValue::Dict(cells)) => {
                            PyValue::Dict(cells.iter().map(|(period, cell)| (period.clone(), prune_cell(cell))).collect())
                        }
                        _ => value.clone(),
                    };
                    (key.clone(), value)
                })
                .collect(),
        ),
        other => other.clone(),
    }
}

/// A statement table as the binding converts it.
pub fn prune_table(table: &PyValue) -> PyValue {
    match table {
        PyValue::Dict(dict) => PyValue::Dict(
            dict.iter()
                .filter(|(key, _)| !TABLE_SKIPPED_KEYS.contains(&key.as_str()))
                .map(|(key, value)| {
                    let value = match (key.as_str(), value) {
                        ("periods", PyValue::List(periods)) => PyValue::List(periods.iter().map(prune_period).collect()),
                        ("lines", PyValue::List(lines)) => PyValue::List(lines.iter().map(prune_line).collect()),
                        _ => value.clone(),
                    };
                    (key.clone(), value)
                })
                .collect(),
        ),
        other => other.clone(),
    }
}

/// `analyze`'s `tables` argument as the binding converts it.
pub fn prune_tables(tables: &PyDict) -> PyDict {
    tables.iter().map(|(statement, table)| (statement.clone(), prune_table(table))).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn dict(entries: Vec<(&str, PyValue)>) -> PyValue {
        PyValue::Dict(entries.into_iter().map(|(key, value)| (key.to_string(), value)).collect())
    }

    #[test]
    fn sources_keep_only_the_keys_the_scope_walk_reads() {
        let leaf = dict(vec![("concept", PyValue::str("NetIncomeLoss")), ("value", PyValue::Float(1.0)), ("derived", PyValue::Bool(false))]);
        let cell = dict(vec![
            ("value", PyValue::Float(4.0)),
            ("accession", PyValue::str("0001")),
            ("filed", PyValue::str("2025-01-31")),
            ("derived", PyValue::Bool(true)),
            ("derivation_sources", PyValue::List(vec![leaf.clone(), PyValue::Int(3)])),
        ]);
        let PyValue::Dict(pruned) = prune_cell(&cell) else { panic!() };
        assert_eq!(pruned.keys().collect::<Vec<_>>(), ["value", "accession", "derived", "derivation_sources"]);
        let PyValue::List(sources) = &pruned["derivation_sources"] else { panic!() };
        assert_eq!(sources.len(), 2);
        assert_eq!(sources[1], PyValue::Int(3));
        let PyValue::Dict(source) = &sources[0] else { panic!() };
        assert_eq!(source.keys().collect::<Vec<_>>(), ["concept", "derived"]);
    }
}
