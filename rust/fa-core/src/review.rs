//! Port of the calculation half of `fa/review.py`: the analytical review's
//! derived facts that `analyze(review=True)` adds (tie-outs, cash quality,
//! the working-capital cycle, unusual fluctuations and the Beneish screen),
//! plus the scalar working-capital formulas they use. Question routing,
//! the playbook and prose (`REVIEW_RE`, `PLAYBOOK`, `screen_note`, ...) stay
//! in Python.
//!
//! The day counts are fixed constants, not derived from the period's dates:
//! 91.25 for any quarter and 365.0 for a fiscal year, on period-end balances
//! (no averaging). Values evaluate left to right as Python writes them:
//! `balance / flow * days` is `(balance / flow) * days`.

use std::borrow::Cow;

use crate::analytics::{aliases, div, id_of, index_get, index_set, item, params, push, truthy, DerivedFact, FactIndex, Grid};
use crate::error::PyResult;
use crate::labels::year_ago_label;
use crate::pyfloat::format_g;
use crate::pysum::py_sum_iter;
use crate::value::PyValue;

/// `review._QUARTER_DAYS`.
pub const QUARTER_DAYS: f64 = 91.25;
/// `review._YEAR_DAYS`.
pub const YEAR_DAYS: f64 = 365.0;

/// `review._days_in`: 91.25 when the label is a quarter column, else 365.0.
pub fn days_in(is_quarter: bool) -> f64 {
    if is_quarter {
        QUARTER_DAYS
    } else {
        YEAR_DAYS
    }
}

/// Days sales outstanding: `receivables / revenue * days`, emitted only when
/// revenue is truthy (non-zero; NaN counts as truthy, as in Python).
pub fn dso(receivables: f64, revenue: f64, days: f64) -> Option<f64> {
    (revenue != 0.0).then(|| receivables / revenue * days)
}

/// Days inventory outstanding: `inventory / cost_of_revenue * days`.
pub fn dio(inventory: f64, cost_of_revenue: f64, days: f64) -> Option<f64> {
    (cost_of_revenue != 0.0).then(|| inventory / cost_of_revenue * days)
}

/// Days payables outstanding: `payables / cost_of_revenue * days`.
pub fn dpo(payables: f64, cost_of_revenue: f64, days: f64) -> Option<f64> {
    (cost_of_revenue != 0.0).then(|| payables / cost_of_revenue * days)
}

/// Cash conversion cycle: `dso + (dio if dio is not None else 0.0) - dpo`.
/// Without inventory this adds `0.0` first, so a `-0.0` DSO becomes `+0.0`
/// (the `ccc` recompute op computes `dso - dpo` directly; see
/// `docs/rust/CANDIDATE-FIXES.md`).
pub fn cash_conversion_cycle(dso: f64, dio: Option<f64>, dpo: f64) -> f64 {
    dso + dio.unwrap_or(0.0) - dpo
}

/// `f"accounts receivable ÷ revenue × {days:g} days"`.
pub fn dso_formula(days: f64) -> String {
    format!("accounts receivable \u{f7} revenue \u{d7} {} days", format_g(days))
}

/// `f"inventories ÷ cost of revenue × {days:g} days"`.
pub fn dio_formula(days: f64) -> String {
    format!("inventories \u{f7} cost of revenue \u{d7} {} days", format_g(days))
}

/// `f"accounts payable ÷ cost of revenue × {days:g} days"`.
pub fn dpo_formula(days: f64) -> String {
    format!("accounts payable \u{f7} cost of revenue \u{d7} {} days", format_g(days))
}

/// The cash conversion cycle formula text.
pub fn ccc_formula(with_inventory: bool) -> String {
    format!(
        "days sales outstanding{} \u{2212} days payables outstanding",
        if with_inventory { " + days inventory outstanding" } else { "" }
    )
}

// ------------------------------------------------------------ review facts --

