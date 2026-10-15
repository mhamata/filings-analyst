//! The derived-fact families of `fa/analytics.py`, in the order `analyze`
//! creates them. Each function appends to the creation-ordered fact list
//! (ids are allocated as facts are created) and, where Python returns or
//! mutates an index, keeps that index of positions.

use std::borrow::Cow;
use std::collections::HashMap;

use crate::earnings::compatible_earnings_dicts;
use crate::error::{PyError, PyResult};
use crate::labels::{parse_label, prior_quarter_label, year_ago_label};
use crate::periods::trailing_window_dicts;
use crate::pyfloat;
use crate::pysum::py_sum_iter;
use crate::value::{get, index as dict_index, py_eq, to_float, PyDict, PyValue};

use super::report::format_thousands;

use super::{
    aliases, div, find_line_item, id_of, index_get, index_set, item, params, push, truthy, DerivedFact, FactIndex,
    Grid, GridCell, EXPENSE_RATIOS, GROWTH_GAPS, GROWTH_LINES, MARGINS, QOQ_LINES, TTM_ALIASES, TTM_LINES,
};

/// `trailing_labels(grid, label, count)`: the quarter and the (count - 1)
/// before it, newest first, when every one of them is a column.
pub fn trailing_labels(grid: &Grid, label: &str, count: usize) -> Option<Vec<String>> {
    let mut labels = vec![label.to_string()];
    while labels.len() < count {
        let prior = prior_quarter_label(labels.last().map(String::as_str))?;
        if !grid.has_period(&prior) {
            return None;
        }
        labels.push(prior);
    }
    Some(labels)
}

/// `_matching_windows(*facts)`: every fact valid, with a truthy start, and
/// the same `(start, end)` as the first.
fn matching_windows(facts: &[&DerivedFact]) -> bool {
    !facts.is_empty()
        && facts.iter().all(|fact| {
            fact.valid_period && fact.start.truthy() && py_eq(&fact.start, &facts[0].start) && py_eq(&fact.end, &facts[0].end)
        })
}

/// `(annual.get("start"), annual.get("end")) == window`.
fn same_window(annual: &PyDict, window: (&str, &str)) -> bool {
    py_eq(get(annual, "start"), &PyValue::Str(window.0.to_string()))
        && py_eq(get(annual, "end"), &PyValue::Str(window.1.to_string()))
}

/// `fiscal_year_mismatch(grid, line, window, total)`: the annual column and
/// the line's filed cell there when a trailing window closing at that fiscal
/// year end does not reconcile to it (other dates, or a value that is not
/// exactly equal). None without such a column or cell, or when they agree.
pub fn fiscal_year_mismatch<'t>(
    grid: &Grid<'t>,
    line: &str,
    window: (&str, &str),
    total: f64,
) -> PyResult<Option<(String, GridCell<'t>)>> {
    let annual_kind = PyValue::Str("annual".to_string());
    let window_end = PyValue::Str(window.1.to_string());
    let year = grid
        .periods
        .iter()
        .find(|(_, period)| py_eq(get(period, "kind"), &annual_kind) && py_eq(get(period, "end"), &window_end))
        .map(|(label, _)| label.clone());
    let Some(year) = year else { return Ok(None) };
    let Some(annual) = grid.cell(line, &year) else { return Ok(None) };
    if same_window(annual.dict, window) && annual.value()? == total {
        return Ok(None);
    }
    Ok(Some((year, annual)))
}

/// `source_text(cell)`: the accession and its form.
fn source_text(cell: &PyDict) -> String {
    match (get(cell, "accession"), get(cell, "form")) {
        (PyValue::Str(accession), PyValue::Str(form)) if !accession.is_empty() && !form.is_empty() => {
            format!("{accession} ({form})")
        }
        (PyValue::Str(accession), _) if !accession.is_empty() => accession.clone(),
        _ => "an unrecorded source".to_string(),
    }
}

/// `_date_text(value)`.
fn date_text(value: &PyValue) -> String {
    match value {
        PyValue::Str(text) if !text.is_empty() => text.clone(),
        _ => "an unstated date".to_string(),
    }
}

/// `_joined(items)`: `a`, `a and b`, `a, b and c`.
fn joined(items: &[&str]) -> String {
    match items {
        [only] => (*only).to_string(),
        [rest @ .., last] => format!("{} and {last}", rest.join(", ")),
        [] => String::new(),
    }
}

/// `_reconciliation_amounts(quarters, unit, total, window, year, annual)`:
/// both amounts of a fiscal year that does not reconcile, and both windows
/// when the dates differ. `quarters` names the four quarters.
fn reconciliation_amounts(
    quarters: &str,
    unit: &str,
    total: f64,
    window: (&str, &str),
    year: &str,
    annual: &PyDict,
) -> PyResult<String> {
    let amount = to_float(dict_index(annual, "value")?)?;
    Ok(if same_window(annual, window) {
        format!(
            "{quarters} sum to {} {unit}, but the filed {year} amount is {} {unit}",
            format_thousands(total),
            format_thousands(amount)
        )
    } else {
        format!(
            "{quarters} sum to {} {unit} over {} to {}, but the filed {year} amount is {} {unit} over {} to {}",
            format_thousands(total),
            window.0,
            window.1,
            format_thousands(amount),
            date_text(get(annual, "start")),
            date_text(get(annual, "end"))
        )
    })
}

/// `reconciliation_note(...)`: the line, the period, both amounts and the
/// filings the quarters and the year come from.
#[allow(clippy::too_many_arguments)]
pub fn reconciliation_note(
    line_label: &str,
    unit: &str,
    label: &str,
    total: f64,
    window: (&str, &str),
    year: &str,
    annual: &PyDict,
    quarter_sources: &[String],
) -> PyResult<String> {
    let amounts = reconciliation_amounts("the four quarters", unit, total, window, year, annual)?;
    let mut distinct: Vec<&str> = Vec::new();
    for source in quarter_sources {
        if !distinct.contains(&source.as_str()) {
            distinct.push(source);
        }
    }
    Ok(format!(
        "{line_label}, trailing four quarters, for {label} is withheld: {amounts}. The quarters come from {}; \
         the year comes from {}. The trailing figure and every calculation that uses it are not shown.",
        joined(&distinct),
        source_text(annual)
    ))
}

/// `unreconciled_quarter_note(...)`: why a later TTM is withheld; `amounts`
/// is the unreconciled year's `_reconciliation_amounts` text, recorded when
/// that year's own window was checked.
fn unreconciled_quarter_note(line_label: &str, label: &str, quarter: &str, amounts: &str) -> String {
    format!(
        "{line_label}, trailing four quarters, for {label} is withheld because it includes {quarter}, a quarter \
         that does not reconcile to its filed year: {amounts}. The trailing figure and every calculation that uses \
         it are not shown."
    )
}

