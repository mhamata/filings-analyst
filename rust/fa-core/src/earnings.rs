//! Port of `fa/earnings.py`: earnings attribution from the source concept and
//! every original input (parent vs consolidated vs common-stockholder).
//!
//! Rows are Python dicts ([`PyValue`]); a derived row's
//! `derivation_sources` are walked with Python's limits: depth <= 16, a shared
//! budget of 1024 visits, 2..=256 children, and cycle detection (an
//! [`PyValue::AncestorRef`] child is a cycle).

use crate::date::Date;
use crate::value::{get, PyDict, PyValue};

/// An attribution scope (`earnings.SCOPES` values plus `unknown` / `mixed`).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Scope {
    Parent,
    Consolidated,
    CommonStockholders,
    Unknown,
    Mixed,
}

impl Scope {
    pub fn as_str(self) -> &'static str {
        match self {
            Scope::Parent => "parent",
            Scope::Consolidated => "consolidated",
            Scope::CommonStockholders => "common_stockholders",
            Scope::Unknown => "unknown",
            Scope::Mixed => "mixed",
        }
    }

    pub fn parse(text: &str) -> Option<Scope> {
        [Scope::Parent, Scope::Consolidated, Scope::CommonStockholders, Scope::Unknown, Scope::Mixed]
            .into_iter()
            .find(|scope| scope.as_str() == text)
    }

    /// Member of `earnings.KNOWN`.
    pub fn is_known(self) -> bool {
        matches!(self, Scope::Parent | Scope::Consolidated | Scope::CommonStockholders)
    }

    /// `earnings.LABELS[scope]`.
    pub fn label(self) -> &'static str {
        match self {
            Scope::Parent => "net income attributable to parent",
            Scope::Consolidated => "consolidated net income including noncontrolling interests",
            Scope::CommonStockholders => "net income available to common stockholders",
            Scope::Unknown => "earnings with unknown attribution",
            Scope::Mixed => "earnings with mixed attribution",
        }
    }
}

/// `earnings.SCOPES`: US GAAP earnings concept -> attribution.
pub const SCOPES: [(&str, Scope); 3] = [
    ("NetIncomeLoss", Scope::Parent),
    ("ProfitLoss", Scope::Consolidated),
    ("NetIncomeLossAvailableToCommonStockholdersBasic", Scope::CommonStockholders),
];

/// `earnings.equity_scope` table.
pub const EQUITY_SCOPES: [(&str, Scope); 3] = [
    ("StockholdersEquity", Scope::Parent),
    ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", Scope::Consolidated),
    ("CommonStockholdersEquity", Scope::CommonStockholders),
];

/// `SCOPES.get(concept)`.
pub fn concept_scope(concept: Option<&str>) -> Option<Scope> {
    let concept = concept?;
    SCOPES.iter().find(|(name, _)| *name == concept).map(|(_, scope)| *scope)
}

/// `concept(row)`: the row's `concept` string without a `us-gaap:` prefix.
pub fn concept(row: &PyValue) -> Option<&str> {
    let PyValue::Dict(dict) = row else { return None };
    let PyValue::Str(value) = get(dict, "concept") else { return None };
    Some(value.strip_prefix("us-gaap:").unwrap_or(value))
}

/// `concept(row)` for a row known to be a dict.
pub fn dict_concept(dict: &PyDict) -> Option<&str> {
    let PyValue::Str(value) = get(dict, "concept") else { return None };
    Some(value.strip_prefix("us-gaap:").unwrap_or(value))
}

/// `is_earnings(row)`.
pub fn is_earnings(row: &PyValue) -> bool {
    row.as_dict().is_some_and(is_earnings_dict)
}

/// `is_earnings(row)` for a row known to be a dict.
pub fn is_earnings_dict(dict: &PyDict) -> bool {
    concept_scope(dict_concept(dict)).is_some()
        || get(dict, "metric").as_str() == Some("net_income")
        || !get(dict, "earnings_scope").is_none()
}

/// The default visit budget of `source_earnings_scope`.
pub const SCOPE_BUDGET: i64 = 1024;
/// The deepest derivation level `source_earnings_scope` reads.
pub const SCOPE_MAX_DEPTH: usize = 16;

