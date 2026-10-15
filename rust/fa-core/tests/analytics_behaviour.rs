//! Behaviour tests for `analyze`, transcribed from the Python suite and run
//! on the same Apple tables the Python tests build (`apple_tables`:
//! `build_from_rows(fixture, Horizon(8, 5))` + `number_cells`, which is the
//! `statements_apple_fixture` golden). Python sources are cited per test.

mod common;

use std::collections::HashMap;

use common::*;
use fa_core::analytics::{analyze, Analysis, ChangeRequest, DerivedFact, Grid};
use fa_core::{codec, ops, PyDict, PyValue};
use serde_json::Value;

const STATEMENTS: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/statements_apple_fixture.json"));

fn apple_tables() -> PyDict {
    let golden = load(STATEMENTS, "statements_apple_fixture");
    match codec::decode(&golden.cases[0].result).expect("tables decode") {
        PyValue::Dict(tables) => tables,
        other => panic!("tables {other:?}"),
    }
}

fn dict_mut(value: &mut PyValue) -> &mut PyDict {
    match value {
        PyValue::Dict(dict) => dict,
        other => panic!("not a dict: {other:?}"),
    }
}

/// The cell of `line` at `period_key` in `statement`.
fn cell_mut<'a>(tables: &'a mut PyDict, statement: &str, line: &str, period_key: &str) -> &'a mut PyDict {
    let table = dict_mut(tables.get_mut(statement).expect("statement"));
    let PyValue::List(lines) = table.get_mut("lines").expect("lines") else { panic!("lines") };
    let line = lines
        .iter_mut()
        .map(dict_mut)
        .find(|candidate| candidate.get("key") == Some(&PyValue::str(line)))
        .expect("line");
    dict_mut(dict_mut(line.get_mut("cells").expect("cells")).get_mut(period_key).expect("cell"))
}

/// `find(result, key, label='Q3 2026')` in tests/test_ttm_periods.py.
fn find<'a>(analysis: &'a Analysis, key: &str, label: &str) -> Option<&'a DerivedFact> {
    analysis.derived.iter().find(|fact| fact.key == key && fact.period_label == label)
}

// tests/test_ttm_periods.py::test_a_bad_cash_flow_window_withholds_its_dependents_without_renumbering_other_results
#[test]
fn a_bad_cash_flow_window_withholds_its_dependents_without_renumbering_other_results() {
    let mut tables = apple_tables();
    let before = analyze(&tables, 1, None, false).unwrap();
    cell_mut(&mut tables, "cash_flow", "operating_cash_flow", "Q:2026-06-27").insert("start".into(), PyValue::None);
    let retained = tables.clone();
    let after = analyze(&tables, 1, None, false).unwrap();
    let expected: HashMap<(String, String), String> =
        before.derived.iter().map(|f| ((f.key.clone(), f.period_label.clone()), f.evidence_id.clone())).collect();
    assert!(find(&after, "operating_cash_flow_ttm", "Q3 2026").is_none());
    assert!(find(&after, "free_cash_flow_ttm", "Q3 2026").is_none());
    assert_eq!(tables, retained, "analyze must not mutate its input tables");
    assert!(after.derived.iter().all(|f| expected[&(f.key.clone(), f.period_label.clone())] == f.evidence_id));
    assert!(after.notes.iter().any(|note| note.contains("trailing")));
    assert!(after.derived.len() < before.derived.len());
}

