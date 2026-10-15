//! Change bridges (`fa/bridge.py` data and lookups, `analytics.bridge_facts`
//! arithmetic): one line's change between two periods, each component's
//! signed contribution, and the residual the components leave unexplained.
//!
//! The question parsing in `fa/bridge.py` (`amounts_in`,
//! `is_change_question`, `change_periods`) is language processing over the
//! user's text and stays in Python.

use std::borrow::Cow;

use crate::analytics::{aliases, find_line_item, id_of, index_get, params, push, DerivedFact, FactIndex, Grid};
use crate::catalog::BRIDGES;
use crate::error::PyResult;
use crate::pysum::py_sum_iter;
use crate::value::PyValue;

/// `BRIDGES[line]["components"]`: `(component key, sign)` pairs.
pub fn components(line: &str) -> Option<&'static [(&'static str, i64)]> {
    BRIDGES.iter().find(|(name, _)| *name == line).map(|(_, components)| *components)
}

/// `bridge._ALIASES_TO_LINE`.
const ALIASES_TO_LINE: [(&str, &str); 5] = [
    ("free_cash_flow", "free_cash_flow"),
    ("ocf", "operating_cash_flow"),
    ("gross_margin", "gross_profit"),
    ("operating_margin", "operating_income"),
    ("net_margin", "net_income"),
];

/// `bridgeable_line(focus_metrics)`: the first metric the user named that a
/// bridge explains.
pub fn bridgeable_line(focus_metrics: &[&str]) -> Option<&'static str> {
    focus_metrics.iter().find_map(|key| {
        let line = ALIASES_TO_LINE.iter().find(|(alias, _)| alias == key).map_or(*key, |(_, line)| *line);
        BRIDGES.iter().find(|(name, _)| *name == line).map(|(name, _)| *name)
    })
}

/// `component_label(key)`: the catalogue label, else the key with spaces.
pub fn component_label(key: &str) -> Cow<'static, str> {
    match find_line_item(key) {
        Some(item) => Cow::Borrowed(item.label),
        None => Cow::Owned(key.replace('_', " ")),
    }
}

/// `component_label(key).lower() if key in _LINE_KEYS else key.replace("_", " ")`.
fn lower_label(key: &str) -> Cow<'static, str> {
    match find_line_item(key) {
        Some(item) => Cow::Borrowed(item.label_lower),
        None => Cow::Owned(key.replace('_', " ")),
    }
}

/// `swing_words(delta, sign)`.
pub fn swing_words(delta: f64, _sign: i64) -> &'static str {
    if delta >= 0.0 {
        "added"
    } else {
        "took"
    }
}

/// `lookup(key, label)` in `bridge_facts`: a derived fact first, then a cell.
fn lookup(grid: &Grid, facts: &[DerivedFact], index: &FactIndex, key: &str, label: &str) -> PyResult<Option<(String, f64)>> {
    if let Some(position) = index_get(index, key, label) {
        return Ok(Some((id_of(facts, position), facts[position].value)));
    }
    match grid.cell(key, label) {
        Some(cell) => Ok(Some((cell.id.to_string(), cell.value()?))),
        None => Ok(None),
    }
}

/// `bridge_facts(grid, index, line, earlier, later)`: the change in `line`,
/// each component's `sign * (later - earlier)`, and the residual
/// `change - sum(components)` when any component exists.
pub fn bridge_facts(
    grid: &Grid,
    facts: &mut Vec<DerivedFact>,
    index: &FactIndex,
    line: &str,
    earlier: &str,
    later: &str,
) -> PyResult<()> {
    let Some(components) = components(line) else { return Ok(()) };
    let later_source = lookup(grid, facts, index, line, later)?;
    let earlier_source = lookup(grid, facts, index, line, earlier)?;
    let (Some(later_source), Some(earlier_source)) = (later_source, earlier_source) else { return Ok(()) };
    let label_text = lower_label(line);
    let line_key = find_line_item(line).map(|item| item.key);
    let change = grid
        .fact(
            format!("{line}_change"),
            format!("change in {label_text}, {earlier} to {later}"),
            "bridge",
            later_source.1 - earlier_source.1,
            "USD",
            format!("{label_text} {later} \u{2212} {label_text} {earlier}"),
            "diff",
            vec![later_source.0, earlier_source.0],
            later,
        )?
        .line_opt(line_key)
        .aliases(
            std::iter::once(label_text.clone())
                .chain(aliases(&[&[
                    "change", "fell", "rose", "dropped", "declined", "increased", "decreased", "swing", "moved",
                    "the drop", "the decline", "the increase",
                ]]))
                .collect(),
        )
        .params(params([("from", PyValue::str(earlier))]));
    let change = push(facts, change);
    let mut parts: Vec<usize> = Vec::new();
    for (key, sign) in components.iter().copied() {
        let a = lookup(grid, facts, index, key, later)?;
        let b = lookup(grid, facts, index, key, earlier)?;
        let (Some(a), Some(b)) = (a, b) else { continue };
        let name = lower_label(key);
        let item_aliases: &[&'static str] = find_line_item(key).map_or(&[], |item| item.aliases);
        let mut fact_aliases = aliases(&[item_aliases]);
        fact_aliases.push(name.clone());
        fact_aliases.extend(aliases(&[&["added", "took", "swing", "contribution", "drag", "boost", "offset", "helped", "hurt", "weighed"]]));
        let fact = grid
            .fact(
                format!("{key}_bridge"),
                format!("{name}: contribution to the change in {label_text}, {earlier} to {later}"),
                "bridge",
                // int sign * float: exact for +1 / -1.
                sign as f64 * (a.1 - b.1),
                "USD",
                format!("{}({name} {later} \u{2212} {name} {earlier})", if sign > 0 { "+" } else { "\u{2212}" }),
                "signed_diff",
                vec![a.0, b.0],
                later,
            )?
            .line_opt(find_line_item(key).map(|item| item.key))
            .aliases(fact_aliases)
            .params(params([("sign", PyValue::Int(i128::from(sign))), ("from", PyValue::str(earlier))]));
        parts.push(push(facts, fact));
    }
    if !parts.is_empty() {
        let explained = py_sum_iter(parts.iter().map(|position| facts[*position].value));
        let mut inputs = vec![id_of(facts, change)];
        inputs.extend(parts.iter().map(|position| id_of(facts, *position)));
        let fact = grid
            .fact(
                format!("{line}_bridge_other"),
                format!("other items: the part of the change in {label_text} the listed components do not explain, {earlier} to {later}"),
                "bridge",
                facts[change].value - explained,
                "USD",
                "change \u{2212} sum of the listed components",
                "residual_sum",
                inputs,
                later,
            )?
            .aliases(aliases(&[&["other items", "everything else", "the rest", "unexplained", "other movements", "remainder", "residual"]]))
            .params(params([("from", PyValue::str(earlier))]));
        push(facts, fact);
    }
    Ok(())
}