fn scope_walk(row: &PyValue, depth: usize, budget: &mut i64) -> Scope {
    match row {
        PyValue::Dict(dict) => scope_walk_dict(dict, depth, budget),
        // Not a dict, or a cycle back to an ancestor (`id(row) in seen`).
        _ => {
            *budget -= 1;
            Scope::Unknown
        }
    }
}

fn scope_walk_dict(dict: &PyDict, depth: usize, budget: &mut i64) -> Scope {
    *budget -= 1;
    if depth > SCOPE_MAX_DEPTH || *budget < 0 {
        return Scope::Unknown;
    }
    let own = concept_scope(dict_concept(dict)).unwrap_or(Scope::Unknown);
    if !get(dict, "derived").truthy() {
        return own;
    }
    let PyValue::List(children) = get(dict, "derivation_sources") else {
        return Scope::Unknown;
    };
    if !(2..=256).contains(&children.len()) {
        return Scope::Unknown;
    }
    // A set comprehension: every child is visited (no short circuit).
    let mut scopes: Vec<Scope> = Vec::new();
    for child in children {
        let scope = scope_walk(child, depth + 1, budget);
        if !scopes.contains(&scope) {
            scopes.push(scope);
        }
    }
    if own.is_known() && !scopes.contains(&own) {
        scopes.push(own);
    }
    if scopes.contains(&Scope::Mixed) || scopes.iter().filter(|s| s.is_known()).count() > 1 {
        return Scope::Mixed;
    }
    if scopes.len() == 1 {
        scopes[0]
    } else {
        Scope::Unknown
    }
}

/// `source_earnings_scope(row)` with a fresh budget of 1024.
pub fn source_earnings_scope(row: &PyValue) -> Scope {
    let mut budget = SCOPE_BUDGET;
    scope_walk(row, 0, &mut budget)
}

/// `source_earnings_scope(row, _depth=depth, _budget=budget)` for callers that
/// share a budget across calls, as Python's keyword arguments allow.
pub fn source_earnings_scope_with(row: &PyValue, depth: usize, budget: &mut i64) -> Scope {
    scope_walk(row, depth, budget)
}

/// `source_earnings_scope(row)` for a row known to be a dict.
pub fn source_earnings_scope_dict(row: &PyDict) -> Scope {
    let mut budget = SCOPE_BUDGET;
    scope_walk_dict(row, 0, &mut budget)
}

/// `compatible_earnings(rows)`: every row has the same known scope.
pub fn compatible_earnings<'a>(rows: impl IntoIterator<Item = &'a PyValue>) -> bool {
    same_known_scope(rows.into_iter().map(source_earnings_scope))
}

/// `compatible_earnings(rows)` for rows known to be dicts.
pub fn compatible_earnings_dicts<'a>(rows: impl IntoIterator<Item = &'a PyDict>) -> bool {
    same_known_scope(rows.into_iter().map(source_earnings_scope_dict))
}

fn same_known_scope(all: impl Iterator<Item = Scope>) -> bool {
    let mut scopes: Vec<Scope> = Vec::new();
    for scope in all {
        if !scopes.contains(&scope) {
            scopes.push(scope);
        }
    }
    scopes.len() == 1 && scopes[0].is_known()
}

/// The `earnings_scope_basis` values.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ScopeBasis {
    MixedInputs,
    Unknown,
    SameScopeInputs,
    UsGaapConcept,
}

impl ScopeBasis {
    pub fn as_str(self) -> &'static str {
        match self {
            ScopeBasis::MixedInputs => "mixed_inputs",
            ScopeBasis::Unknown => "unknown",
            ScopeBasis::SameScopeInputs => "same_scope_inputs",
            ScopeBasis::UsGaapConcept => "us_gaap_concept",
        }
    }
}

/// `earnings_metadata(row)`: `None` for `{}`, otherwise the scope and basis.
pub fn earnings_metadata(row: &PyValue) -> Option<(Scope, ScopeBasis)> {
    if !is_earnings(row) {
        return None;
    }
    let scope = source_earnings_scope(row);
    let derived = row.as_dict().is_some_and(|dict| get(dict, "derived").truthy());
    let basis = match scope {
        Scope::Mixed => ScopeBasis::MixedInputs,
        Scope::Unknown => ScopeBasis::Unknown,
        _ if derived => ScopeBasis::SameScopeInputs,
        _ => ScopeBasis::UsGaapConcept,
    };
    Some((scope, basis))
}

