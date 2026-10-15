//! `period_safe_facts` and `attribution_safe_facts`: the two gates every
//! derived fact passes, in order, after all facts (and ids) exist.
//!
//! Ids are allocated before gating, so a withheld fact never renumbers the
//! survivors; a fact is withheld when its own window is invalid, when any
//! input was withheld, or when the net income cells it rests on (walked down
//! the dependency graph to root cells) have incompatible attribution.

use indexmap::IndexMap;

use crate::earnings::{compatible_earnings_dicts, dict_concept, ratio_context, source_earnings_scope_dict, Scope, EQUITY_SCOPES};
use crate::error::PyResult;
use crate::fasthash::FastHash;
use crate::pychar::is_word;
use crate::value::PyDict;

use super::{DerivedFact, Grid};

/// `period_safe_facts(grid, candidates)`: keep facts whose window is valid
/// and whose every input is a cell or an already accepted fact. Returns the
/// accepted facts and the number withheld.
pub fn period_safe_facts(grid: &Grid, candidates: Vec<DerivedFact>) -> (Vec<DerivedFact>, usize) {
    let mut known: std::collections::HashSet<String, FastHash> = grid.cells.values().map(|cell| cell.id.to_string()).collect();
    let total = candidates.len();
    let mut accepted = Vec::with_capacity(total);
    for fact in candidates {
        if fact.valid_period && fact.inputs.iter().all(|id| known.contains(id)) {
            known.insert(fact.evidence_id.clone());
            accepted.push(fact);
        }
    }
    let dropped = total - accepted.len();
    (accepted, dropped)
}

/// `equity_scope(cell)`.
fn equity_scope_dict(cell: &PyDict) -> Scope {
    let Some(name) = dict_concept(cell) else { return Scope::Unknown };
    EQUITY_SCOPES.iter().find(|(concept, _)| *concept == name).map_or(Scope::Unknown, |(_, scope)| *scope)
}

/// Python's `re.IGNORECASE` equivalents for the letters of "net income":
/// each letter matches its other case, and `i` also matches U+0130 (capital
/// I with dot) and U+0131 (dotless i).
fn letter_matches(pattern: char, c: char) -> bool {
    match pattern {
        'i' => matches!(c, 'i' | 'I' | '\u{130}' | '\u{131}'),
        ' ' => c == ' ',
        _ => c == pattern || c == pattern.to_ascii_uppercase(),
    }
}

/// `re.sub(r'(?i)\bnet income\b', replacement, text)`: every
/// non-overlapping match, left to right, at Unicode word boundaries
/// (`\w` as Python defines it). The replacement has no backslashes.
pub fn replace_net_income(text: &str, replacement: &str) -> String {
    const PATTERN: [char; 10] = ['n', 'e', 't', ' ', 'i', 'n', 'c', 'o', 'm', 'e'];
    let chars: Vec<char> = text.chars().collect();
    let mut out = String::with_capacity(text.len());
    let mut position = 0;
    while position < chars.len() {
        let end = position + PATTERN.len();
        let matched = end <= chars.len()
            && (position == 0 || !is_word(chars[position - 1]))
            && PATTERN.iter().zip(&chars[position..end]).all(|(p, c)| letter_matches(*p, *c))
            && (end == chars.len() || !is_word(chars[end]));
        if matched {
            out.push_str(replacement);
            position = end;
        } else {
            out.push(chars[position]);
            position += 1;
        }
    }
    out
}