// tests/test_ttm_periods.py::test_roe_is_unavailable_when_equity_does_not_bracket_the_earnings_window
#[test]
fn roe_is_unavailable_when_equity_does_not_bracket_the_earnings_window() {
    let baseline = analyze(&apple_tables(), 1, None, false).unwrap();
    let roe = find(&baseline, "roe", "Q3 2026").expect("baseline quarterly ROE");
    let income = find(&baseline, "net_income_ttm", "Q3 2026").expect("baseline TTM net income");
    assert_eq!(roe.start, income.start, "quarterly ROE spans the TTM earnings window");
    for change in ["prior_end", "current_end", "instant_start", "equity_unit", "boolean_equity", "infinite_equity", "compact_prior_date"] {
        let mut tables = apple_tables();
        {
            let current = cell_mut(&mut tables, "balance", "stockholders_equity", "Q:2026-06-27");
            match change {
                "current_end" => {
                    current.insert("end".into(), PyValue::str("2026-06-26"));
                }
                "instant_start" => {
                    current.insert("start".into(), PyValue::str("2026-03-29"));
                }
                _ => {}
            }
        }
        let prior = cell_mut(&mut tables, "balance", "stockholders_equity", "Q:2025-06-28");
        match change {
            "prior_end" => {
                prior.insert("end".into(), PyValue::str("2025-06-27"));
            }
            "equity_unit" => {
                prior.insert("unit".into(), PyValue::str("EUR"));
            }
            "boolean_equity" => {
                prior.insert("value".into(), PyValue::Bool(true));
            }
            "infinite_equity" => {
                prior.insert("value".into(), PyValue::Float(f64::INFINITY));
            }
            "compact_prior_date" => {
                let end = prior["end"].as_str().unwrap().replace('-', "");
                prior.insert("end".into(), PyValue::Str(end));
            }
            _ => {}
        }
        assert!(find(&analyze(&tables, 1, None, false).unwrap(), "roe", "Q3 2026").is_none(), "{change}");
    }
}

// tests/test_ttm_periods.py::test_combined_ttm_amounts_keep_the_same_full_window_as_both_operands
#[test]
fn combined_ttm_amounts_keep_the_same_full_window_as_both_operands() {
    let result = analyze(&apple_tables(), 1, None, false).unwrap();
    let rows: HashMap<&str, &DerivedFact> = result.derived.iter().map(|f| (f.evidence_id.as_str(), f)).collect();
    for key in ["free_cash_flow_ttm", "capital_returned_ttm"] {
        let fact = find(&result, key, "Q3 2026").expect(key);
        for input in &fact.inputs {
            assert_eq!((&fact.start, &fact.end), (&rows[input.as_str()].start, &rows[input.as_str()].end), "{key}");
        }
    }
}

/// Every evidence id's value: cells and derived facts.
fn values(tables: &PyDict, analysis: &Analysis) -> PyDict {
    let mut out = PyDict::default();
    for table in tables.values() {
        let PyValue::Dict(table) = table else { continue };
        let PyValue::List(lines) = &table["lines"] else { continue };
        for line in lines {
            let PyValue::Dict(cells) = &line.as_dict().unwrap()["cells"] else { continue };
            for cell in cells.values() {
                if let PyValue::Dict(cell) = cell {
                    if let Some(PyValue::Str(id)) = cell.get("evidence_id") {
                        out.insert(id.clone().into(), cell["value"].clone());
                    }
                }
            }
        }
    }
    for fact in &analysis.derived {
        out.insert(fact.evidence_id.clone().into(), PyValue::Float(fact.value));
    }
    out
}

// tests/test_analytics.py::test_every_derived_fact_recomputes_from_its_inputs (and its
// predecessor: every input exists and a derived input was created earlier), over
// review, bridge and the base facts.
#[test]
fn every_derived_fact_recomputes_from_its_inputs() {
    let tables = apple_tables();
    let change = ChangeRequest { line: "operating_cash_flow", earlier: "Q3 2025", later: "Q3 2026" };
    let analysis = analyze(&tables, 1, Some(change), true).unwrap();
    let values = values(&tables, &analysis);
    let mut bit_exact = 0;
    for fact in &analysis.derived {
        for input in &fact.inputs {
            assert!(values.contains_key(input.as_str()), "{} input {input}", fact.key);
            if let Some(number) = input.strip_prefix('D') {
                assert!(number.parse::<i64>().unwrap() < fact.evidence_id[1..].parse::<i64>().unwrap(), "{}", fact.key);
            }
        }
        let PyValue::Dict(as_dict) = codec::decode(&fact.to_json().unwrap()).unwrap() else { panic!() };
        let again = ops::recompute(&as_dict, &values).unwrap().unwrap_or_else(|| panic!("{} does not recompute", fact.key));
        let tolerance = f64::max(1e-9 * fact.value.abs(), 1e-12);
        assert!((again - fact.value).abs() <= tolerance, "{} {}: {again} vs {}", fact.key, fact.evidence_id, fact.value);
        bit_exact += usize::from(again.to_bits() == fact.value.to_bits());
    }
    eprintln!("{} of {} derived facts recompute bit for bit", bit_exact, analysis.derived.len());
}

