//! Port of the pure parts of `fa/fiscal_identity.py`: issuer fiscal names
//! proven by a filing's own reporting period (`resolve_identities`, `label`).
//! `load_identities` (database read) stays in Python and feeds rows here.

use std::collections::BTreeSet;

use indexmap::IndexMap;

use crate::date::Date;
use crate::error::{PyError, PyResult};
use crate::pychar::strip;
use crate::value::{get, py_eq, require_hashable, PyDict, PyValue};

/// `MAX_IDENTITY_ROWS`: more rows than this withholds every name.
pub const MAX_IDENTITY_ROWS: usize = 2_000;
/// `BASIS`.
pub const BASIS: &str = "sec_own_period_focus";

/// The period kind a periodic form reports.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum PeriodKind {
    Annual,
    Quarter,
}

impl PeriodKind {
    pub fn as_str(self) -> &'static str {
        match self {
            PeriodKind::Annual => "annual",
            PeriodKind::Quarter => "quarter",
        }
    }
}

/// `_FORMS.get(form)`: `TypeError` for an unhashable value, as in Python.
pub fn form_kind(form: &PyValue) -> PyResult<Option<PeriodKind>> {
    require_hashable(form)?;
    Ok(match form.as_str() {
        Some("10-K") | Some("10-K/A") => Some(PeriodKind::Annual),
        Some("10-Q") | Some("10-Q/A") => Some(PeriodKind::Quarter),
        _ => None,
    })
}

/// `_date(value)`: a `date`, or a string that round-trips through
/// `date.fromisoformat` / `isoformat` (strict `YYYY-MM-DD`).
pub fn strict_date(value: &PyValue) -> Option<Date> {
    match value {
        PyValue::Date(date) => Some(*date),
        PyValue::Str(text) => Date::parse_iso_strict(text),
        _ => None,
    }
}

/// `_cik(value)`: an `int` (not `bool`) with `0 < value < 10_000_000_000`.
pub fn cik(value: &PyValue) -> Option<i128> {
    match value {
        PyValue::Int(i) if (1..10_000_000_000).contains(i) => Some(*i),
        _ => None,
    }
}

/// One resolved identity (`{fiscal_year, fiscal_quarter, period_kind,
/// accessions, basis}`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FiscalIdentity {
    pub fiscal_year: i128,
    pub fiscal_quarter: u8,
    pub period_kind: PeriodKind,
    /// Sorted distinct source accessions.
    pub accessions: Vec<String>,
    pub basis: &'static str,
}

/// `resolve_identities(rows)` with Python's `MAX_IDENTITY_ROWS`.
pub fn resolve_identities(rows: &[PyDict]) -> PyResult<IndexMap<String, FiscalIdentity>> {
    resolve_identities_capped(rows, MAX_IDENTITY_ROWS)
}

type Candidate = (i128, i128, u8, PeriodKind);