/// `earnings_metadata(row)` as Python's dict (`{}` when not earnings).
pub fn earnings_metadata_dict(row: &PyValue) -> PyDict {
    let mut out = PyDict::default();
    if let Some((scope, basis)) = earnings_metadata(row) {
        out.insert("earnings_scope".into(), PyValue::str(scope.as_str()));
        out.insert("earnings_scope_basis".into(), PyValue::str(basis.as_str()));
    }
    out
}

/// `equity_scope(row)`.
pub fn equity_scope(row: &PyValue) -> Scope {
    let Some(name) = concept(row) else { return Scope::Unknown };
    EQUITY_SCOPES.iter().find(|(concept, _)| *concept == name).map_or(Scope::Unknown, |(_, scope)| *scope)
}

/// `ratio_context(scope, role, cash_conversion=...)` as `(label, note)`.
/// `scope` is the raw value Python receives; a string outside `LABELS` reads
/// as unknown, as Python's `LABELS.get(scope, LABELS['unknown'])` does.
pub fn ratio_context(scope: &str, role: &str, cash_conversion: bool) -> RatioContext {
    let parsed = Scope::parse(scope).filter(|s| s.is_known());
    let mut note = match parsed {
        None => "The earnings attribution is unverified; this ratio is unavailable.".to_string(),
        Some(known) => format!(
            "The earnings {role} follows the US GAAP concept for {}; this is an attribution basis, not a quotation of the issuer\u{2019}s printed row label.",
            known.label()
        ),
    };
    if cash_conversion {
        if let Some(known) = parsed {
            note.push_str(match known {
                Scope::Parent => " Operating cash flow covers the consolidated entity while the denominator is parent-attributable earnings; no noncontrolling-interest adjustment is inferred.",
                Scope::CommonStockholders => " Operating cash flow covers the consolidated entity while the denominator is common-stockholder earnings; no common-earnings bridge is inferred.",
                _ => " Both inputs use consolidated attribution; common-stockholder earnings are not inferred.",
            });
        }
    }
    let label = Scope::parse(scope).map_or(Scope::Unknown.label(), Scope::label);
    RatioContext { scope: scope.to_string(), role: role.to_string(), label: label.to_string(), note }
}

/// `ratio_context` output (`{scope, role, label, note}`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RatioContext {
    pub scope: String,
    pub role: String,
    pub label: String,
    pub note: String,
}

fn headline_label(value: &PyValue) -> Option<(char, i64)> {
    // re.fullmatch(r'Q([1-4]) ([0-9]{4})', ...): ASCII digits only.
    let text = value.as_str()?;
    let bytes = text.as_bytes();
    if bytes.len() != 7 || bytes[0] != b'Q' || !(b'1'..=b'4').contains(&bytes[1]) || bytes[2] != b' ' {
        return None;
    }
    let year = &bytes[3..7];
    if !year.iter().all(u8::is_ascii_digit) {
        return None;
    }
    Some((bytes[1] as char, year.iter().fold(0i64, |acc, b| acc * 10 + i64::from(b - b'0'))))
}