// Python `analyze(tables, start=100)` numbers from D100 (checked against
// Python 3.14.6: first id D100, 702 facts); ids are allocated before gating,
// so shifting the start shifts every id and nothing else.
#[test]
fn ids_start_at_the_requested_number_and_shift_uniformly() {
    let tables = apple_tables();
    let one = analyze(&tables, 1, None, false).unwrap();
    let hundred = analyze(&tables, 100, None, false).unwrap();
    assert_eq!(hundred.derived[0].evidence_id, "D100");
    assert_eq!((one.derived.len(), hundred.derived.len()), (702, 702));
    let shift = |id: &str| match id.strip_prefix('D') {
        Some(number) => format!("D{}", number.parse::<i64>().unwrap() + 99),
        None => id.to_string(),
    };
    for (a, b) in one.derived.iter().zip(&hundred.derived) {
        assert_eq!(shift(&a.evidence_id), b.evidence_id);
        assert_eq!(a.inputs.iter().map(|id| shift(id)).collect::<Vec<_>>(), b.inputs);
        assert_eq!((a.value.to_bits(), &a.formula, &a.label), (b.value.to_bits(), &b.formula, &b.label));
    }
    assert_eq!(hundred.movers, one.movers.iter().map(|id| shift(id)).collect::<Vec<_>>());
}

// Unguarded divisions raise as Python's do: average total assets of zero in
// ROA (`ni / ((a_now + a_then) / 2)`) is ZeroDivisionError from analyze
// (checked against Python 3.14.6 on the same mutation).
#[test]
fn an_unguarded_zero_division_raises_the_python_error_class() {
    let mut tables = apple_tables();
    cell_mut(&mut tables, "balance", "total_assets", "FY:2024-09-28").insert("value".into(), PyValue::Float(5.0e11));
    cell_mut(&mut tables, "balance", "total_assets", "FY:2025-09-27").insert("value".into(), PyValue::Float(-5.0e11));
    let error = analyze(&tables, 1, None, false).unwrap_err();
    assert_eq!(error.class_name(), "ZeroDivisionError");
}

// The one-call JSON entry point equals the typed call, and refuses inputs the
// port does not model with Unsupported (the binding then uses Python).
#[test]
fn the_json_entry_point_matches_the_typed_call() {
    let golden = load(STATEMENTS, "statements_apple_fixture");
    let mut args = serde_json::Map::new();
    args.insert("tables".into(), golden.cases[0].result.clone());
    args.insert("review".into(), Value::Bool(true));
    let text = serde_json::to_string(&Value::Object(args.clone())).unwrap();
    let from_json: Value = serde_json::from_str(&fa_core::analyze_json(&text).unwrap()).unwrap();
    let typed = analyze(&apple_tables(), 1, None, true).unwrap().to_json().unwrap();
    compare(&typed, &from_json, "$", 0).unwrap();
    let mut bad = args;
    bad["tables"]["income"]["periods"][0]["label"] = Value::from(7);
    assert_eq!(fa_core::analyze_value(&Value::Object(bad)).unwrap_err().class_name(), "Unsupported");
    assert_eq!(fa_core::analyze_json("{not json").unwrap_err().class_name(), "Unsupported");
}