/// `ttm_facts(grid)`: trailing-four-quarter sums, summed newest first (the
/// existing native order) with the chronological formula and inputs, plus
/// free cash flow and capital returned over the same windows. Returns the
/// `(key, label)` index of these facts.
pub fn ttm_facts(grid: &Grid, facts: &mut Vec<DerivedFact>) -> PyResult<FactIndex> {
    let mut index = FactIndex::default();
    // `grid.unreconciled_years`: (line, label of the quarter closing the
    // fiscal year) -> that year's amounts text, recorded in label order.
    let mut unreconciled: HashMap<(&str, String), String, crate::fasthash::FastHash> = HashMap::default();
    for label in &grid.quarters {
        let Some(latest_first) = trailing_labels(grid, label, 4) else { continue };
        let labels: Vec<&str> = latest_first.iter().rev().map(String::as_str).collect();
        for line in TTM_LINES {
            let item = item(line);
            let Some(cells) = labels.iter().map(|each| grid.cell(line, each)).collect::<Option<Vec<GridCell>>>() else {
                continue;
            };
            let dicts: Vec<&PyDict> = cells.iter().map(|cell| cell.dict).collect();
            let window = trailing_window_dicts(&dicts)?;
            let mut valid = match &window {
                None => false,
                Some((_, end)) => {
                    py_eq(&PyValue::Str(end.clone()), dict_index(grid.period(label)?, "end")?)
                        && (line != "net_income" || compatible_earnings_dicts(dicts.iter().copied()))
                }
            };
            let newest_first: Vec<f64> = cells.iter().rev().map(GridCell::value).collect::<PyResult<_>>()?;
            let total = py_sum_iter(newest_first);
            // At a fiscal year end the four quarters must reconcile to the
            // filed year; otherwise the TTM and its dependents are withheld.
            if let (true, Some((start, end))) = (valid, &window) {
                if let Some((year, annual)) = fiscal_year_mismatch(grid, line, (start, end), total)? {
                    valid = false;
                    let sources: Vec<String> = cells.iter().map(|cell| source_text(cell.dict)).collect();
                    let note = reconciliation_note(
                        item.label,
                        item.unit,
                        label,
                        total,
                        (start, end),
                        &year,
                        annual.dict,
                        &sources,
                    )?;
                    grid.reconciliation_notes.borrow_mut().push(note);
                    let quarters = format!("the four quarters ending with {label}");
                    let amounts = reconciliation_amounts(&quarters, item.unit, total, (start, end), &year, annual.dict)?;
                    unreconciled.insert((line, label.clone()), amounts);
                    grid.unreconciled_years.borrow_mut().push(super::UnreconciledYear {
                        line,
                        label: label.clone(),
                        total,
                        window: (start.clone(), end.clone()),
                        year: year.clone(),
                    });
                }
            }
            // `unreconciled_quarter(grid, line, labels)`: a later window that
            // includes that year's last quarter is withheld the same way.
            if valid {
                let earlier = &labels[..labels.len() - 1];
                if let Some(quarter) = earlier.iter().find(|each| unreconciled.contains_key(&(line, each.to_string()))) {
                    valid = false;
                    let amounts = &unreconciled[&(line, quarter.to_string())];
                    let note = unreconciled_quarter_note(item.label, label, quarter, amounts);
                    grid.reconciliation_notes.borrow_mut().push(note);
                }
            }
            let key = format!("{line}_ttm");
            let fact = grid
                .fact(
                    key.clone(),
                    format!("{}, trailing four quarters", item.label),
                    "amount",
                    total,
                    item.unit,
                    format!("{} {} + {} + {} + {}", item.label, labels[0], labels[1], labels[2], labels[3]),
                    "sum",
                    cells.iter().map(|cell| cell.id.to_string()).collect(),
                    label,
                )?
                .line(line)
                .aliases(aliases(&[item.aliases, &TTM_ALIASES]))
                .start(match (&window, valid) {
                    (Some((start, _)), true) => PyValue::Str(start.clone()),
                    _ => PyValue::None,
                })
                .valid(valid);
            let position = push(facts, fact);
            index_set(&mut index, &key, label, position);
        }
        let ocf = index_get(&index, "operating_cash_flow_ttm", label);
        let capex = index_get(&index, "capex_ttm", label);
        if let (Some(ocf), Some(capex)) = (ocf, capex) {
            let fact = grid
                .fact(
                    "free_cash_flow_ttm",
                    "free cash flow, trailing four quarters",
                    "amount",
                    facts[ocf].value - facts[capex].value,
                    "USD",
                    "operating cash flow (trailing four quarters) \u{2212} capital expenditures (trailing four quarters)",
                    "diff",
                    vec![id_of(facts, ocf), id_of(facts, capex)],
                    label,
                )?
                .aliases(aliases(&[&["free cash flow", "fcf"], &TTM_ALIASES]))
                .start(facts[ocf].start.clone())
                .valid(matching_windows(&[&facts[ocf], &facts[capex]]));
            let position = push(facts, fact);
            index_set(&mut index, "free_cash_flow_ttm", label, position);
        }
        let buybacks = index_get(&index, "share_repurchases_ttm", label);
        let dividends = index_get(&index, "dividends_paid_ttm", label);
        if let (Some(buybacks), Some(dividends)) = (buybacks, dividends) {
            let fact = grid
                .fact(
                    "capital_returned_ttm",
                    "capital returned to shareholders, trailing four quarters",
                    "amount",
                    facts[buybacks].value + facts[dividends].value,
                    "USD",
                    "share repurchases (trailing four quarters) + dividends paid (trailing four quarters)",
                    "sum",
                    vec![id_of(facts, buybacks), id_of(facts, dividends)],
                    label,
                )?
                .aliases(aliases(&[
                    &[
                        "capital returned", "capital returned to shareholders", "shareholder returns",
                        "buybacks and dividends", "repurchases and dividends", "returned to shareholders",
                        "to shareholders", "capital return",
                    ],
                    &TTM_ALIASES,
                ]))
                .start(facts[buybacks].start.clone())
                .valid(matching_windows(&[&facts[buybacks], &facts[dividends]]));
            let position = push(facts, fact);
            index_set(&mut index, "capital_returned_ttm", label, position);
        }
    }
    Ok(index)
}

/// One growth fact: `(now - then) / |then|`, skipped when `then` is falsy.
#[allow(clippy::too_many_arguments)]
fn growth_between(
    grid: &Grid,
    facts: &mut Vec<DerivedFact>,
    line: &'static str,
    key: &str,
    label_text: &str,
    label: &str,
    base: Option<&str>,
) -> PyResult<()> {
    let item = item(line);
    let now = grid.cell(line, label);
    let then = match base {
        Some(base) => grid.cell(line, base),
        None => None,
    };
    let (Some(now), Some(then)) = (now, then) else { return Ok(()) };
    if !truthy(then.value()?) {
        return Ok(());
    }
    let base = base.expect("then was found at base");
    let value = div(now.value()? - then.value()?, then.value()?.abs())?;
    let fact = grid
        .fact(
            key,
            label_text,
            "growth",
            value,
            "ratio",
            format!("({0} {label} \u{2212} {0} {base}) \u{f7} |{0} {base}|", item.label),
            "growth",
            vec![now.id.to_string(), then.id.to_string()],
            label,
        )?
        .line(line)
        .aliases(aliases(&[item.aliases]));
    push(facts, fact);
    Ok(())
}

/// `growth_facts(grid)`: year over year (quarters, then QoQ for five
/// lines, then years) and the CAGR from the first to the last year column.
pub fn growth_facts(grid: &Grid, facts: &mut Vec<DerivedFact>) -> PyResult<()> {
    for line in GROWTH_LINES {
        let item = item(line);
        let yoy_key = format!("{line}_yoy");
        let yoy_label = format!("{} growth, year over year", item.label);
        for label in &grid.quarters {
            let base = year_ago_label(Some(label));
            growth_between(grid, facts, line, &yoy_key, &yoy_label, label, base.as_deref())?;
        }
        if QOQ_LINES.contains(&line) {
            let qoq_key = format!("{line}_qoq");
            let qoq_label = format!("{} growth, quarter over quarter", item.label);
            for label in &grid.quarters {
                let prior = prior_quarter_label(Some(label));
                growth_between(grid, facts, line, &qoq_key, &qoq_label, label, prior.as_deref())?;
            }
        }
        for label in &grid.years {
            let base = year_ago_label(Some(label));
            growth_between(grid, facts, line, &yoy_key, &yoy_label, label, base.as_deref())?;
        }
        if grid.years.len() >= 2 {
            let (first, last) = (&grid.years[0], &grid.years[grid.years.len() - 1]);
            let (start, end) = (grid.cell(line, first), grid.cell(line, last));
            let years = parse_label(Some(last)).expect("a year column").0 - parse_label(Some(first)).expect("a year column").0;
            if let (Some(start), Some(end)) = (start, end) {
                if years > 0 && start.value()? > 0.0 && end.value()? > 0.0 {
                    let ratio = div(end.value()?, start.value()?)?;
                    let value = pyfloat::pow(ratio, div(1.0, years as f64)?)? - 1.0;
                    let fact = grid
                        .fact(
                            format!("{line}_cagr"),
                            format!("{} compound annual growth rate, {first} to {last}", item.label),
                            "growth",
                            value,
                            "ratio",
                            format!("({0} {last} \u{f7} {0} {first}) ^ (1 \u{f7} {years}) \u{2212} 1", item.label),
                            "cagr",
                            vec![end.id.to_string(), start.id.to_string()],
                            last,
                        )?
                        .line(line)
                        .aliases(aliases(&[item.aliases, &["compound annual growth rate", "cagr"]]))
                        .params(params([("years", PyValue::Int(i128::from(years))), ("from", PyValue::str(first.as_str()))]));
                    push(facts, fact);
                }
            }
        }
    }
    Ok(())
}