/// `resolve_identities(rows)` with an explicit row cap (the Python test
/// monkeypatches `MAX_IDENTITY_ROWS`). Output is keyed by ISO end date, sorted.
pub fn resolve_identities_capped(rows: &[PyDict], max_rows: usize) -> PyResult<IndexMap<String, FiscalIdentity>> {
    let mut candidates: IndexMap<String, Vec<Candidate>> = IndexMap::new();
    let mut accessions: IndexMap<String, BTreeSet<String>> = IndexMap::new();
    let mut invalid: BTreeSet<String> = BTreeSet::new();
    for (position, row) in rows.iter().enumerate() {
        if position >= max_rows {
            return Ok(IndexMap::new());
        }
        let end = strict_date(get(row, "end_date"));
        let report = strict_date(get(row, "report_date"));
        let row_cik = cik(get(row, "cik"));
        let accession = get(row, "accession");
        let (Some(end), Some(row_cik)) = (end, row_cik) else { continue };
        if Some(end) != report
            || Some(row_cik) != cik(get(row, "filing_cik"))
            || !accession.as_str().is_some_and(|text| !strip(text).is_empty())
            || !py_eq(accession, get(row, "filing_accession"))
        {
            continue;
        }
        let Some(kind) = form_kind(get(row, "filing_form"))? else { continue };
        let key = end.isoformat();
        let (year, focus) = (get(row, "fy"), get(row, "fp"));
        require_hashable(focus)?;
        let quarter = match focus.as_str() {
            Some("FY") => Some(4u8),
            Some("Q1") => Some(1),
            Some("Q2") => Some(2),
            Some("Q3") => Some(3),
            _ => None,
        };
        let form_matches = form_kind(get(row, "form"))? == Some(kind);
        let year = match year {
            PyValue::Int(year) if (1900..=2200).contains(year) => Some(*year),
            _ => None,
        };
        let (Some(year), Some(quarter)) = (year.filter(|_| form_matches), quarter) else {
            invalid.insert(key);
            continue;
        };
        if (kind == PeriodKind::Annual) != (focus.as_str() == Some("FY")) {
            invalid.insert(key);
            continue;
        }
        let choices = candidates.entry(key.clone()).or_default();
        let candidate = (row_cik, year, quarter, kind);
        if !choices.contains(&candidate) {
            choices.push(candidate);
        }
        accessions.entry(key).or_default().insert(accession.as_str().unwrap_or_default().to_string());
    }

    let mut identities: IndexMap<String, FiscalIdentity> = IndexMap::new();
    for (end, choices) in &candidates {
        if invalid.contains(end) || choices.len() != 1 {
            continue;
        }
        let (_, year, quarter, kind) = choices[0];
        identities.insert(
            end.clone(),
            FiscalIdentity {
                fiscal_year: year,
                fiscal_quarter: quarter,
                period_kind: kind,
                accessions: accessions[end].iter().cloned().collect(),
                basis: BASIS,
            },
        );
    }
    // A calendar transition can repeat a fiscal name at different exact ends:
    // withhold every end that shares a name. (`candidates` keeps each
    // surviving end's single candidate, whose issuer the sequence test reads.)
    let mut names: IndexMap<(i128, u8, PeriodKind), Vec<String>> = IndexMap::new();
    for (end, identity) in &identities {
        names.entry((identity.fiscal_year, identity.fiscal_quarter, identity.period_kind)).or_default().push(end.clone());
    }
    for ends in names.values().filter(|ends| ends.len() > 1) {
        for end in ends {
            identities.shift_remove(end);
        }
    }
    // A name that contradicts the issuer's own naming sequence is withheld.
    // Only names that survived the rules above vote (`_sequence_conflicts`).
    let issuers: IndexMap<String, i128> =
        identities.keys().map(|end| (end.clone(), candidates[end.as_str()][0].0)).collect();
    for end in sequence_conflicts(&identities, &issuers)? {
        identities.shift_remove(&end);
    }
    identities.sort_keys();
    Ok(identities)
}

/// `_QUARTER_DAYS_NUMERATOR / _QUARTER_DAYS_DENOMINATOR`: a quarter of the
/// mean 365.25-day year, 1461/16 days.
const QUARTER_DAYS_NUMERATOR: i128 = 1461;
const QUARTER_DAYS_DENOMINATOR: i128 = 16;

/// `_quarters_between(earlier, later)`: whole quarters between two ends
/// (`days / 91.3125`, rounded half up, integer arithmetic).
fn quarters_between(earlier: Date, later: Date) -> i128 {
    let days = i128::from(later.days_since(earlier));
    (2 * QUARTER_DAYS_DENOMINATOR * days + QUARTER_DAYS_NUMERATOR).div_euclid(2 * QUARTER_DAYS_NUMERATOR)
}