// tests/test_change_bridge.py: the bridge's residual is the change minus the
// components, and the components carry their signs.
#[test]
fn the_change_bridge_reconciles_to_the_change() {
    let change = ChangeRequest { line: "operating_cash_flow", earlier: "Q3 2025", later: "Q3 2026" };
    let analysis = analyze(&apple_tables(), 1, Some(change), false).unwrap();
    let bridge: Vec<&DerivedFact> = analysis.derived.iter().filter(|f| f.kind == "bridge").collect();
    let total = bridge.iter().find(|f| f.key == "operating_cash_flow_change").expect("change fact");
    let other = bridge.iter().find(|f| f.key == "operating_cash_flow_bridge_other").expect("residual fact");
    let components: Vec<&&DerivedFact> = bridge.iter().filter(|f| f.op == "signed_diff").collect();
    assert!(components.len() >= 3);
    let explained = fa_core::pysum::py_sum_iter(components.iter().map(|f| f.value));
    assert_eq!(other.value.to_bits(), (total.value - explained).to_bits());
    assert_eq!(other.inputs[0], total.evidence_id);
    let net_income = components.iter().find(|f| f.key == "net_income_bridge").expect("net income component");
    assert!(net_income.formula.starts_with("+(") && net_income.params["sign"] == PyValue::Int(1));
    assert!(components.iter().filter(|f| f.params["sign"] == PyValue::Int(-1)).all(|f| f.formula.starts_with('\u{2212}')));
    // An unknown bridge line adds nothing (and allocates no ids).
    let none = ChangeRequest { line: "revenue", earlier: "Q3 2025", later: "Q3 2026" };
    assert_eq!(analyze(&apple_tables(), 1, Some(none), false).unwrap().derived.len(), 702);
}

// A non-finite input makes a growth value NaN; Python still ranks the movers
// (timsort with NaN keys). Python 3.14.6 on this mutation: D91 D83 D56 D42.
#[test]
fn movers_rank_a_nan_growth_value_as_python_does() {
    let mut tables = apple_tables();
    cell_mut(&mut tables, "balance", "stockholders_equity", "Q:2025-06-28").insert("value".into(), PyValue::Float(f64::INFINITY));
    let analysis = analyze(&tables, 1, None, false).unwrap();
    assert!(find(&analysis, "stockholders_equity_yoy", "Q3 2026").unwrap().value.is_nan());
    assert_eq!(analysis.movers, ["D91", "D83", "D56", "D42"]);
    let production = fa_core::analyze_with(&tables, 1, None, false, fa_core::SumSemantics::Py312).unwrap();
    assert_eq!(production.movers.len(), 4);
}


// ------------------------------------------------ axis fallback and coverage --
// tests/test_analytics.py, "axis fallback and coverage": the Python tests build
// DTE-, FITB- and APA-shaped rows; here the Apple tables are edited into the
// same shapes (no income columns, stale income columns, exact-date labels).

const APPLE_QUARTERS: [&str; 8] = ["Q4 2024", "Q1 2025", "Q2 2025", "Q3 2025", "Q4 2025", "Q1 2026", "Q2 2026", "Q3 2026"];

fn table_mut<'a>(tables: &'a mut PyDict, statement: &str) -> &'a mut PyDict {
    dict_mut(tables.get_mut(statement).expect("statement"))
}

fn periods_mut<'a>(tables: &'a mut PyDict, statement: &str) -> &'a mut Vec<PyValue> {
    let PyValue::List(periods) = table_mut(tables, statement).get_mut("periods").expect("periods") else { panic!("periods") };
    periods
}

fn text(value: Option<&PyValue>) -> String {
    match value {
        Some(PyValue::Str(text)) => text.clone(),
        other => panic!("not a string: {other:?}"),
    }
}

/// Keep the income columns that end on or before `last_end`.
fn keep_income_columns_through(tables: &mut PyDict, last_end: &str) {
    periods_mut(tables, "income").retain(|period| match period {
        PyValue::Dict(period) => text(period.get("end")).as_str() <= last_end,
        other => panic!("period {other:?}"),
    });
}

/// Give every income column but `keep` the exact-date label a filer without
/// a proven fiscal identity gets ("Quarter ended 2026-06-27").
fn exact_date_income_labels(tables: &mut PyDict, keep: Option<&str>) {
    for period in periods_mut(tables, "income") {
        let period = dict_mut(period);
        if keep == Some(text(period.get("label")).as_str()) {
            continue;
        }
        let end = text(period.get("end"));
        let label = if text(period.get("kind")) == "quarter" { format!("Quarter ended {end}") } else { format!("Year ended {end}") };
        period.insert("label".into(), PyValue::str(label));
    }
}