/// `comparable_headline_periods(current, prior)`: source-owned fiscal labels
/// and durations establish a year-ago quarter. Any missing key, wrong type or
/// unparseable date is `false` (Python catches KeyError/TypeError/ValueError).
/// Dates use the lenient `date.fromisoformat` (compact forms accepted).
pub fn comparable_headline_periods(current: &PyValue, prior: &PyValue) -> bool {
    fn field<'a>(item: &'a PyValue, key: &str) -> Option<&'a PyValue> {
        item.as_dict()?.get(key)
    }
    fn date(item: &PyValue, key: &str) -> Option<Date> {
        Date::fromisoformat(field(item, key)?.as_str()?).ok()
    }
    let (Some(now), Some(then)) = (
        field(current, "period").and_then(headline_label),
        field(prior, "period").and_then(headline_label),
    ) else {
        return false;
    };
    if now.0 != then.0 || now.1 != then.1 + 1 {
        return false;
    }
    let (Some(start0), Some(start1)) = (date(current, "period_start"), date(prior, "period_start")) else {
        return false;
    };
    let (Some(end0), Some(end1)) = (date(current, "period_end"), date(prior, "period_end")) else {
        return false;
    };
    [(start0, end0), (start1, end1)].iter().all(|(start, end)| (80..=100).contains(&(end.days_since(*start) + 1)))
        && (350..=380).contains(&end0.days_since(end1))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row(concept: &str, derived: bool, children: Option<Vec<PyValue>>) -> PyValue {
        let mut dict = PyDict::default();
        dict.insert("concept".into(), PyValue::str(concept));
        dict.insert("value".into(), PyValue::Int(10));
        dict.insert("derived".into(), PyValue::Bool(derived));
        if let Some(children) = children {
            dict.insert("derivation_sources".into(), PyValue::List(children));
        }
        PyValue::Dict(dict)
    }

    // tests/test_earnings_meaning_acceptance.py::
    //   test_representative_parent_consolidated_and_common_earnings_follow_the_concept_not_amount_order
    #[test]
    fn earnings_follow_the_concept_not_the_amount() {
        for (concept, expected) in [
            ("NetIncomeLoss", Scope::Parent),
            ("ProfitLoss", Scope::Consolidated),
            ("NetIncomeLossAvailableToCommonStockholdersBasic", Scope::CommonStockholders),
        ] {
            let leaf = row(&format!("us-gaap:{concept}"), false, None);
            assert_eq!(earnings_metadata(&leaf), Some((expected, ScopeBasis::UsGaapConcept)));
        }
    }

    // tests/test_earnings_meaning_acceptance.py::
    //   test_serialized_scope_annotations_do_not_override_original_concepts_and_complete_leaf_scope
    #[test]
    fn serialized_scope_annotations_do_not_override_original_concepts() {
        let parent = row("NetIncomeLoss", false, None);
        let base = || {
            let mut r = row("NetIncomeLoss", true, Some(vec![parent.clone(), parent.clone()]));
            if let PyValue::Dict(d) = &mut r {
                d.insert("earnings_scope".into(), PyValue::str("consolidated"));
            }
            r
        };
        let mut forged = PyDict::default();
        forged.insert("concept".into(), PyValue::str("custom:NetIncomeLoss"));
        forged.insert("earnings_scope".into(), PyValue::str("parent"));
        assert_eq!(source_earnings_scope(&PyValue::Dict(forged)), Scope::Unknown);
        let with_child = |child: PyValue| {
            let mut r = base();
            if let PyValue::Dict(d) = &mut r {
                if let Some(PyValue::List(children)) = d.get_mut("derivation_sources") {
                    children[1] = child;
                }
            }
            r
        };
        assert_eq!(source_earnings_scope(&with_child(row("ProfitLoss", false, None))), Scope::Mixed);
        assert_eq!(source_earnings_scope(&with_child(row("custom:UnverifiedEarnings", false, None))), Scope::Unknown);
        assert_eq!(source_earnings_scope(&with_child(PyValue::AncestorRef)), Scope::Unknown);
        let mut incomplete = base();
        if let PyValue::Dict(d) = &mut incomplete {
            d.insert("derivation_sources".into(), PyValue::List(vec![]));
        }
        assert_eq!(source_earnings_scope(&incomplete), Scope::Unknown);
        assert_eq!(source_earnings_scope(&base()), Scope::Parent);
    }

    #[test]
    fn deep_or_over_budget_trees_are_unknown() {
        let mut node = row("NetIncomeLoss", false, None);
        for _ in 0..17 {
            node = row("NetIncomeLoss", true, Some(vec![node.clone(), row("NetIncomeLoss", false, None)]));
        }
        assert_eq!(source_earnings_scope(&node), Scope::Unknown);
    }

    // tests/test_earnings_semantics.py::test_year_ago_period_gate_counts_both_first_and_last_days
    #[test]
    fn year_ago_period_gate_counts_both_first_and_last_days() {
        for (days, allowed) in [(79, false), (80, true), (100, true), (101, false)] {
            let source = |year: i64| {
                let end = Date::new(year, 6, 30).unwrap();
                let mut d = PyDict::default();
                d.insert("period".into(), PyValue::str(format!("Q2 {year}")));
                d.insert("period_start".into(), PyValue::str(end.add_days(-(days - 1)).unwrap().isoformat()));
                d.insert("period_end".into(), PyValue::str(format!("{year}-06-30")));
                PyValue::Dict(d)
            };
            assert_eq!(comparable_headline_periods(&source(2026), &source(2025)), allowed, "{days}");
        }
    }
}