/// `_ratio_facts(grid, key, label, kind, numerator, denominator, aliases)`
/// with the default unit and formula: `top / bottom` per column, skipped
/// when `bottom` is falsy (or, for cash conversion, not positive).
#[allow(clippy::too_many_arguments)]
pub(crate) fn ratio_facts(
    grid: &Grid,
    facts: &mut Vec<DerivedFact>,
    key: &'static str,
    label: &'static str,
    kind: &'static str,
    numerator: &'static str,
    denominator: &'static str,
    ratio_aliases: &[&'static str],
) -> PyResult<()> {
    let top_label = find_line_item(numerator).map_or(numerator, |item| item.label);
    let bottom_label = find_line_item(denominator).map_or(denominator, |item| item.label);
    for period_label in grid.columns() {
        let (Some(top), Some(bottom)) = (grid.cell(numerator, &period_label), grid.cell(denominator, &period_label)) else {
            continue;
        };
        if !truthy(bottom.value()?) || (key == "cash_conversion" && bottom.value()? <= 0.0) {
            continue;
        }
        let fact = grid
            .fact(
                key,
                label,
                kind,
                div(top.value()?, bottom.value()?)?,
                "ratio",
                format!("{top_label} \u{f7} {bottom_label}"),
                "ratio",
                vec![top.id.to_string(), bottom.id.to_string()],
                &period_label,
            )?
            .line(numerator)
            .aliases(aliases(&[ratio_aliases]));
        push(facts, fact);
    }
    Ok(())
}

/// `margin_facts(grid)`.
pub fn margin_facts(grid: &Grid, facts: &mut Vec<DerivedFact>) -> PyResult<()> {
    for (key, label, line, margin_aliases) in MARGINS {
        ratio_facts(grid, facts, key, label, "margin", line, "revenue", margin_aliases)?;
    }
    Ok(())
}

/// `expense_ratio_facts(grid)`.
pub fn expense_ratio_facts(grid: &Grid, facts: &mut Vec<DerivedFact>) -> PyResult<()> {
    for (key, label, line, ratio_aliases) in EXPENSE_RATIOS {
        ratio_facts(grid, facts, key, label, "expense_ratio", line, "revenue", ratio_aliases)?;
    }
    Ok(())
}

/// `tax_rate_facts(grid)`.
pub fn tax_rate_facts(grid: &Grid, facts: &mut Vec<DerivedFact>) -> PyResult<()> {
    ratio_facts(
        grid,
        facts,
        "effective_tax_rate",
        "effective tax rate",
        "rate",
        "income_tax",
        "pretax_income",
        &["effective tax rate", "tax rate", "effective income tax rate"],
    )
}

/// `_amount_facts(grid)`: free cash flow, capital returned, cash and
/// securities, working capital, total debt and net cash / net debt per
/// column. Returns their `(key, label)` index.
pub fn amount_facts(grid: &Grid, facts: &mut Vec<DerivedFact>) -> PyResult<FactIndex> {
    let mut index = FactIndex::default();
    for period_label in grid.columns() {
        let label = period_label.as_str();
        let (ocf, capex) = (grid.cell("operating_cash_flow", label), grid.cell("capex", label));
        if let (Some(ocf), Some(capex)) = (ocf, capex) {
            let fact = grid
                .fact(
                    "free_cash_flow",
                    "free cash flow",
                    "amount",
                    ocf.value()? - capex.value()?,
                    "USD",
                    "operating cash flow \u{2212} capital expenditures",
                    "diff",
                    vec![ocf.id.to_string(), capex.id.to_string()],
                    label,
                )?
                .aliases(aliases(&[&["free cash flow", "fcf"]]));
            let position = push(facts, fact);
            index_set(&mut index, "free_cash_flow", label, position);
        }
        let (buybacks, dividends) = (grid.cell("share_repurchases", label), grid.cell("dividends_paid", label));
        if let (Some(buybacks), Some(dividends)) = (buybacks, dividends) {
            let fact = grid
                .fact(
                    "capital_returned",
                    "capital returned to shareholders",
                    "amount",
                    buybacks.value()? + dividends.value()?,
                    "USD",
                    "share repurchases + dividends paid",
                    "sum",
                    vec![buybacks.id.to_string(), dividends.id.to_string()],
                    label,
                )?
                .aliases(aliases(&[&[
                    "capital returned", "capital returned to shareholders", "shareholder returns",
                    "buybacks and dividends", "repurchases and dividends", "capital return",
                    "returned to shareholders", "to shareholders",
                ]]));
            let position = push(facts, fact);
            index_set(&mut index, "capital_returned", label, position);
        }
        let (cash, securities) = (grid.cell("cash", label), grid.cell("marketable_securities", label));
        let noncurrent = grid.cell("marketable_securities_noncurrent", label);
        if let (Some(cash), Some(securities)) = (cash, securities) {
            let mut parts = vec![cash, securities];
            parts.extend(noncurrent);
            let values: Vec<f64> = parts.iter().map(GridCell::value).collect::<PyResult<_>>()?;
            let fact = grid
                .fact(
                    "cash_and_securities",
                    "cash and marketable securities",
                    "amount",
                    py_sum_iter(values),
                    "USD",
                    format!(
                        "cash and cash equivalents + marketable securities (current){}",
                        if noncurrent.is_some() { " + marketable securities (non-current)" } else { "" }
                    ),
                    "sum",
                    parts.iter().map(|cell| cell.id.to_string()).collect(),
                    label,
                )?
                .aliases(aliases(&[&[
                    "cash and marketable securities", "cash and securities",
                    "cash plus marketable securities", "cash and investments",
                    "total cash and investments", "cash and equivalents and securities",
                    "cash, cash equivalents and marketable securities",
                    "cash and equivalents plus marketable securities",
                    "liquid funds", "liquidity balances", "cash and short-term investments",
                    "cash pile", "cash holdings", "cash reserves", "liquid assets",
                    "cash and investment",
                ]]));
            let position = push(facts, fact);
            index_set(&mut index, "cash_and_securities", label, position);
        }
        let (current_assets, current_liabilities) =
            (grid.cell("total_current_assets", label), grid.cell("total_current_liabilities", label));
        if let (Some(assets), Some(liabilities)) = (current_assets, current_liabilities) {
            let fact = grid
                .fact(
                    "working_capital",
                    "working capital",
                    "amount",
                    assets.value()? - liabilities.value()?,
                    "USD",
                    "total current assets \u{2212} total current liabilities",
                    "diff",
                    vec![assets.id.to_string(), liabilities.id.to_string()],
                    label,
                )?
                .aliases(aliases(&[&[
                    "working capital", "net working capital", "current assets minus current liabilities",
                    "current assets exceed current liabilities", "current liabilities exceed current assets",
                ]]));
            let position = push(facts, fact);
            index_set(&mut index, "working_capital", label, position);
        }
        let named = [
            ("long_term_debt", grid.cell("long_term_debt", label)),
            ("debt_current", grid.cell("debt_current", label)),
            ("commercial_paper", grid.cell("commercial_paper", label)),
        ];
        let parts: Vec<(&str, GridCell)> = named.iter().filter_map(|(name, cell)| cell.map(|cell| (*name, cell))).collect();
        if named[0].1.is_some() && parts.len() >= 2 {
            let values: Vec<f64> = parts.iter().map(|(_, cell)| cell.value()).collect::<PyResult<_>>()?;
            let formula = parts.iter().map(|(name, _)| item(name).label).collect::<Vec<_>>().join(" + ");
            let fact = grid
                .fact(
                    "total_debt",
                    "total debt",
                    "amount",
                    py_sum_iter(values),
                    "USD",
                    formula,
                    "sum",
                    parts.iter().map(|(_, cell)| cell.id.to_string()).collect(),
                    label,
                )?
                .aliases(aliases(&[&["total debt", "debt", "total borrowings", "gross debt", "borrowings", "debt load"]]));
            let position = push(facts, fact);
            index_set(&mut index, "total_debt", label, position);
        }
        let liquid = index_get(&index, "cash_and_securities", label);
        let debt = index_get(&index, "total_debt", label);
        if let (Some(liquid), Some(debt)) = (liquid, debt) {
            // Two facts, never one with a sign to guess.
            let (liquid_value, debt_value) = (facts[liquid].value, facts[debt].value);
            let (key, fact) = if liquid_value >= debt_value {
                let fact = grid
                    .fact(
                        "net_cash",
                        "net cash",
                        "amount",
                        liquid_value - debt_value,
                        "USD",
                        "cash and marketable securities \u{2212} total debt",
                        "diff",
                        vec![id_of(facts, liquid), id_of(facts, debt)],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "net cash", "net cash position", "cash net of debt", "more cash than debt",
                        "cash exceeds debt", "exceeds its debt", "cash in excess of debt",
                        "excess of cash over debt", "net of debt",
                    ]]));
                ("net_cash", fact)
            } else {
                let fact = grid
                    .fact(
                        "net_debt",
                        "net debt",
                        "amount",
                        debt_value - liquid_value,
                        "USD",
                        "total debt \u{2212} cash and marketable securities",
                        "diff",
                        vec![id_of(facts, debt), id_of(facts, liquid)],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "net debt", "net debt position", "debt net of cash", "more debt than cash",
                        "debt exceeds cash", "debt in excess of cash", "excess of debt over cash", "net of cash",
                    ]]));
                ("net_debt", fact)
            };
            let position = push(facts, fact);
            index_set(&mut index, key, label, position);
        }
    }
    Ok(index)
}