/// `review.TIE_TOLERANCE` (used by `findings.py`, not by the facts here).
pub const TIE_TOLERANCE: f64 = 0.005;
/// `review.EPS_TOLERANCE` (used by `findings.py`, not by the facts here).
pub const EPS_TOLERANCE: f64 = 0.03;
/// Beneish (1999): intercept, weights in index order (DSRI, GMI, AQI, SGI,
/// DEPI, SGAI, TATA, LVGI) and the published threshold.
pub const BENEISH_INTERCEPT: f64 = -4.84;
pub const BENEISH_WEIGHTS: [f64; 8] = [0.920, 0.528, 0.404, 0.892, 0.115, -0.172, 4.679, -0.327];
pub const BENEISH_THRESHOLD: f64 = -1.78;

/// `_lookup(grid, index, key, label)`: a derived fact first, then a cell;
/// `(evidence id, value)` or `None`.
fn lookup(grid: &Grid, facts: &[DerivedFact], index: &FactIndex, key: &str, label: &str) -> PyResult<Option<(String, f64)>> {
    if let Some(position) = index_get(index, key, label) {
        return Ok(Some((id_of(facts, position), facts[position].value)));
    }
    match grid.cell(key, label) {
        Some(cell) => Ok(Some((cell.id.to_string(), cell.value()?))),
        None => Ok(None),
    }
}