/// The ends `_sequence_conflicts(identities, issuers)` withholds, ascending
/// within each issuer: per issuer, a name's fiscal position (year × 4 +
/// quarter − 1) minus the whole quarters since the issuer's earliest proven
/// end is its offset; when a strict majority shares one offset every other
/// name is withheld, and without a strict majority every name is.
pub fn sequence_conflicts(
    identities: &IndexMap<String, FiscalIdentity>,
    issuers: &IndexMap<String, i128>,
) -> PyResult<Vec<String>> {
    let mut ends: Vec<&String> = identities.keys().collect();
    ends.sort();
    let mut by_issuer: IndexMap<i128, Vec<&String>> = IndexMap::new();
    for end in ends {
        by_issuer.entry(issuers[end.as_str()]).or_default().push(end);
    }
    let mut conflicts = Vec::new();
    for ends in by_issuer.values() {
        let first = Date::fromisoformat(ends[0])?;
        let mut offsets = Vec::with_capacity(ends.len());
        for end in ends {
            let identity = &identities[end.as_str()];
            let position = quarters_between(first, Date::fromisoformat(end)?);
            offsets.push(identity.fiscal_year * 4 + i128::from(identity.fiscal_quarter) - 1 - position);
        }
        let majority = offsets
            .iter()
            .copied()
            .find(|offset| 2 * offsets.iter().filter(|other| *other == offset).count() > offsets.len());
        for (end, offset) in ends.iter().zip(&offsets) {
            if majority != Some(*offset) {
                conflicts.push((*end).clone());
            }
        }
    }
    Ok(conflicts)
}