/// `_value_by_id(grid, index, evidence_id)`: the first indexed derived fact
/// with that id, else the first grid cell with it; `KeyError` otherwise.
fn value_by_id(grid: &Grid, facts: &[DerivedFact], index: &FactIndex, evidence_id: &str) -> PyResult<f64> {
    for position in index.values() {
        if facts[*position].evidence_id == evidence_id {
            return Ok(facts[*position].value);
        }
    }
    for cell in grid.cells.values() {
        if cell.id == evidence_id {
            return cell.value();
        }
    }
    Err(PyError::key(format!("{evidence_id:?}")))
}

/// A value Python reads either from a derived fact or from a cell.
#[derive(Clone)]
struct Source {
    id: String,
    value: f64,
}

fn fact_source(facts: &[DerivedFact], position: usize) -> Source {
    Source { id: facts[position].evidence_id.clone(), value: facts[position].value }
}

fn cell_source(cell: GridCell) -> PyResult<Source> {
    Ok(Source { id: cell.id.to_string(), value: cell.value()? })
}

/// `_dependent_ratio_facts(grid, index)`: coverage of the debt, capital
/// returned against free cash flow, the equity roll-forward, growth of the
/// derived balances, FCF margin, payout of OCF and leverage. Adds
/// `equity_change` to `index` as Python does.
pub fn dependent_ratio_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, index: &mut FactIndex) -> PyResult<()> {
    for period_label in grid.columns() {
        let label = period_label.as_str();
        let is_quarter = grid.is_quarter(label);
        let basis = if is_quarter { "trailing four quarters" } else { "fiscal year" };
        let liquid = index_get(index, "cash_and_securities", label);
        let debt = index_get(index, "total_debt", label);
        if let (Some(liquid), Some(debt)) = (liquid, debt) {
            if truthy(facts[debt].value) {
                let fact = grid
                    .fact(
                        "cash_to_debt",
                        "cash and investments to total debt",
                        "coverage",
                        div(facts[liquid].value, facts[debt].value)?,
                        "ratio",
                        "cash and marketable securities \u{f7} total debt",
                        "ratio",
                        vec![id_of(facts, liquid), id_of(facts, debt)],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "cash and investments to total debt", "cash to debt", "cash relative to debt",
                        "cash coverage of debt", "times its debt", "times total debt", "times the debt",
                        "covers its debt", "cover its debt", "covers the debt", "cover the debt", "coverage",
                        "cash covers",
                    ]]));
                push(facts, fact);
            }
        }
        // A year of cash generation against the debt.
        // A year column's cell value is read only inside the guard, as Python does.
        enum Year<'t> {
            Fact(usize),
            Cell(GridCell<'t>),
        }
        let ocf_year = if is_quarter {
            index_get(index, "operating_cash_flow_ttm", label).map(Year::Fact)
        } else {
            grid.cell("operating_cash_flow", label).map(Year::Cell)
        };
        if let (Some(ocf_year), Some(debt)) = (ocf_year, debt) {
            if truthy(facts[debt].value) {
                let ocf_year = match ocf_year {
                    Year::Fact(position) => fact_source(facts, position),
                    Year::Cell(cell) => cell_source(cell)?,
                };
                let fact = grid
                    .fact(
                        "ocf_to_debt",
                        "operating cash flow to total debt",
                        "coverage",
                        div(ocf_year.value, facts[debt].value)?,
                        "ratio",
                        format!("operating cash flow ({basis}) \u{f7} total debt"),
                        "ratio",
                        vec![ocf_year.id, id_of(facts, debt)],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "operating cash flow to total debt", "operating cash flow to debt",
                        "cash flow relative to debt", "cash flow coverage of debt", "debt coverage",
                        "covered by operating cash flow", "cash from operations relative to debt",
                        "operating cash flow covers", "times its debt", "times total debt", "of its debt",
                        "cash generation against debt", "year of operating cash flow",
                        "years of operating cash flow",
                    ]]));
                push(facts, fact);
            }
        }
        let fcf_year = index_get(index, if is_quarter { "free_cash_flow_ttm" } else { "free_cash_flow" }, label);
        let returned_year = index_get(index, if is_quarter { "capital_returned_ttm" } else { "capital_returned" }, label);
        if let (Some(fcf), Some(returned)) = (fcf_year, returned_year) {
            if facts[fcf].value > 0.0 {
                let fact = grid
                    .fact(
                        "capital_returned_to_fcf",
                        "capital returned as a share of free cash flow",
                        "conversion",
                        div(facts[returned].value, facts[fcf].value)?,
                        "ratio",
                        format!("capital returned ({basis}) \u{f7} free cash flow ({basis})"),
                        "ratio",
                        vec![id_of(facts, returned), id_of(facts, fcf)],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "capital returned as a share of free cash flow", "of free cash flow",
                        "of its free cash flow", "share of free cash flow", "payout of free cash flow",
                        "returned to shareholders relative to free cash flow",
                        "buybacks and dividends relative to free cash flow",
                    ]]));
                push(facts, fact);
            }
        }
        // Equity roll-forward.
        let equity_now = grid.cell("stockholders_equity", label);
        let base = year_ago_label(Some(label));
        let equity_then = base.as_deref().and_then(|base| grid.cell("stockholders_equity", base));
        if let (Some(equity_now), Some(equity_then)) = (equity_now, equity_then) {
            let base_text = base.as_deref().expect("equity_then was found at base");
            let change = grid
                .fact(
                    "equity_change",
                    "change in shareholders' equity, year over year",
                    "amount",
                    equity_now.value()? - equity_then.value()?,
                    "USD",
                    format!("shareholders' equity {label} \u{2212} shareholders' equity {base_text}"),
                    "diff",
                    vec![equity_now.id.to_string(), equity_then.id.to_string()],
                    label,
                )?
                .line("stockholders_equity")
                .aliases(aliases(&[&[
                    "change in equity", "equity rose", "equity fell", "equity grew", "equity increased",
                    "equity declined", "added to equity", "equity was up", "equity was down", "equity moved",
                    "book value rose", "book value fell", "equity growth", "rebuilt equity", "equity rebuilt",
                ]]));
            let position = push(facts, change);
            index_set(index, "equity_change", label, position);
            let ids: Vec<Option<String>> = if is_quarter {
                ["net_income_ttm", "share_repurchases_ttm", "dividends_paid_ttm"]
                    .iter()
                    .map(|key| index_get(index, key, label).map(|position| id_of(facts, position)))
                    .collect()
            } else {
                ["net_income", "share_repurchases", "dividends_paid"]
                    .iter()
                    .map(|line| grid.cell(line, label).map(|cell| cell.id.to_string()))
                    .collect()
            };
            if ids.iter().all(Option::is_some) {
                let ids: Vec<String> = ids.into_iter().map(Option::unwrap).collect();
                let v = [
                    equity_now.value()?,
                    equity_then.value()?,
                    value_by_id(grid, facts, index, &ids[0])?,
                    value_by_id(grid, facts, index, &ids[1])?,
                    value_by_id(grid, facts, index, &ids[2])?,
                ];
                // OPS["residual"]: (v0 - v1) - (v2 - v3 - v4)
                let residual = (v[0] - v[1]) - (v[2] - v[3] - v[4]);
                let mut inputs = vec![equity_now.id.to_string(), equity_then.id.to_string()];
                inputs.extend(ids);
                let fact = grid
                    .fact(
                        "equity_other_movements",
                        "other movements in equity (share-based compensation, other comprehensive income and similar)",
                        "amount",
                        residual,
                        "USD",
                        format!("change in equity \u{2212} (net income \u{2212} share repurchases \u{2212} dividends paid), {basis}"),
                        "residual",
                        inputs,
                        label,
                    )?
                    .line("stockholders_equity")
                    .aliases(aliases(&[&[
                        "other movements", "other items", "unexplained", "residual",
                        "share-based compensation and other", "other comprehensive income",
                        "other equity movements", "the rest of the move", "the remainder", "everything else",
                    ]]));
                push(facts, fact);
            }
        }
        // Growth of the derived balances: total debt and the cash pile.
        let balances: [(&str, &str, &[&'static str]); 2] = [
            ("total_debt", "total debt", &["total debt", "debt", "borrowings", "debt load"]),
            ("cash_and_securities", "cash and marketable securities",
             &["cash and marketable securities", "cash and investments", "cash and securities", "cash pile",
               "cash holdings", "liquid assets", "cash reserves"]),
        ];
        for (key, label_text, balance_aliases) in balances {
            let now = index_get(index, key, label);
            let then = base.as_deref().and_then(|base| index_get(index, key, base));
            if let (Some(now), Some(then)) = (now, then) {
                if truthy(facts[then].value) {
                    let base_text = base.as_deref().expect("then was found at base");
                    let fact = grid
                        .fact(
                            format!("{key}_yoy"),
                            format!("{label_text} growth, year over year"),
                            "growth",
                            div(facts[now].value - facts[then].value, facts[then].value.abs())?,
                            "ratio",
                            format!("({label_text} {label} \u{2212} {label_text} {base_text}) \u{f7} |{label_text} {base_text}|"),
                            "growth",
                            vec![id_of(facts, now), id_of(facts, then)],
                            label,
                        )?
                        .aliases(aliases(&[balance_aliases]));
                    push(facts, fact);
                }
            }
        }
        let fcf = index_get(index, "free_cash_flow", label);
        let revenue = grid.cell("revenue", label);
        if let (Some(fcf), Some(revenue)) = (fcf, revenue) {
            if truthy(revenue.value()?) {
                let fact = grid
                    .fact(
                        "fcf_margin",
                        "free cash flow margin",
                        "margin",
                        div(facts[fcf].value, revenue.value()?)?,
                        "ratio",
                        "free cash flow \u{f7} revenue",
                        "ratio",
                        vec![id_of(facts, fcf), revenue.id.to_string()],
                        label,
                    )?
                    .aliases(aliases(&[&["free cash flow margin", "fcf margin", "free cash flow as a share of revenue"]]));
                push(facts, fact);
            }
        }
        let returned = index_get(index, "capital_returned", label);
        let ocf = grid.cell("operating_cash_flow", label);
        if let (Some(returned), Some(ocf)) = (returned, ocf) {
            if truthy(ocf.value()?) {
                let fact = grid
                    .fact(
                        "capital_returned_to_ocf",
                        "capital returned as a share of operating cash flow",
                        "conversion",
                        div(facts[returned].value, ocf.value()?)?,
                        "ratio",
                        "capital returned \u{f7} operating cash flow",
                        "ratio",
                        vec![id_of(facts, returned), ocf.id.to_string()],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "capital returned as a share of operating cash flow",
                        "shareholder returns as a share of operating cash flow",
                        "capital returned relative to operating cash flow", "payout of operating cash flow",
                    ]]));
                push(facts, fact);
            }
        }
        let debt = index_get(index, "total_debt", label);
        let equity = grid.cell("stockholders_equity", label);
        let assets = grid.cell("total_assets", label);
        if let (Some(debt), Some(equity)) = (debt, equity) {
            if truthy(equity.value()?) {
                let fact = grid
                    .fact(
                        "debt_to_equity",
                        "debt to equity",
                        "leverage",
                        div(facts[debt].value, equity.value()?)?,
                        "ratio",
                        "total debt \u{f7} shareholders' equity",
                        "ratio",
                        vec![id_of(facts, debt), equity.id.to_string()],
                        label,
                    )?
                    .aliases(aliases(&[&["debt to equity", "debt-to-equity", "debt/equity", "leverage", "debt relative to equity"]]));
                push(facts, fact);
            }
        }
        if let (Some(debt), Some(assets)) = (debt, assets) {
            if truthy(assets.value()?) {
                let fact = grid
                    .fact(
                        "debt_to_assets",
                        "debt to assets",
                        "leverage",
                        div(facts[debt].value, assets.value()?)?,
                        "ratio",
                        "total debt \u{f7} total assets",
                        "ratio",
                        vec![id_of(facts, debt), assets.id.to_string()],
                        label,
                    )?
                    .aliases(aliases(&[&["debt to assets", "debt-to-assets", "debt/assets", "debt as a share of assets", "debt relative to assets"]]));
                push(facts, fact);
            }
        }
    }
    Ok(())
}