/// `attribution_safe_facts(grid, candidates)`: walk each fact's inputs down
/// to root cells; withhold facts whose net income roots are incompatible
/// (and ROE / DuPont ROE whose equity scope differs), and label the
/// survivors' earnings attribution (mutating label, formula, note and the
/// `earnings_*` fields as Python does). Returns survivors and the count
/// withheld.
pub fn attribution_safe_facts(grid: &Grid, candidates: Vec<DerivedFact>) -> PyResult<(Vec<DerivedFact>, usize)> {
    // evidence id -> (line, cell); a later duplicate id replaces the value
    // in place, as dict assignment does.
    let mut cells: IndexMap<&str, (&str, &PyDict), FastHash> = IndexMap::with_capacity_and_hasher(grid.cells.len(), FastHash::default());
    for ((line, _), cell) in &grid.cells {
        cells.insert(cell.id, (line.as_str(), cell.dict));
    }
    // Root sets are sorted positions in `cells`; set iteration order is
    // irrelevant to the result because the compatibility gate requires one
    // known scope among all roots (see docs/rust/CANDIDATE-FIXES.md A6).
    let mut leaves: std::collections::HashMap<String, Vec<usize>, FastHash> =
        (0..cells.len()).map(|position| (cells.get_index(position).expect("in range").0.to_string(), vec![position])).collect();
    let total = candidates.len();
    let mut out = Vec::with_capacity(total);
    'facts: for mut fact in candidates {
        let mut roots: Vec<usize> = Vec::new();
        for identifier in &fact.inputs {
            match leaves.get(identifier) {
                Some(found) => roots.extend_from_slice(found),
                None => continue 'facts,
            }
        }
        roots.sort_unstable();
        roots.dedup();
        let earning_rows: Vec<&PyDict> = roots
            .iter()
            .filter_map(|position| {
                let (_, (line, cell)) = cells.get_index(*position).expect("in range");
                (*line == "net_income").then_some(*cell)
            })
            .collect();
        if !earning_rows.is_empty() {
            if !compatible_earnings_dicts(earning_rows.iter().copied()) {
                continue;
            }
            let scope = source_earnings_scope_dict(earning_rows[0]);
            if fact.key == "roe" || fact.key == "dupont_roe" {
                let equity: Vec<&PyDict> = roots
                    .iter()
                    .filter_map(|position| {
                        let (_, (line, cell)) = cells.get_index(*position).expect("in range");
                        (*line == "stockholders_equity").then_some(*cell)
                    })
                    .collect();
                if equity.is_empty() || equity.iter().any(|cell| equity_scope_dict(cell) != scope) {
                    continue;
                }
            }
            let label = scope.label();
            if fact.line == Some("net_income") && matches!(fact.kind, "amount" | "growth" | "change" | "streak" | "inflection") {
                fact.earnings_scope = Some(scope.as_str());
                fact.earnings_scope_basis = Some("same_scope_inputs");
                fact.label = replace_net_income(&fact.label, label);
                fact.formula = replace_net_income(&fact.formula, label);
            }
            if matches!(fact.key.as_str(), "cash_conversion" | "net_margin" | "net_margin_period" | "roe" | "dupont_roe") {
                let cash_conversion = fact.key == "cash_conversion";
                let role = if cash_conversion { "denominator" } else { "numerator" };
                let context = ratio_context(scope.as_str(), role, cash_conversion);
                fact.note = Some(context.note.clone());
                fact.earnings_context = Some(context);
                fact.formula = replace_net_income(&fact.formula, label);
            } else if fact.earnings_scope.map_or(true, str::is_empty) {
                let prefix = match &fact.note {
                    Some(note) if !note.is_empty() => format!("{note} "),
                    _ => String::new(),
                };
                fact.note = Some(format!(
                    "{prefix}The earnings inputs use {label}; no common-stockholder earnings numerator is inferred."
                ));
            }
        }
        leaves.insert(fact.evidence_id.clone(), roots);
        out.push(fact);
    }
    let dropped = total - out.len();
    Ok((out, dropped))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn net_income_is_replaced_at_word_boundaries_ignoring_case() {
        let to = "net income attributable to parent";
        assert_eq!(replace_net_income("Net income growth, year over year", to), format!("{to} growth, year over year"));
        assert_eq!(replace_net_income("(Net income Q3 2026 \u{2212} Net income Q3 2025)", to), format!("({to} Q3 2026 \u{2212} {to} Q3 2025)"));
        assert_eq!(replace_net_income("Net incomes and net income_x", to), "Net incomes and net income_x");
        assert_eq!(replace_net_income("NET \u{130}NCOME", "X"), "X");
        assert_eq!(replace_net_income("anet income", "X"), "anet income");
        assert_eq!(replace_net_income("net income net income", "X"), "X X");
    }
}