fn file_after_columns(tables: &mut PyDict, statement: &str, lines: &[&str]) {
    let flags = dict_mut(table_mut(tables, statement).get_mut("flags").expect("flags"));
    flags.insert("filed_after_columns".into(), PyValue::List(lines.iter().map(|line| PyValue::str(*line)).collect()));
}

fn free_cash_flow_labels(analysis: &Analysis) -> Vec<String> {
    analysis.derived.iter().filter(|fact| fact.key == "free_cash_flow").map(|fact| fact.period_label.clone()).collect()
}

// test_an_income_statement_without_columns_hands_the_axis_to_the_balance_sheet
#[test]
fn an_income_statement_without_columns_hands_the_axis_to_the_balance_sheet() {
    let mut tables = apple_tables();
    periods_mut(&mut tables, "income").clear();
    assert_eq!(Grid::new(&tables, 1).unwrap().quarters, APPLE_QUARTERS);
}

// test_free_cash_flow_is_derived_when_the_income_statement_has_no_columns
#[test]
fn free_cash_flow_is_derived_when_the_income_statement_has_no_columns() {
    let baseline = analyze(&apple_tables(), 1, None, false).unwrap();
    let mut tables = apple_tables();
    periods_mut(&mut tables, "income").clear();
    let analysis = analyze(&tables, 1, None, false).unwrap();
    assert_eq!(free_cash_flow_labels(&analysis), free_cash_flow_labels(&baseline));
}

// test_income_based_figures_stay_absent_without_a_revenue_column
#[test]
fn income_based_figures_stay_absent_without_income_columns() {
    let mut tables = apple_tables();
    periods_mut(&mut tables, "income").clear();
    let analysis = analyze(&tables, 1, None, false).unwrap();
    let income_based: Vec<&str> = analysis
        .derived
        .iter()
        .map(|fact| fact.key.as_str())
        .filter(|key| ["revenue", "gross_margin", "net_income", "net_margin", "eps"].iter().any(|prefix| key.starts_with(prefix)))
        .collect();
    assert!(income_based.is_empty(), "{income_based:?}");
}

// test_exact_date_income_labels_hand_the_axis_to_the_balance_sheet
#[test]
fn exact_date_income_labels_hand_the_axis_to_the_balance_sheet() {
    let mut tables = apple_tables();
    exact_date_income_labels(&mut tables, None);
    assert_eq!(Grid::new(&tables, 1).unwrap().quarters, APPLE_QUARTERS);
}

// test_an_income_statement_with_a_fiscal_period_column_keeps_the_axis
#[test]
fn an_income_statement_with_a_fiscal_period_column_keeps_the_axis() {
    let mut tables = apple_tables();
    exact_date_income_labels(&mut tables, Some("Q3 2026"));
    assert_eq!(Grid::new(&tables, 1).unwrap().quarters, ["Q3 2026"]);
}

// test_a_line_filed_after_the_latest_column_is_named_instead_of_not_tagged
#[test]
fn a_line_filed_after_the_latest_column_is_named_instead_of_not_tagged() {
    let mut tables = apple_tables();
    file_after_columns(&mut tables, "income", &["sales_and_marketing"]);
    let notes = analyze(&tables, 1, None, false).unwrap().notes;
    assert!(notes.contains(
        &"Filed for periods after the income statement's latest column (2026-06-27) but not shown, because the catalog \
          finds no quarterly or annual revenue figure for those periods: sales and marketing."
            .to_string()
    ), "{notes:#?}");
}

// test_the_not_tagged_note_leaves_out_net_income_when_the_filer_reports_it
#[test]
fn the_not_tagged_note_leaves_out_a_line_the_filer_reports() {
    let mut tables = apple_tables();
    file_after_columns(&mut tables, "income", &["sales_and_marketing"]);
    let notes = analyze(&tables, 1, None, false).unwrap().notes;
    let not_tagged = notes.iter().find(|note| note.starts_with("Not tagged by the filer")).expect("not-tagged note");
    assert!(!not_tagged.contains("sales and marketing"), "{not_tagged}");
}