fn static_aliases(items: &[&'static str]) -> Vec<Cow<'static, str>> {
    aliases(&[items])
}

/// `articulation_facts(grid, index)`: the balance-sheet gap, the EPS check,
/// the retained-earnings roll-forward and the cash-flow statement gap.
pub fn articulation_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, index: &FactIndex) -> PyResult<()> {
    const GAP_ALIASES: [&str; 9] = [
        "balance sheet gap", "balance sheet ties", "assets equal liabilities and equity",
        "the balance sheet balances", "tie-out", "ties out", "does not tie", "balances to within",
        "total liabilities and equity",
    ];
    for label in grid.columns() {
        let label = label.as_str();
        let assets = lookup(grid, facts, index, "total_assets", label)?;
        let liabilities = lookup(grid, facts, index, "total_liabilities", label)?;
        let equity = lookup(grid, facts, index, "stockholders_equity", label)?;
        let total_le = lookup(grid, facts, index, "liabilities_and_equity", label)?;
        if let (Some(assets), Some(liabilities), Some(equity)) = (&assets, &liabilities, &equity) {
            let fact = grid
                .fact(
                    "balance_sheet_gap",
                    "balance sheet gap: total assets minus liabilities and equity",
                    "tie",
                    assets.1 - liabilities.1 - equity.1,
                    "USD",
                    "total assets \u{2212} (total liabilities + shareholders' equity)",
                    "residual_sum",
                    vec![assets.0.clone(), liabilities.0.clone(), equity.0.clone()],
                    label,
                )?
                .aliases(static_aliases(&GAP_ALIASES));
            push(facts, fact);
        } else if let (Some(assets), Some(total)) = (&assets, &total_le) {
            // No liabilities total: the filer's own "total liabilities and
            // equity" line ties against assets instead.
            let fact = grid
                .fact(
                    "balance_sheet_gap",
                    "balance sheet gap: total assets minus total liabilities and equity",
                    "tie",
                    assets.1 - total.1,
                    "USD",
                    "total assets \u{2212} total liabilities and equity",
                    "residual_sum",
                    vec![assets.0.clone(), total.0.clone()],
                    label,
                )?
                .aliases(static_aliases(&GAP_ALIASES));
            push(facts, fact);
        }
        let eps = lookup(grid, facts, index, "eps_diluted", label)?;
        let shares = lookup(grid, facts, index, "shares_diluted", label)?;
        let income = lookup(grid, facts, index, "net_income", label)?;
        if let (Some(eps), Some(shares), Some(income)) = (&eps, &shares, &income) {
            let implied = grid
                .fact(
                    "eps_implied_income",
                    "net income implied by diluted EPS \u{d7} diluted shares",
                    "tie",
                    eps.1 * shares.1,
                    "USD",
                    "diluted EPS \u{d7} weighted average diluted shares",
                    "product",
                    vec![eps.0.clone(), shares.0.clone()],
                    label,
                )?
                .aliases(static_aliases(&["implied net income", "eps times shares", "implied by eps", "eps \u{d7} shares", "eps check"]));
            let implied = push(facts, implied);
            let fact = grid
                .fact(
                    "eps_gap",
                    "EPS check gap: net income minus EPS \u{d7} shares",
                    "tie",
                    income.1 - facts[implied].value,
                    "USD",
                    "net income \u{2212} (diluted EPS \u{d7} diluted shares)",
                    "residual_sum",
                    vec![income.0.clone(), id_of(facts, implied)],
                    label,
                )?
                .aliases(static_aliases(&["eps gap", "eps check", "per-share arithmetic", "eps reconciles", "eps ties"]));
            push(facts, fact);
        }
        let base = year_ago_label(Some(label));
        let re_now = lookup(grid, facts, index, "retained_earnings", label)?;
        let re_then = match &base {
            Some(base) => lookup(grid, facts, index, "retained_earnings", base)?,
            None => None,
        };
        if let (Some(re_now), Some(re_then)) = (&re_now, &re_then) {
            let (ni, dividends) = if grid.is_quarter(label) {
                (lookup(grid, facts, index, "net_income_ttm", label)?, lookup(grid, facts, index, "dividends_paid_ttm", label)?)
            } else {
                (lookup(grid, facts, index, "net_income", label)?, lookup(grid, facts, index, "dividends_paid", label)?)
            };
            if let (Some(ni), Some(dividends)) = (&ni, &dividends) {
                let fact = grid
                    .fact(
                        "retained_earnings_other",
                        "retained earnings roll-forward: movements other than net income and dividends",
                        "tie",
                        (re_now.1 - re_then.1) - (ni.1 - dividends.1),
                        "USD",
                        "(retained earnings now \u{2212} a year earlier) \u{2212} (net income \u{2212} dividends paid)",
                        "rollforward",
                        vec![re_now.0.clone(), re_then.0.clone(), ni.0.clone(), dividends.0.clone()],
                        label,
                    )?
                    .aliases(static_aliases(&[
                        "retained earnings roll-forward", "retained earnings", "roll-forward",
                        "other movements in retained earnings", "repurchases charged to retained earnings",
                        "charged to retained earnings",
                    ]));
                push(facts, fact);
            }
        }
        let ocf = lookup(grid, facts, index, "operating_cash_flow", label)?;
        let icf = lookup(grid, facts, index, "investing_cash_flow", label)?;
        let fcf = lookup(grid, facts, index, "financing_cash_flow", label)?;
        let fx = lookup(grid, facts, index, "fx_effect", label)?;
        let total = lookup(grid, facts, index, "cash_change_total", label)?;
        if let (Some(ocf), Some(icf), Some(fcf), Some(total)) = (&ocf, &icf, &fcf, &total) {
            let mut inputs = vec![total.0.clone(), ocf.0.clone(), icf.0.clone(), fcf.0.clone()];
            if let Some(fx) = &fx {
                inputs.push(fx.0.clone());
            }
            // `fx or 0.0`: a missing or zero (also -0.0) effect adds +0.0.
            let fx_value = fx.as_ref().map(|fx| fx.1).filter(|value| truthy(*value)).unwrap_or(0.0);
            let fact = grid
                .fact(
                    "cash_flow_gap",
                    format!(
                        "cash flow statement gap: reported change in cash minus the three sections{}",
                        if fx.is_some() { " and the currency effect" } else { "" }
                    ),
                    "tie",
                    total.1 - (ocf.1 + icf.1 + fcf.1 + fx_value),
                    "USD",
                    format!(
                        "reported net change in cash \u{2212} (operating + investing + financing{}",
                        if fx.is_some() { " + exchange-rate effect)" } else { ")" }
                    ),
                    "residual_sum",
                    inputs,
                    label,
                )?
                .aliases(static_aliases(&[
                    "cash flow statement gap", "cash flow ties", "cash flow statement ties", "change in cash",
                    "sections sum to", "reconciles to the change in cash", "cash flow tie-out",
                ]));
            push(facts, fact);
        }
    }
    Ok(())
}

/// `cash_quality_facts(grid, index)`: the accruals ratio and share-based
/// compensation as a share of revenue.
pub fn cash_quality_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, index: &FactIndex) -> PyResult<()> {
    for label in grid.columns() {
        let label = label.as_str();
        let assets = lookup(grid, facts, index, "total_assets", label)?;
        let (ni, ocf, basis) = if grid.is_quarter(label) {
            (
                lookup(grid, facts, index, "net_income_ttm", label)?,
                lookup(grid, facts, index, "operating_cash_flow_ttm", label)?,
                "trailing four quarters",
            )
        } else {
            (
                lookup(grid, facts, index, "net_income", label)?,
                lookup(grid, facts, index, "operating_cash_flow", label)?,
                "fiscal year",
            )
        };
        if let (Some(assets), Some(ni), Some(ocf)) = (&assets, &ni, &ocf) {
            if truthy(assets.1) {
                let fact = grid
                    .fact(
                        "accruals_ratio",
                        "accruals ratio",
                        "quality",
                        div(ni.1 - ocf.1, assets.1)?,
                        "ratio",
                        format!("(net income \u{2212} operating cash flow) \u{f7} total assets, {basis}"),
                        "diff_over",
                        vec![ni.0.clone(), ocf.0.clone(), assets.0.clone()],
                        label,
                    )?
                    .aliases(static_aliases(&[
                        "accruals ratio", "accruals", "accrual ratio", "non-cash earnings",
                        "earnings not backed by cash", "accrual component",
                    ]));
                push(facts, fact);
            }
        }
        let sbc = lookup(grid, facts, index, "share_based_compensation", label)?;
        let rev = lookup(grid, facts, index, "revenue", label)?;
        if let (Some(sbc), Some(rev)) = (&sbc, &rev) {
            if truthy(rev.1) {
                let fact = grid
                    .fact(
                        "sbc_to_revenue",
                        "share-based compensation as a share of revenue",
                        "quality",
                        div(sbc.1, rev.1)?,
                        "ratio",
                        "share-based compensation \u{f7} revenue",
                        "ratio",
                        vec![sbc.0.clone(), rev.0.clone()],
                        label,
                    )?
                    .aliases(static_aliases(&[
                        "share-based compensation as a share of revenue",
                        "stock-based compensation as a share of revenue", "sbc as a share of revenue",
                        "share-based compensation intensity", "paid in shares",
                        "stock compensation relative to revenue",
                    ]));
                push(facts, fact);
            }
        }
    }
    Ok(())
}