/// `_roe_window(income, current, prior)`: ROE describes the earnings
/// duration, bracketed by two equity instants. `OverflowError` from
/// `prior.end + 1 day` at 9999-12-31 escapes, as in Python.
fn roe_window(income: &DerivedFact, current: &PyDict, prior: &PyDict) -> PyResult<bool> {
    use crate::date::Date;
    use crate::value::{get, is_finite_number, py_add, py_compare, CompareOp};
    for row in [current, prior] {
        let value = get(row, "value");
        if !matches!(value, PyValue::Int(_) | PyValue::Float(_)) || !is_finite_number(value) {
            return Ok(false);
        }
    }
    // try: ... except (KeyError, TypeError, ValueError): return False
    let mut dates = Vec::with_capacity(2);
    for row in [current, prior] {
        let Some(PyValue::Str(end)) = row.get("end") else { return Ok(false) };
        let Ok(parsed) = Date::fromisoformat(end) else { return Ok(false) };
        dates.push(parsed);
    }
    let round_trips = [current, prior]
        .iter()
        .zip(&dates)
        .all(|(row, parsed)| matches!(row.get("end"), Some(PyValue::Str(end)) if *end == parsed.isoformat()));
    if !round_trips {
        return Ok(false);
    }
    let usd = PyValue::str("USD");
    if !(py_eq(get(current, "unit"), get(prior, "unit")) && py_eq(get(prior, "unit"), &usd)) {
        return Ok(false);
    }
    let instant = |row: &PyDict| match get(row, "start") {
        PyValue::None => true,
        PyValue::Str(text) => text.is_empty(),
        _ => false,
    };
    if !(instant(current) && instant(prior)) {
        return Ok(false);
    }
    if !py_eq(get(current, "end"), &income.end) {
        return Ok(false);
    }
    let next_day = dates[1].add_days(1)?;
    let PyValue::Str(income_start) = &income.start else { return Ok(false) };
    let Ok(income_start) = Date::fromisoformat(income_start) else { return Ok(false) };
    if next_day != income_start {
        return Ok(false);
    }
    let total = py_add(dict_index(current, "value")?, dict_index(prior, "value")?)?;
    py_compare(&total, &PyValue::Int(0), CompareOp::Gt)
}