// test_an_income_statement_without_columns_says_its_filed_lines_are_not_shown
#[test]
fn an_income_statement_without_columns_says_its_filed_lines_are_not_shown() {
    let mut tables = apple_tables();
    periods_mut(&mut tables, "income").clear();
    file_after_columns(&mut tables, "income", &["net_income", "eps_diluted", "net_interest_income"]);
    let notes = analyze(&tables, 1, None, false).unwrap().notes;
    assert!(notes.contains(
        &"The income statement has no columns: the catalog finds no quarterly or annual revenue figure under a concept \
          it recognises in the periods read. These lines are filed but not shown, and figures derived from them are not \
          computed: diluted eps, net income."
            .to_string()
    ), "{notes:#?}");
}

// test_a_stale_income_axis_gets_a_note_naming_both_end_dates
#[test]
fn a_stale_income_axis_gets_a_note_naming_both_end_dates() {
    let mut tables = apple_tables();
    keep_income_columns_through(&mut tables, "2025-12-27");
    let notes = analyze(&tables, 1, None, false).unwrap().notes;
    assert!(notes.contains(
        &"The income statement's latest column ends 2025-12-27 but the balance sheet's ends 2026-06-27: the catalog \
          finds no quarterly or annual revenue figure after 2025-12-27, so later income statement periods are not \
          shown. Derived figures follow the income statement's columns and do not extend past 2025-12-27."
            .to_string()
    ), "{notes:#?}");
}

// test_an_income_axis_one_quarter_behind_the_balance_sheet_gets_no_truncation_note
#[test]
fn an_income_axis_one_quarter_behind_the_balance_sheet_gets_no_truncation_note() {
    let mut tables = apple_tables();
    keep_income_columns_through(&mut tables, "2026-03-28");
    let notes = analyze(&tables, 1, None, false).unwrap().notes;
    assert!(!notes.iter().any(|note| note.contains("latest column ends")), "{notes:#?}");
}

// test_a_fallback_axis_note_says_which_columns_the_figures_use
#[test]
fn a_fallback_axis_note_says_which_columns_the_figures_use() {
    let mut tables = apple_tables();
    keep_income_columns_through(&mut tables, "2025-12-27");
    exact_date_income_labels(&mut tables, None);
    let notes = analyze(&tables, 1, None, false).unwrap().notes;
    assert!(notes.iter().any(|note| note.ends_with(
        "Derived figures use the balance sheet's columns, so no income statement figure is derived after 2025-12-27."
    )), "{notes:#?}");
}

// tests/test_ttm_fiscal_year_reconciliation.py::test_a_fiscal_year_ttm_that_reconciles_to_the_filed_year_is_unchanged
#[test]
fn a_fiscal_year_ttm_that_reconciles_to_the_filed_year_is_kept() {
    let analysis = analyze(&apple_tables(), 1, None, false).unwrap();
    assert_eq!(find(&analysis, "revenue_ttm", "Q4 2025").map(|fact| fact.value), Some(416_161_000_000.0));
    assert!(analysis.notes.iter().all(|note| !note.contains("is withheld")));
}