/// `working_capital_facts(grid, index)`: DSO, DIO, DPO (fixed 91.25 / 365.0
/// day counts on period-end balances) and the cash conversion cycle when
/// both DSO and DPO exist.
pub fn working_capital_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, index: &FactIndex) -> PyResult<()> {
    for label in grid.columns() {
        let label = label.as_str();
        let days = days_in(grid.is_quarter(label));
        let rev = lookup(grid, facts, index, "revenue", label)?;
        let cogs = lookup(grid, facts, index, "cost_of_revenue", label)?;
        let rec = lookup(grid, facts, index, "receivables", label)?;
        let inv = lookup(grid, facts, index, "inventory", label)?;
        let pay = lookup(grid, facts, index, "accounts_payable", label)?;
        let days_param = || params([("days", PyValue::Float(days))]);
        let mut dso_fact = None;
        let mut dio_fact = None;
        let mut dpo_fact = None;
        if let (Some(rec), Some(rev)) = (&rec, &rev) {
            if let Some(value) = dso(rec.1, rev.1, days) {
                let fact = grid
                    .fact("dso", "days sales outstanding", "days", value, "days", dso_formula(days), "days", vec![rec.0.clone(), rev.0.clone()], label)?
                    .aliases(static_aliases(&[
                        "days sales outstanding", "dso", "receivable days", "days of sales in receivables", "collection period",
                    ]))
                    .params(days_param());
                dso_fact = Some(push(facts, fact));
            }
        }
        if let (Some(inv), Some(cogs)) = (&inv, &cogs) {
            if let Some(value) = dio(inv.1, cogs.1, days) {
                let fact = grid
                    .fact("dio", "days inventory outstanding", "days", value, "days", dio_formula(days), "days", vec![inv.0.clone(), cogs.0.clone()], label)?
                    .aliases(static_aliases(&[
                        "days inventory outstanding", "dio", "inventory days", "days of inventory",
                        "days of cost of revenue", "days of cost of sales", "cost of revenue",
                    ]))
                    .params(days_param());
                dio_fact = Some(push(facts, fact));
            }
        }
        if let (Some(pay), Some(cogs)) = (&pay, &cogs) {
            if let Some(value) = dpo(pay.1, cogs.1, days) {
                let fact = grid
                    .fact("dpo", "days payables outstanding", "days", value, "days", dpo_formula(days), "days", vec![pay.0.clone(), cogs.0.clone()], label)?
                    .aliases(static_aliases(&[
                        "days payables outstanding", "dpo", "payable days", "days of payables", "payment period",
                        "days of cost of revenue", "days of cost of sales", "cost of revenue",
                    ]))
                    .params(days_param());
                dpo_fact = Some(push(facts, fact));
            }
        }
        if let (Some(dso_position), Some(dpo_position)) = (dso_fact, dpo_fact) {
            let mut inputs = vec![id_of(facts, dso_position)];
            inputs.extend(dio_fact.map(|position| id_of(facts, position)));
            inputs.push(id_of(facts, dpo_position));
            let value =
                cash_conversion_cycle(facts[dso_position].value, dio_fact.map(|position| facts[position].value), facts[dpo_position].value);
            let fact = grid
                .fact("cash_conversion_cycle", "cash conversion cycle", "days", value, "days", ccc_formula(dio_fact.is_some()), "ccc", inputs, label)?
                .aliases(static_aliases(&["cash conversion cycle", "conversion cycle", "working capital cycle", "operating cycle"]))
                .params(params([("with_inventory", PyValue::Bool(dio_fact.is_some()))]));
            push(facts, fact);
        }
    }
    Ok(())
}