/// `flow(key, label)` in `returns_and_credit_facts`: the trailing four
/// quarters at a quarter column, the fiscal-year cell at a year column.
fn flow(grid: &Grid, facts: &[DerivedFact], index: &FactIndex, key: &str, label: &str) -> PyResult<(Option<Source>, &'static str)> {
    if grid.is_quarter(label) {
        return Ok(match index_get(index, &format!("{key}_ttm"), label) {
            Some(position) => (Some(fact_source(facts, position)), "trailing four quarters"),
            None => (None, ""),
        });
    }
    Ok(match grid.cell(key, label) {
        Some(cell) => (Some(cell_source(cell)?), "fiscal year"),
        None => (None, ""),
    })
}

/// `returns_and_credit_facts(grid, index)`: returns on capital, the credit
/// view of the debt and cash allocation; adds `ebitda` to `index`.
pub fn returns_and_credit_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, index: &mut FactIndex) -> PyResult<()> {
    for period_label in grid.columns() {
        let label = period_label.as_str();
        let Some(base) = year_ago_label(Some(label)) else { continue };
        if !grid.has_period(&base) {
            continue;
        }
        let is_quarter = grid.is_quarter(label);
        let (ni, basis) = flow(grid, facts, index, "net_income", label)?;
        let (rev, _) = flow(grid, facts, index, "revenue", label)?;
        let (oi, _) = flow(grid, facts, index, "operating_income", label)?;
        let (eq_now, eq_then) = (grid.cell("stockholders_equity", label), grid.cell("stockholders_equity", &base));
        let (as_now, as_then) = (grid.cell("total_assets", label), grid.cell("total_assets", &base));
        if let (Some(ni), Some(eq_now), Some(eq_then)) = (&ni, eq_now, eq_then) {
            if truthy(eq_now.value()? + eq_then.value()?) {
                let income = if is_quarter { index_get(index, "net_income_ttm", label) } else { None };
                let mut valid = true;
                if is_quarter {
                    valid = match income {
                        Some(income) => facts[income].valid_period && roe_window(&facts[income], eq_now.dict, eq_then.dict)?,
                        None => false,
                    };
                }
                let start = income.map_or(PyValue::None, |income| facts[income].start.clone());
                let fact = grid
                    .fact(
                        "roe",
                        "return on equity",
                        "returns",
                        div(ni.value, div(eq_now.value()? + eq_then.value()?, 2.0)?)?,
                        "ratio",
                        format!("net income ({basis}) \u{f7} average shareholders' equity"),
                        "ratio_to_avg",
                        vec![ni.id.clone(), eq_now.id.to_string(), eq_then.id.to_string()],
                        label,
                    )?
                    .start(start)
                    .valid(valid)
                    .aliases(aliases(&[&["return on equity", "roe", "return on shareholders' equity", "earned on equity"]]));
                push(facts, fact);
            }
        }
        if let (Some(ni), Some(as_now), Some(as_then)) = (&ni, as_now, as_then) {
            let fact = grid
                .fact(
                    "roa",
                    "return on assets",
                    "returns",
                    div(ni.value, div(as_now.value()? + as_then.value()?, 2.0)?)?,
                    "ratio",
                    format!("net income ({basis}) \u{f7} average total assets"),
                    "ratio_to_avg",
                    vec![ni.id.clone(), as_now.id.to_string(), as_then.id.to_string()],
                    label,
                )?
                .aliases(aliases(&[&["return on assets", "roa", "earned on assets"]]));
            push(facts, fact);
        }
        if let (Some(rev), Some(as_now), Some(as_then)) = (&rev, as_now, as_then) {
            let turnover = grid
                .fact(
                    "asset_turnover",
                    "asset turnover",
                    "returns",
                    div(rev.value, div(as_now.value()? + as_then.value()?, 2.0)?)?,
                    "ratio",
                    format!("revenue ({basis}) \u{f7} average total assets"),
                    "ratio_to_avg",
                    vec![rev.id.clone(), as_now.id.to_string(), as_then.id.to_string()],
                    label,
                )?
                .aliases(aliases(&[&["asset turnover", "turnover", "revenue per dollar of assets", "sales to assets"]]));
            let turnover = push(facts, turnover);
            if let (Some(eq_now), Some(eq_then), Some(ni)) = (eq_now, eq_then, &ni) {
                let mut multiplier = grid
                    .fact(
                        "equity_multiplier",
                        "equity multiplier (average assets \u{f7} average equity)",
                        "returns",
                        div(as_now.value()? + as_then.value()?, eq_now.value()? + eq_then.value()?)?,
                        "ratio",
                        "average total assets \u{f7} average shareholders' equity",
                        "ratio",
                        vec![as_now.id.to_string(), eq_now.id.to_string()],
                        label,
                    )?
                    .aliases(aliases(&[&["equity multiplier", "financial leverage", "assets to equity", "balance sheet leverage"]]));
                // The marker binds (A_now + A_then) / (E_now + E_then): four inputs.
                multiplier.op = "ratio_sums";
                multiplier.inputs =
                    vec![as_now.id.to_string(), as_then.id.to_string(), eq_now.id.to_string(), eq_then.id.to_string()];
                let multiplier = push(facts, multiplier);
                let margin = if truthy(rev.value) { Some(div(ni.value, rev.value)?) } else { None };
                if let Some(margin) = margin {
                    let net_margin = grid
                        .fact(
                            "net_margin_period",
                            format!("net margin ({basis})"),
                            "returns",
                            margin,
                            "ratio",
                            format!("net income ({basis}) \u{f7} revenue ({basis})"),
                            "ratio",
                            vec![ni.id.clone(), rev.id.clone()],
                            label,
                        )?
                        .aliases(aliases(&[&["net margin", "profit margin", "margin on sales"]]));
                    let net_margin = push(facts, net_margin);
                    let fact = grid
                        .fact(
                            "dupont_roe",
                            "return on equity by DuPont (margin \u{d7} turnover \u{d7} leverage)",
                            "returns",
                            margin * facts[turnover].value * facts[multiplier].value,
                            "ratio",
                            "net margin \u{d7} asset turnover \u{d7} equity multiplier",
                            "product3",
                            vec![id_of(facts, net_margin), id_of(facts, turnover), id_of(facts, multiplier)],
                            label,
                        )?
                        .aliases(aliases(&[&["dupont", "du pont", "margin times turnover times leverage", "decomposition of return on equity"]]));
                    push(facts, fact);
                }
            }
        }
        let tax = index_get(index, "effective_tax_rate", label);
        let debt = index_get(index, "total_debt", label);
        if let (Some(oi), Some(tax), Some(eq_now), Some(debt)) = (&oi, tax, eq_now, debt) {
            let invested = eq_now.value()? + facts[debt].value;
            let tax_value = facts[tax].value;
            if invested > 0.0 && (0.0..1.0).contains(&tax_value) {
                let fact = grid
                    .fact(
                        "roic",
                        "return on invested capital (equity plus debt)",
                        "returns",
                        div(oi.value * (1.0 - tax_value), invested)?,
                        "ratio",
                        format!("operating income ({basis}) \u{d7} (1 \u{2212} effective tax rate) \u{f7} (shareholders' equity + total debt)"),
                        "roic",
                        vec![oi.id.clone(), id_of(facts, tax), eq_now.id.to_string(), id_of(facts, debt)],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "return on invested capital", "roic", "return on capital", "after-tax return on capital",
                        "return on capital employed",
                    ]]));
                push(facts, fact);
            }
        }
        let (da, _) = flow(grid, facts, index, "depreciation_amortization", label)?;
        if let (Some(oi), Some(da)) = (&oi, &da) {
            let ebitda = grid
                .fact(
                    "ebitda",
                    "EBITDA (operating income plus depreciation and amortization)",
                    "amount",
                    oi.value + da.value,
                    "USD",
                    format!("operating income + depreciation and amortization ({basis})"),
                    "sum",
                    vec![oi.id.clone(), da.id.clone()],
                    label,
                )?
                .aliases(aliases(&[&["ebitda", "operating income plus depreciation", "earnings before interest, tax, depreciation and amortization"]]));
            let ebitda = push(facts, ebitda);
            index_set(index, "ebitda", label, ebitda);
            if let Some(debt) = debt {
                if facts[ebitda].value > 0.0 {
                    let fact = grid
                        .fact(
                            "debt_to_ebitda",
                            "total debt to EBITDA",
                            "credit",
                            div(facts[debt].value, facts[ebitda].value)?,
                            "ratio",
                            "total debt \u{f7} EBITDA",
                            "ratio",
                            vec![id_of(facts, debt), id_of(facts, ebitda)],
                            label,
                        )?
                        .aliases(aliases(&[&["debt to ebitda", "debt/ebitda", "gross leverage", "times ebitda", "turns of ebitda", "years of ebitda"]]));
                    push(facts, fact);
                    if let Some(net_debt) = index_get(index, "net_debt", label) {
                        let fact = grid
                            .fact(
                                "net_debt_to_ebitda",
                                "net debt to EBITDA",
                                "credit",
                                div(facts[net_debt].value, facts[ebitda].value)?,
                                "ratio",
                                "net debt \u{f7} EBITDA",
                                "ratio",
                                vec![id_of(facts, net_debt), id_of(facts, ebitda)],
                                label,
                            )?
                            .aliases(aliases(&[&["net debt to ebitda", "net debt/ebitda", "net leverage", "times ebitda", "turns of ebitda"]]));
                        push(facts, fact);
                    }
                }
            }
        }
        let (interest, _) = flow(grid, facts, index, "interest_expense", label)?;
        if let (Some(oi), Some(interest)) = (&oi, &interest) {
            if truthy(interest.value) && interest.value > 0.0 {
                let fact = grid
                    .fact(
                        "interest_coverage",
                        "interest coverage (operating income \u{f7} interest expense)",
                        "credit",
                        div(oi.value, interest.value)?,
                        "ratio",
                        format!("operating income ({basis}) \u{f7} interest expense ({basis})"),
                        "ratio",
                        vec![oi.id.clone(), interest.id.clone()],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "interest coverage", "times interest earned", "covers interest", "interest cover",
                        "times its interest expense", "times interest expense",
                    ]]));
                push(facts, fact);
            }
        }
        let (capex, _) = flow(grid, facts, index, "capex", label)?;
        if let (Some(capex), Some(da)) = (&capex, &da) {
            if truthy(da.value) {
                let fact = grid
                    .fact(
                        "reinvestment_rate",
                        "reinvestment rate (capital expenditures \u{f7} depreciation)",
                        "allocation",
                        div(capex.value, da.value)?,
                        "ratio",
                        format!("capital expenditures \u{f7} depreciation and amortization ({basis})"),
                        "ratio",
                        vec![capex.id.clone(), da.id.clone()],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "reinvestment rate", "capex to depreciation", "capex relative to depreciation",
                        "times depreciation", "replacing its assets", "reinvesting",
                    ]]));
                push(facts, fact);
            }
        }
        let (ocf, _) = flow(grid, facts, index, "operating_cash_flow", label)?;
        if let (Some(capex), Some(ocf)) = (&capex, &ocf) {
            if truthy(ocf.value) {
                let fact = grid
                    .fact(
                        "capex_to_ocf",
                        "capital expenditures as a share of operating cash flow",
                        "allocation",
                        div(capex.value, ocf.value)?,
                        "ratio",
                        format!("capital expenditures \u{f7} operating cash flow ({basis})"),
                        "ratio",
                        vec![capex.id.clone(), ocf.id.clone()],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "capex as a share of operating cash flow", "capex to operating cash flow",
                        "of operating cash flow went to capex", "reinvested share",
                        "share of operating cash flow reinvested",
                    ]]));
                push(facts, fact);
            }
        }
        let fcf = index_get(index, if is_quarter { "free_cash_flow_ttm" } else { "free_cash_flow" }, label);
        let (dividends, _) = flow(grid, facts, index, "dividends_paid", label)?;
        if let (Some(fcf), Some(dividends)) = (fcf, &dividends) {
            if truthy(dividends.value) && dividends.value > 0.0 {
                let fact = grid
                    .fact(
                        "dividend_coverage",
                        "dividend coverage (free cash flow \u{f7} dividends paid)",
                        "allocation",
                        div(facts[fcf].value, dividends.value)?,
                        "ratio",
                        format!("free cash flow \u{f7} dividends paid ({basis})"),
                        "ratio",
                        vec![id_of(facts, fcf), dividends.id.clone()],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "dividend coverage", "covers the dividend", "covers its dividend", "times the dividend",
                        "times dividends", "dividend cover",
                    ]]));
                push(facts, fact);
            }
        }
        // Banks and brokers: the efficiency ratio and the credit-loss burden.
        let nie = grid.cell("noninterest_expense", label).map(cell_source).transpose()?;
        if let (Some(nie), Some(rev)) = (&nie, &rev) {
            if truthy(rev.value) {
                let fact = grid
                    .fact(
                        "efficiency_ratio",
                        "efficiency ratio (non-interest expense \u{f7} net revenues)",
                        "expense_ratio",
                        div(nie.value, rev.value)?,
                        "ratio",
                        format!("non-interest expense \u{f7} revenue ({basis})"),
                        "ratio",
                        vec![nie.id.clone(), rev.id.clone()],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "efficiency ratio", "cost to income", "cost-to-income", "expense ratio",
                        "non-interest expense as a share of revenue",
                    ]]));
                push(facts, fact);
            }
        }
        let provision = grid.cell("provision_for_credit_losses", label).or_else(|| grid.cell("provision_credit_losses", label));
        if let (Some(provision), Some(rev)) = (provision, &rev) {
            if truthy(rev.value) {
                let fact = grid
                    .fact(
                        "provision_to_revenue",
                        "provision for credit losses as a share of revenue",
                        "expense_ratio",
                        div(provision.value()?, rev.value)?,
                        "ratio",
                        format!("provision for credit losses \u{f7} revenue ({basis})"),
                        "ratio",
                        vec![provision.id.to_string(), rev.id.clone()],
                        label,
                    )?
                    .aliases(aliases(&[&[
                        "provision for credit losses as a share of revenue", "credit-loss provision",
                        "provision relative to revenue", "provision ratio",
                    ]]));
                push(facts, fact);
            }
        }
    }
    Ok(())
}