/// `label(kind, end, identities)`: `Q{n} {fy}` / `FY{fy}` when proven, else
/// `Quarter ended YYYY-MM-DD` / `Year ended YYYY-MM-DD`. `ValueError` for an
/// unknown kind or an end that is not a date or strict ISO string.
pub fn label(kind: &str, end: &PyValue, identities: &IndexMap<String, FiscalIdentity>) -> PyResult<String> {
    let period_end = strict_date(end);
    let Some(period_end) = period_end.filter(|_| matches!(kind, "quarter" | "annual")) else {
        return Err(PyError::value("Fiscal labels require a quarter or annual exact period end"));
    };
    let iso = period_end.isoformat();
    if let Some(identity) = identities.get(&iso) {
        if kind == "quarter" || identity.period_kind == PeriodKind::Annual {
            return Ok(if kind == "annual" {
                format!("FY{}", identity.fiscal_year)
            } else {
                format!("Q{} {}", identity.fiscal_quarter, identity.fiscal_year)
            });
        }
    }
    Ok(format!("{} ended {iso}", if kind == "quarter" { "Quarter" } else { "Year" }))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// tests/test_fiscal_identity.py::anchor
    fn anchor(end: &str, year: i64, focus: &str, form: &str, accession: &str, cik: i64) -> PyDict {
        let mut row = PyDict::default();
        for (key, value) in [
            ("cik", PyValue::from(cik)),
            ("filing_cik", PyValue::from(cik)),
            ("accession", PyValue::from(accession)),
            ("filing_accession", PyValue::from(accession)),
            ("end_date", PyValue::from(end)),
            ("report_date", PyValue::from(end)),
            ("form", PyValue::from(form)),
            ("filing_form", PyValue::from(form)),
            ("fy", PyValue::from(year)),
            ("fp", PyValue::from(focus)),
        ] {
            row.insert(key.into(), value);
        }
        row
    }

    fn default_anchor() -> PyDict {
        anchor("2026-08-02", 2026, "Q2", "10-Q", "0001397187-26-000127", 1397187)
    }

    fn with(mut row: PyDict, changes: &[(&str, PyValue)]) -> PyDict {
        for (key, value) in changes {
            row.insert((*key).into(), value.clone());
        }
        row
    }

    // tests/test_fiscal_identity.py::test_labels_follow_each_issuers_proven_focus_including_filing_agent_accessions
    #[test]
    fn labels_follow_each_issuers_proven_focus() {
        let cases = [
            (default_anchor(), "quarter", "Q2 2026"),
            (anchor("2026-02-01", 2025, "FY", "10-K", "0001397187-26-000127", 1397187), "annual", "FY2025"),
            (anchor("2026-01-25", 2026, "FY", "10-K", "0001397187-26-000127", 1045810), "annual", "FY2026"),
            (anchor("2026-07-26", 2027, "Q2", "10-Q", "0001397187-26-000127", 1045810), "quarter", "Q2 2027"),
            (anchor("2026-06-27", 2026, "Q3", "10-Q", "0001397187-26-000127", 320193), "quarter", "Q3 2026"),
            (anchor("2026-06-30", 2026, "FY", "10-K", "0001193125-26-323660", 789019), "annual", "FY2026"),
        ];
        for (row, kind, expected) in cases {
            let identities = resolve_identities(std::slice::from_ref(&row)).unwrap();
            assert_eq!(label(kind, get(&row, "end_date"), &identities).unwrap(), expected);
        }
    }

    // tests/test_fiscal_identity.py::test_unbound_or_incompatible_metadata_cannot_supply_a_fiscal_name
    #[test]
    fn unbound_or_incompatible_metadata_cannot_supply_a_fiscal_name() {
        let changes: Vec<(&str, PyValue)> = vec![
            ("cik", PyValue::from(320193i64)),
            ("filing_cik", PyValue::from(320193i64)),
            ("cik", PyValue::Bool(true)),
            ("filing_accession", PyValue::from("0001397187-25-000039")),
            ("accession", PyValue::None),
            ("report_date", PyValue::None),
            ("report_date", PyValue::from("2026-08-03")),
            ("end_date", PyValue::from("2026-8-2")),
            ("end_date", PyValue::from("2026-02-30")),
            ("fy", PyValue::None),
            ("fy", PyValue::Bool(true)),
            ("fy", PyValue::from("2026")),
            ("fy", PyValue::from(2300i64)),
            ("fp", PyValue::None),
            ("fp", PyValue::from("Q4")),
            ("fp", PyValue::from("FY")),
            ("form", PyValue::from("10-K")),
            ("form", PyValue::from("8-K")),
            ("filing_form", PyValue::from("8-K")),
        ];
        for change in changes {
            let row = with(default_anchor(), std::slice::from_ref(&change));
            assert!(resolve_identities(&[row]).unwrap().is_empty(), "{change:?}");
        }
    }

    // tests/test_fiscal_identity.py::test_conflicting_amendment_or_invalid_own_period_metadata_withholds_the_name
    #[test]
    fn conflicting_amendments_withhold_the_name() {
        let changes: Vec<Vec<(&str, PyValue)>> = vec![
            vec![("fy", PyValue::from(2027i64))],
            vec![("fp", PyValue::from("Q1"))],
            vec![("fy", PyValue::None)],
            vec![("form", PyValue::from("10-K"))],
            vec![("form", PyValue::from("10-K/A")), ("filing_form", PyValue::from("10-K/A")), ("fp", PyValue::from("FY"))],
        ];
        for change in changes {
            let second = with(default_anchor(), &[("accession", PyValue::from("0001397187-26-000128"))]);
            let second = with(with(second, &[("filing_accession", PyValue::from("0001397187-26-000128"))]), &change);
            for rows in [vec![default_anchor(), second.clone()], vec![second.clone(), default_anchor()]] {
                assert!(resolve_identities(&rows).unwrap().is_empty());
            }
        }
    }

    // tests/test_fiscal_identity.py::test_agreeing_amendments_retain_sorted_exact_source_accessions
    #[test]
    fn agreeing_amendments_retain_sorted_accessions() {
        let amendment = anchor("2026-08-02", 2026, "Q2", "10-Q/A", "0001397187-26-000128", 1397187);
        let identities = resolve_identities(&[amendment, default_anchor(), default_anchor()]).unwrap();
        assert_eq!(identities["2026-08-02"].accessions, vec!["0001397187-26-000127", "0001397187-26-000128"]);
    }

    // tests/test_fiscal_identity.py::test_duplicate_fiscal_names_at_distinct_exact_ends_are_both_withheld
    #[test]
    fn duplicate_fiscal_names_at_distinct_ends_are_both_withheld() {
        let rows = [default_anchor(), anchor("2026-07-31", 2026, "Q2", "10-Q", "0001397187-26-000129", 1397187)];
        assert!(resolve_identities(&rows).unwrap().is_empty());
    }

    // tests/test_fiscal_identity.py::test_a_fiscal_calendar_change_seen_only_through_two_names_withholds_both
    // (until 2026-10-15 both names stayed proven; the sequence rule withholds
    // two names that contradict each other when neither has a majority).
    #[test]
    fn a_calendar_change_seen_only_through_two_names_withholds_both() {
        let rows = [
            anchor("2025-09-30", 2025, "FY", "10-K", "0001397187-26-000127", 1397187),
            anchor("2026-12-31", 2026, "FY", "10-K", "second", 1397187),
        ];
        assert!(resolve_identities(&rows).unwrap().is_empty());
    }

    /// tests/test_fiscal_identity_sequence.py::own
    fn own(end: &str, year: i64, focus: &str, cik: i64) -> PyDict {
        let form = if focus == "FY" { "10-K" } else { "10-Q" };
        anchor(end, year, focus, form, &format!("{cik}-{end}"), cik)
    }

    fn proven_ends(rows: &[PyDict]) -> Vec<String> {
        resolve_identities(rows).unwrap().keys().cloned().collect()
    }

    const STX: [(&str, i64, &str); 13] = [
        ("2023-06-30", 2023, "FY"), ("2023-09-29", 2024, "Q1"), ("2023-12-29", 2024, "Q2"),
        ("2024-03-29", 2024, "Q3"), ("2024-06-28", 2024, "FY"), ("2024-09-27", 2025, "Q1"),
        ("2024-12-27", 2025, "Q2"), ("2025-03-28", 2025, "Q3"), ("2025-06-27", 2027, "FY"),
        ("2025-10-03", 2026, "Q1"), ("2026-01-02", 2026, "Q2"), ("2026-04-03", 2026, "Q3"),
        ("2026-07-03", 2026, "FY"),
    ];

    // tests/test_fiscal_identity_sequence.py::test_a_year_end_named_out_of_the_issuers_sequence_is_withheld
    // and ::test_withholding_one_name_leaves_every_consistent_neighbour_proven
    #[test]
    fn a_name_out_of_the_issuers_sequence_is_withheld_and_its_neighbours_kept() {
        let rows: Vec<PyDict> = STX.iter().map(|(end, year, focus)| own(end, *year, focus, 1137789)).collect();
        let identities = resolve_identities(&rows).unwrap();
        assert_eq!(identities.len(), 12);
        assert!(!identities.contains_key("2025-06-27"));
        assert_eq!(label("annual", &PyValue::from("2025-06-27"), &identities).unwrap(), "Year ended 2025-06-27");
        assert_eq!(label("quarter", &PyValue::from("2025-10-03"), &identities).unwrap(), "Q1 2026");
    }

    // tests/test_fiscal_identity_sequence.py::test_a_consistent_sequence_keeps_every_name (Kroger)
    #[test]
    fn a_consistent_16_and_12_week_sequence_keeps_every_name() {
        let rows: Vec<PyDict> = [
            ("2023-01-28", 2022, "FY"), ("2023-05-20", 2023, "Q1"), ("2023-08-12", 2023, "Q2"),
            ("2023-11-04", 2023, "Q3"), ("2024-02-03", 2023, "FY"), ("2024-05-25", 2024, "Q1"),
            ("2024-08-17", 2024, "Q2"), ("2024-11-09", 2024, "Q3"),
        ]
        .iter()
        .map(|(end, year, focus)| own(end, *year, focus, 56873))
        .collect();
        assert_eq!(proven_ends(&rows).len(), 8);
    }

    // tests/test_fiscal_identity_sequence.py::test_a_fiscal_calendar_change_never_leaves_a_wrong_name_proven
    #[test]
    fn a_calendar_change_keeps_the_majority_calendar_and_withholds_the_rest() {
        let rows: Vec<PyDict> = [
            ("2024-07-31", 2024, "FY"), ("2024-10-31", 2025, "Q1"), ("2025-01-31", 2025, "Q2"),
            ("2025-04-30", 2025, "Q3"), ("2025-07-31", 2025, "FY"), ("2025-10-31", 2026, "Q1"),
            ("2026-03-31", 2026, "Q1"), ("2026-06-30", 2026, "Q2"),
        ]
        .iter()
        .map(|(end, year, focus)| own(end, *year, focus, 2011641))
        .collect();
        assert_eq!(proven_ends(&rows), vec!["2024-07-31", "2024-10-31", "2025-01-31", "2025-04-30", "2025-07-31"]);
    }

    // tests/test_fiscal_identity_sequence.py::test_an_even_split_withholds_every_name_of_that_issuer
    // and ::test_each_issuer_is_judged_against_its_own_names_only
    #[test]
    fn an_even_split_withholds_every_name_but_only_of_that_issuer() {
        let split = [own("2024-03-31", 2024, "Q1", 9), own("2024-06-30", 2024, "Q2", 9),
                     own("2024-09-30", 2023, "Q3", 9), own("2024-12-31", 2023, "FY", 9)];
        assert!(proven_ends(&split).is_empty());
        let mut mixed = split.to_vec();
        mixed.extend([own("2025-01-26", 2025, "FY", 1045810), own("2025-04-27", 2026, "Q1", 1045810)]);
        assert_eq!(proven_ends(&mixed), vec!["2025-01-26", "2025-04-27"]);
    }

    #[test]
    fn quarters_between_rounds_elapsed_days_half_up() {
        let day = |text: &str| Date::fromisoformat(text).unwrap();
        assert_eq!(quarters_between(day("2025-01-01"), day("2025-01-01")), 0);
        // 45 days is under half a quarter (45.66), 46 is over.
        assert_eq!(quarters_between(day("2025-01-01"), day("2025-02-15")), 0);
        assert_eq!(quarters_between(day("2025-01-01"), day("2025-02-16")), 1);
        assert_eq!(quarters_between(day("2023-01-28"), day("2024-02-03")), 4);
    }

    // tests/test_fiscal_identity.py::test_an_annual_anchor_can_name_a_separately_qualified_fourth_quarter
    // and ::test_a_quarter_anchor_does_not_assert_an_annual_period
    #[test]
    fn annual_anchors_name_q4_but_quarter_anchors_never_name_a_year() {
        let annual = resolve_identities(&[anchor("2026-02-01", 2025, "FY", "10-K", "a", 1397187)]).unwrap();
        assert_eq!(label("quarter", &PyValue::from("2026-02-01"), &annual).unwrap(), "Q4 2025");
        let quarter = resolve_identities(&[default_anchor()]).unwrap();
        assert_eq!(label("annual", &PyValue::from("2026-08-02"), &quarter).unwrap(), "Year ended 2026-08-02");
    }

    // tests/test_fiscal_identity.py::test_a_capped_read_does_not_hide_a_conflict_beyond_the_limit
    #[test]
    fn a_capped_read_does_not_hide_a_conflict_beyond_the_limit() {
        let rows = [default_anchor(), default_anchor(), with(default_anchor(), &[("fy", PyValue::from(2027i64))])];
        assert!(resolve_identities_capped(&rows, 2).unwrap().is_empty());
    }

    // tests/test_fiscal_identity.py::test_a_comparative_without_its_own_filing_identity_has_only_an_exact_date_label
    #[test]
    fn a_comparative_has_only_an_exact_date_label() {
        let identities = resolve_identities(&[with(default_anchor(), &[("end_date", PyValue::from("2025-08-03"))])]).unwrap();
        assert_eq!(label("quarter", &PyValue::from("2025-08-03"), &identities).unwrap(), "Quarter ended 2025-08-03");
    }
}