/// `fluctuation_facts(grid, index)`: receivables, inventory and deferred
/// revenue growth, and each one's gap to revenue growth in points.
pub fn fluctuation_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, index: &FactIndex) -> PyResult<()> {
    let lines: [(&str, &[&'static str]); 3] = [
        ("receivables", &["receivables", "accounts receivable"]),
        ("inventory", &["inventories", "inventory"]),
        ("deferred_revenue", &["deferred revenue", "contract liabilities"]),
    ];
    for (line, line_aliases) in lines {
        let item = item(line);
        for label in grid.columns() {
            let label = label.as_str();
            let Some(base) = year_ago_label(Some(label)) else { continue };
            let now = lookup(grid, facts, index, line, label)?;
            let then = lookup(grid, facts, index, line, &base)?;
            let revenue_growth = index_get(index, "revenue_yoy", label);
            let (Some(now), Some(then), Some(revenue_growth)) = (now, then, revenue_growth) else { continue };
            if !truthy(then.1) {
                continue;
            }
            let growth = grid
                .fact(
                    format!("{line}_yoy"),
                    format!("{} growth, year over year", item.label),
                    "growth",
                    div(now.1 - then.1, then.1.abs())?,
                    "ratio",
                    format!("({0} {label} \u{2212} {0} {base}) \u{f7} |{0} {base}|", item.label),
                    "growth",
                    vec![now.0, then.0],
                    label,
                )?
                .line(item.key)
                .aliases(aliases(&[item.aliases]));
            let growth = push(facts, growth);
            let fact = grid
                .fact(
                    format!("{line}_vs_revenue_growth"),
                    format!("{} growth minus revenue growth, year over year", item.label),
                    "change",
                    (facts[growth].value - facts[revenue_growth].value) * 100.0,
                    "pp",
                    format!("({} growth {label} \u{2212} revenue growth {label}) \u{d7} 100", item.label),
                    "pp_change",
                    vec![id_of(facts, growth), id_of(facts, revenue_growth)],
                    label,
                )?
                .line(item.key)
                .aliases(aliases(&[
                    item.aliases,
                    line_aliases,
                    &[
                        "faster than revenue", "slower than revenue", "ahead of revenue", "behind revenue",
                        "than revenue", "points faster", "points slower", "outpaced", "lagged",
                    ],
                ]));
            push(facts, fact);
        }
    }
    Ok(())
}

/// `beneish_facts(grid, index)`: the eight indices and the M-score for each
/// fiscal year with its prior year in the columns, when every line exists
/// and the required denominators are truthy; the threshold fact once.
pub fn beneish_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, index: &FactIndex) -> PyResult<()> {
    let mut threshold_added = false;
    for label in grid.years.clone() {
        let label = label.as_str();
        let Some(base) = year_ago_label(Some(label)) else { continue };
        if !grid.has_period(&base) {
            continue;
        }
        let base = base.as_str();
        let g = |facts: &[DerivedFact], key: &str, l: &str| lookup(grid, facts, index, key, l);
        let (rec1, rec0) = (g(facts, "receivables", label)?, g(facts, "receivables", base)?);
        let (rev1, rev0) = (g(facts, "revenue", label)?, g(facts, "revenue", base)?);
        let (gp1, gp0) = (g(facts, "gross_profit", label)?, g(facts, "gross_profit", base)?);
        let (ca1, ca0) = (g(facts, "total_current_assets", label)?, g(facts, "total_current_assets", base)?);
        let (ppe1, ppe0) = (g(facts, "ppe_net", label)?, g(facts, "ppe_net", base)?);
        let (ta1, ta0) = (g(facts, "total_assets", label)?, g(facts, "total_assets", base)?);
        let (dep1, dep0) = (g(facts, "depreciation_amortization", label)?, g(facts, "depreciation_amortization", base)?);
        let (sga1, sga0) = (g(facts, "sga", label)?, g(facts, "sga", base)?);
        let ni1 = g(facts, "net_income", label)?;
        let ocf1 = g(facts, "operating_cash_flow", label)?;
        let (ltd1, ltd0) = (g(facts, "long_term_debt", label)?, g(facts, "long_term_debt", base)?);
        let (cl1, cl0) = (g(facts, "total_current_liabilities", label)?, g(facts, "total_current_liabilities", base)?);
        let needed = [
            &rec1, &rec0, &rev1, &rev0, &gp1, &gp0, &ca1, &ca0, &ppe1, &ppe0, &ta1, &ta0, &dep1, &dep0, &sga1, &sga0, &ni1,
            &ocf1, &ltd1, &ltd0, &cl1, &cl0,
        ];
        if needed.iter().any(|source| source.is_none()) {
            continue;
        }
        let v = |source: &Option<(String, f64)>| source.as_ref().expect("checked").1;
        let id = |source: &Option<(String, f64)>| source.as_ref().expect("checked").0.clone();
        if ![&rec0, &rev0, &rev1, &gp1, &gp0, &ta1, &ta0, &dep1, &dep0, &sga0].iter().all(|source| truthy(v(source))) {
            continue;
        }
        let (rec1v, rec0v, rev1v, rev0v) = (v(&rec1), v(&rec0), v(&rev1), v(&rev0));
        let (gp1v, gp0v, ca1v, ca0v, ppe1v, ppe0v) = (v(&gp1), v(&gp0), v(&ca1), v(&ca0), v(&ppe1), v(&ppe0));
        let (ta1v, ta0v, dep1v, dep0v, sga1v, sga0v) = (v(&ta1), v(&ta0), v(&dep1), v(&dep0), v(&sga1), v(&sga0));
        let (ni1v, ocf1v, ltd1v, ltd0v, cl1v, cl0v) = (v(&ni1), v(&ocf1), v(&ltd1), v(&ltd0), v(&cl1), v(&cl0));
        let mut indices: Vec<usize> = Vec::with_capacity(8);
        let fact = grid
            .fact(
                "dsri",
                "days sales in receivables index",
                "screen",
                div(div(rec1v, rev1v)?, div(rec0v, rev0v)?)?,
                "index",
                format!("(receivables \u{f7} revenue) {label} \u{f7} (receivables \u{f7} revenue) {base}"),
                "ratio_of_ratios",
                vec![id(&rec1), id(&rev1), id(&rec0), id(&rev0)],
                label,
            )?
            .aliases(static_aliases(&["days sales in receivables index", "dsri", "receivables index"]));
        indices.push(push(facts, fact));
        let fact = grid
            .fact(
                "gmi",
                "gross margin index",
                "screen",
                div(div(gp0v, rev0v)?, div(gp1v, rev1v)?)?,
                "index",
                format!("gross margin {base} \u{f7} gross margin {label}"),
                "ratio_of_ratios",
                vec![id(&gp0), id(&rev0), id(&gp1), id(&rev1)],
                label,
            )?
            .aliases(static_aliases(&["gross margin index", "gmi"]));
        indices.push(push(facts, fact));
        let fact = grid
            .fact(
                "aqi",
                "asset quality index",
                "screen",
                div(1.0 - div(ca1v + ppe1v, ta1v)?, 1.0 - div(ca0v + ppe0v, ta0v)?)?,
                "index",
                format!("(1 \u{2212} (current assets + PP&E) \u{f7} total assets) {label} \u{f7} the same {base}"),
                "aqi",
                vec![id(&ca1), id(&ppe1), id(&ta1), id(&ca0), id(&ppe0), id(&ta0)],
                label,
            )?
            .aliases(static_aliases(&["asset quality index", "aqi"]));
        indices.push(push(facts, fact));
        let fact = grid
            .fact(
                "sgi",
                "sales growth index",
                "screen",
                div(rev1v, rev0v)?,
                "index",
                format!("revenue {label} \u{f7} revenue {base}"),
                "ratio",
                vec![id(&rev1), id(&rev0)],
                label,
            )?
            .aliases(static_aliases(&["sales growth index", "sgi"]));
        indices.push(push(facts, fact));
        let fact = grid
            .fact(
                "depi",
                "depreciation index",
                "screen",
                div(div(dep0v, dep0v + ppe0v)?, div(dep1v, dep1v + ppe1v)?)?,
                "index",
                format!("depreciation rate {base} \u{f7} depreciation rate {label}"),
                "depi",
                vec![id(&dep0), id(&ppe0), id(&dep1), id(&ppe1)],
                label,
            )?
            .aliases(static_aliases(&["depreciation index", "depi"]));
        indices.push(push(facts, fact));
        let fact = grid
            .fact(
                "sgai",
                "SG&A index",
                "screen",
                div(div(sga1v, rev1v)?, div(sga0v, rev0v)?)?,
                "index",
                format!("(SG&A \u{f7} revenue) {label} \u{f7} (SG&A \u{f7} revenue) {base}"),
                "ratio_of_ratios",
                vec![id(&sga1), id(&rev1), id(&sga0), id(&rev0)],
                label,
            )?
            .aliases(static_aliases(&["sg&a index", "sgai", "sga index"]));
        indices.push(push(facts, fact));
        let fact = grid
            .fact(
                "tata",
                "total accruals to total assets",
                "screen",
                div(ni1v - ocf1v, ta1v)?,
                "index",
                format!("(net income \u{2212} operating cash flow) \u{f7} total assets {label}"),
                "diff_over",
                vec![id(&ni1), id(&ocf1), id(&ta1)],
                label,
            )?
            .aliases(static_aliases(&["total accruals to total assets", "tata", "accruals to assets"]));
        indices.push(push(facts, fact));
        let fact = grid
            .fact(
                "lvgi",
                "leverage index",
                "screen",
                div(div(ltd1v + cl1v, ta1v)?, div(ltd0v + cl0v, ta0v)?)?,
                "index",
                format!("((long-term debt + current liabilities) \u{f7} total assets) {label} \u{f7} the same {base}"),
                "lvgi",
                vec![id(&ltd1), id(&cl1), id(&ta1), id(&ltd0), id(&cl0), id(&ta0)],
                label,
            )?
            .aliases(static_aliases(&["leverage index", "lvgi"]));
        indices.push(push(facts, fact));
        if !threshold_added {
            threshold_added = true;
            let fact = grid
                .fact(
                    "m_score_threshold",
                    "Beneish M-score threshold",
                    "screen",
                    BENEISH_THRESHOLD,
                    "score",
                    "the published cut-off: \u{2212}1.78",
                    "constant",
                    Vec::new(),
                    label,
                )?
                .aliases(static_aliases(&["threshold", "cut-off", "cutoff", "the screen's threshold", "published threshold"]))
                .params(params([("value", PyValue::Float(BENEISH_THRESHOLD))]));
            push(facts, fact);
        }
        let score = BENEISH_INTERCEPT + py_sum_iter(BENEISH_WEIGHTS.iter().zip(&indices).map(|(w, position)| w * facts[*position].value));
        let inputs = indices.iter().map(|position| id_of(facts, *position)).collect();
        let fact = grid
            .fact(
                "m_score",
                "Beneish M-score",
                "screen",
                score,
                "score",
                "\u{2212}4.84 + 0.920\u{b7}DSRI + 0.528\u{b7}GMI + 0.404\u{b7}AQI + 0.892\u{b7}SGI + 0.115\u{b7}DEPI \u{2212} 0.172\u{b7}SGAI + 4.679\u{b7}TATA \u{2212} 0.327\u{b7}LVGI",
                "beneish",
                inputs,
                label,
            )?
            .aliases(static_aliases(&[
                "m-score", "m score", "beneish", "manipulation score", "the screen", "screen score",
                "earnings-quality screen", "earnings quality screen", "the earnings-quality screen",
            ]))
            .params(params([
                ("intercept", PyValue::Float(BENEISH_INTERCEPT)),
                ("weights", PyValue::List(BENEISH_WEIGHTS.iter().map(|w| PyValue::Float(*w)).collect())),
            ]));
        push(facts, fact);
    }
    Ok(())
}

/// `review_facts(grid, index)`: tie-outs, cash quality and the working-capital
/// cycle, indexed (mutating `index`), then fluctuations and the Beneish
/// screen.
pub fn review_facts(grid: &Grid, facts: &mut Vec<DerivedFact>, index: &mut FactIndex) -> PyResult<()> {
    let first = facts.len();
    articulation_facts(grid, facts, index)?;
    cash_quality_facts(grid, facts, index)?;
    working_capital_facts(grid, facts, index)?;
    for (position, fact) in facts.iter().enumerate().skip(first) {
        index_set(index, &fact.key, &fact.period_label, position);
    }
    fluctuation_facts(grid, facts, index)?;
    beneish_facts(grid, facts, index)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    // tests/test_review.py::test_the_cash_conversion_cycle_nets_the_three_days_measures
    // (formula text: "91.25 days" for a quarter, "365 days" for a year)
    #[test]
    fn formulas_name_the_fixed_day_counts() {
        assert!(dso_formula(days_in(true)).contains("91.25 days"));
        assert!(dso_formula(days_in(false)).contains("365 days"));
        assert_eq!(ccc_formula(true), "days sales outstanding + days inventory outstanding \u{2212} days payables outstanding");
    }

    #[test]
    fn days_follow_python_evaluation_order() {
        let (rec, rev) = (29_508_000_000.0, 94_036_000_000.0);
        assert_eq!(dso(rec, rev, QUARTER_DAYS), Some(rec / rev * 91.25));
        assert_eq!(dso(rec, 0.0, QUARTER_DAYS), None);
        let value = cash_conversion_cycle(30.0, Some(10.0), 100.0);
        assert_eq!(value, 30.0 + 10.0 - 100.0);
        assert!(value < 0.0);
        assert_eq!(cash_conversion_cycle(-0.0, None, 0.0).to_bits(), 0.0f64.to_bits());
    }
}