// tests/test_ttm_fiscal_year_reconciliation.py::test_a_fiscal_year_ttm_that_does_not_reconcile_is_withheld_with_both_amounts_and_sources
// and ::test_the_count_note_names_the_reconciliation_reason
#[test]
fn a_fiscal_year_ttm_that_does_not_reconcile_is_withheld_with_a_note() {
    let mut tables = apple_tables();
    let before = analyze(&tables, 1, None, false).unwrap();
    cell_mut(&mut tables, "income", "revenue", "FY:2025-09-27").insert("value".into(), PyValue::Float(416_161_000_001.0));
    let after = analyze(&tables, 1, None, false).unwrap();
    assert!(find(&after, "revenue_ttm", "Q4 2025").is_none());
    // Changed deliberately 2026-10-15 (S4.8): the TTM and three dependents at
    // Q4 2025, and now also the three later revenue TTMs that include Q4 2025
    // (Q1 to Q3 2026), each with the same three dependents.
    assert_eq!(before.derived.len() - after.derived.len(), 16);
    assert!(after.notes.contains(
        &"Revenue, trailing four quarters, for Q4 2025 is withheld: the four quarters sum to 416,161,000,000 USD, \
          but the filed FY2025 amount is 416,161,000,001 USD. The quarters come from 0000320193-26-000006 (10-Q), \
          0000320193-26-000013 (10-Q), 0000320193-26-000020 (10-Q) and 0000320193-25-000079 (10-K); the year \
          comes from 0000320193-25-000079 (10-K). The trailing figure and every calculation that uses it are \
          not shown."
            .to_string()
    ));
    assert!(after.notes.contains(
        &"16 dependent calculations are unavailable because a complete, consecutive trailing currency-flow window, \
          compatible earnings attribution or matching equity dates could not be established, or a fiscal-year \
          trailing sum does not reconcile to the filed year."
            .to_string()
    ));
    // Every kept fact keeps its id: allocation precedes the gate.
    let ids: HashMap<(String, String), String> =
        before.derived.iter().map(|f| ((f.key.clone(), f.period_label.clone()), f.evidence_id.clone())).collect();
    assert!(after.derived.iter().all(|f| ids[&(f.key.clone(), f.period_label.clone())] == f.evidence_id));
}

/// The Apple fixture with its FY2025 revenue one dollar above the four
/// quarters, so the Q4 2025 TTM does not reconcile.
fn apple_tables_with_an_unreconciled_year() -> PyDict {
    let mut tables = apple_tables();
    cell_mut(&mut tables, "income", "revenue", "FY:2025-09-27").insert("value".into(), PyValue::Float(416_161_000_001.0));
    tables
}

// tests/test_ttm_fiscal_year_reconciliation.py::test_a_later_ttm_that_includes_an_unreconciled_fourth_quarter_is_withheld
// and ::test_the_later_note_follows_the_fiscal_year_note
#[test]
fn a_later_ttm_that_includes_an_unreconciled_fourth_quarter_is_withheld_with_a_note() {
    let analysis = analyze(&apple_tables_with_an_unreconciled_year(), 1, None, false).unwrap();
    for label in ["Q1 2026", "Q2 2026", "Q3 2026"] {
        assert!(find(&analysis, "revenue_ttm", label).is_none(), "{label}");
    }
    let later = "Revenue, trailing four quarters, for Q1 2026 is withheld because it includes Q4 2025, a quarter that \
                 does not reconcile to its filed year: the four quarters ending with Q4 2025 sum to 416,161,000,000 \
                 USD, but the filed FY2025 amount is 416,161,000,001 USD. The trailing figure and every calculation \
                 that uses it are not shown.";
    let year = analysis.notes.iter().position(|note| note.starts_with("Revenue, trailing four quarters, for Q4 2025"));
    let position = analysis.notes.iter().position(|note| note == later);
    assert!(matches!((year, position), (Some(year), Some(position)) if year < position), "{:#?}", analysis.notes);
}

// tests/test_ttm_fiscal_year_reconciliation.py::test_a_reconciled_chain_keeps_its_later_ttm
#[test]
fn a_reconciled_chain_keeps_its_later_ttms() {
    let analysis = analyze(&apple_tables(), 1, None, false).unwrap();
    for label in ["Q1 2026", "Q2 2026", "Q3 2026"] {
        assert!(find(&analysis, "revenue_ttm", label).is_some(), "{label}");
    }
}

// tests/test_ttm_fiscal_year_reconciliation.py::test_a_later_ttm_of_another_line_is_unaffected
#[test]
fn a_later_ttm_of_another_line_is_unaffected() {
    let before = analyze(&apple_tables(), 1, None, false).unwrap();
    let after = analyze(&apple_tables_with_an_unreconciled_year(), 1, None, false).unwrap();
    let value = |analysis, label| find(analysis, "net_income_ttm", label).map(|fact| fact.value);
    assert_eq!(value(&after, "Q1 2026"), value(&before, "Q1 2026"));
    assert!(value(&after, "Q1 2026").is_some());
}