/// `conversion_and_liquidity_facts(grid)`: cash conversion (OCF / net
/// income, positive denominator) and the current ratio.
pub fn conversion_and_liquidity_facts(grid: &Grid, facts: &mut Vec<DerivedFact>) -> PyResult<()> {
    ratio_facts(
        grid,
        facts,
        "cash_conversion",
        "cash conversion",
        "conversion",
        "operating_cash_flow",
        "net_income",
        &[
            "cash conversion", "operating cash flow relative to net income",
            "operating cash flow as a share of net income", "operating cash flow to net income",
            "cash conversion ratio", "operating cash flow as a multiple of net income", "times net income",
            "times its net income", "of net income", "of reported net income", "converted into cash",
            "converts into cash",
        ],
    )?;
    ratio_facts(
        grid,
        facts,
        "current_ratio",
        "current ratio",
        "liquidity",
        "total_current_assets",
        "total_current_liabilities",
        &[
            "current ratio", "current assets relative to current liabilities",
            "current assets to current liabilities", "times current liabilities",
            "times its current liabilities", "current assets cover", "covers current liabilities",
            "cover current liabilities",
        ],
    )
}

/// `change_facts(grid, facts)`: margin and expense-ratio moves in
/// percentage points year over year, the four growth gaps, and growth
/// acceleration against the prior quarter. `so_far` is `_by_key(facts)`.
pub fn change_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, so_far: &FactIndex) -> PyResult<()> {
    let columns = grid.columns();
    for (key, label_text, _line, ratio_aliases) in MARGINS.iter().chain(EXPENSE_RATIOS.iter()) {
        for period_label in &columns {
            let now = index_get(so_far, key, period_label);
            let base = year_ago_label(Some(period_label));
            let then = base.as_deref().and_then(|base| index_get(so_far, key, base));
            let (Some(now), Some(then)) = (now, then) else { continue };
            let base = base.expect("then was found at base");
            let fact = grid
                .fact(
                    format!("{key}_change"),
                    format!("{label_text} change, year over year"),
                    "change",
                    (facts[now].value - facts[then].value) * 100.0,
                    "pp",
                    format!("({label_text} {period_label} \u{2212} {label_text} {base}) \u{d7} 100"),
                    "pp_change",
                    vec![id_of(facts, now), id_of(facts, then)],
                    period_label,
                )?
                .line_opt(facts[now].line)
                .aliases(aliases(&[ratio_aliases]));
            push(facts, fact);
        }
    }
    // Growth gaps: positive means the first line grew faster.
    for (key, first, second, gap_aliases) in GROWTH_GAPS {
        let (first_item, second_item) = (item(first), item(second));
        let (first_key, second_key) = (format!("{first}_yoy"), format!("{second}_yoy"));
        for period_label in &columns {
            let now = index_get(so_far, &first_key, period_label);
            let base = index_get(so_far, &second_key, period_label);
            let (Some(now), Some(base)) = (now, base) else { continue };
            let fact = grid
                .fact(
                    key,
                    format!("{} growth minus {} growth, year over year", first_item.label, second_item.label_lower),
                    "change",
                    (facts[now].value - facts[base].value) * 100.0,
                    "pp",
                    format!(
                        "({} growth {period_label} \u{2212} {} growth {period_label}) \u{d7} 100",
                        first_item.label, second_item.label
                    ),
                    "pp_change",
                    vec![id_of(facts, now), id_of(facts, base)],
                    period_label,
                )?
                .line(first)
                .aliases(aliases(&[first_item.aliases, gap_aliases]));
            push(facts, fact);
        }
    }
    for line in ["revenue", "net_income", "operating_income", "eps_diluted"] {
        let item = item(line);
        let yoy_key = format!("{line}_yoy");
        for period_label in &grid.quarters {
            let prior = prior_quarter_label(Some(period_label));
            let now = index_get(so_far, &yoy_key, period_label);
            let then = prior.as_deref().and_then(|prior| index_get(so_far, &yoy_key, prior));
            let (Some(now), Some(then)) = (now, then) else { continue };
            let prior = prior.expect("then was found at prior");
            let fact = grid
                .fact(
                    format!("{line}_acceleration"),
                    format!("{} growth acceleration versus the prior quarter", item.label),
                    "change",
                    (facts[now].value - facts[then].value) * 100.0,
                    "pp",
                    format!("({0} growth {period_label} \u{2212} {0} growth {prior}) \u{d7} 100", item.label),
                    "pp_change",
                    vec![id_of(facts, now), id_of(facts, then)],
                    period_label,
                )?
                .line(line)
                .aliases(aliases(&[item.aliases, &["acceleration", "deceleration"]]));
            push(facts, fact);
        }
    }
    Ok(())
}

/// `streak_and_inflection_facts(grid, facts)`: consecutive year-over-year
/// rises or declines through the latest quarter (zero counts as growth),
/// and the quarter where the sign of growth last changed.
pub fn streak_and_inflection_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, so_far: &FactIndex) -> PyResult<()> {
    let Some(latest) = grid.quarters.last() else { return Ok(()) };
    for line in ["revenue", "net_income", "eps_diluted", "operating_income"] {
        let item = item(line);
        let yoy_key = format!("{line}_yoy");
        let growths: Vec<(&str, usize)> = grid
            .quarters
            .iter()
            .filter_map(|label| index_get(so_far, &yoy_key, label).map(|position| (label.as_str(), position)))
            .collect();
        let Some(&(_, newest)) = growths.last() else { continue };
        let direction = facts[newest].value >= 0.0;
        let mut streak: Vec<usize> = Vec::new();
        for &(_, position) in growths.iter().rev() {
            if (facts[position].value >= 0.0) != direction {
                break;
            }
            streak.push(position);
        }
        if streak.len() >= 2 {
            let word = if direction { "growth" } else { "decline" };
            let inputs = streak.iter().map(|position| id_of(facts, *position)).collect();
            let fact = grid
                .fact(
                    format!("{line}_streak"),
                    format!("consecutive quarters of year-over-year {} {word}", item.label_lower),
                    "streak",
                    streak.len() as f64,
                    "periods",
                    format!("count of consecutive quarters through {latest} with year-over-year {word}"),
                    "count",
                    inputs,
                    latest,
                )?
                .line(line)
                .aliases(aliases(&[item.aliases, &["consecutive", "streak", "straight"]]));
            push(facts, fact);
        }
        let mut inflection: Option<(&str, usize, usize)> = None;
        for pair in growths.windows(2) {
            let ((_, prev), (label, fact)) = (pair[0], pair[1]);
            if (facts[prev].value >= 0.0) != (facts[fact].value >= 0.0) {
                inflection = Some((label, fact, prev));
            }
        }
        let Some((label, fact, prev)) = inflection else { continue };
        let turned = if facts[fact].value >= 0.0 { "positive" } else { "negative" };
        let out = grid
            .fact(
                format!("{line}_inflection"),
                format!("{} growth turned {turned}", item.label),
                "inflection",
                facts[fact].value,
                "ratio",
                format!("year-over-year {} growth in {label}, the quarter its sign changed", item.label_lower),
                "first",
                vec![id_of(facts, fact), id_of(facts, prev)],
                label,
            )?
            .line(line)
            .aliases(aliases(&[item.aliases, &["turned", "inflection", "swung", "returned to", "flipped"]]));
        push(facts, out);
    }
    Ok(())
}

/// `seasonality_facts(grid)`: each quarter's share of revenue in the latest
/// fiscal year whose four quarters are all columns (and whose total is
/// truthy).
pub fn seasonality_facts(grid: &Grid, facts: &mut Vec<DerivedFact>) -> PyResult<()> {
    let mut years: Vec<i64> = grid.quarters.iter().filter_map(|label| parse_label(Some(label)).map(|(year, _)| year)).collect();
    years.sort_unstable_by(|a, b| b.cmp(a));
    years.dedup();
    for year in years {
        let labels: Vec<String> = (1..=4).map(|q| format!("Q{q} {year}")).collect();
        let Some(cells) = labels.iter().map(|label| grid.cell("revenue", label)).collect::<Option<Vec<GridCell>>>() else {
            continue;
        };
        let values: Vec<f64> = cells.iter().map(GridCell::value).collect::<PyResult<_>>()?;
        let total = py_sum_iter(values);
        if !truthy(total) {
            continue;
        }
        for (label, cell) in labels.iter().zip(&cells) {
            let mut inputs = vec![cell.id.to_string()];
            inputs.extend(cells.iter().map(|c| c.id.to_string()));
            let fact = grid
                .fact(
                    "revenue_quarter_share",
                    format!("share of fiscal {year} revenue earned in {label}"),
                    "seasonality",
                    div(cell.value()?, total)?,
                    "ratio",
                    format!("revenue {label} \u{f7} (revenue Q1 + Q2 + Q3 + Q4 {year})"),
                    "share_of_sum",
                    inputs,
                    label,
                )?
                .line("revenue")
                .aliases(
                    ["share of", "seasonality", "seasonal", "of fiscal", "of the year's revenue", "of full-year revenue", "of annual revenue"]
                        .iter()
                        .map(|alias| Cow::Borrowed(*alias))
                        .collect(),
                );
            push(facts, fact);
        }
        break;
    }
    Ok(())
}
