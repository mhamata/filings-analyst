//! Analyzer parity against Postgres' own output, captured by
//! `scripts/capture_search_golden.py fixture` into
//! `tests/golden/search/analyzer-v1.json`: `to_tsvector('english', text)`,
//! `websearch_to_tsquery`, `plainto_tsquery` and the app's OR rewrite.
//! Needs no database: the golden is committed.

use fa_search::analyzer::to_tsvector;
use fa_search::tsquery::{pg_text, plainto_or_query, plainto_tsquery, websearch_to_tsquery};
use serde_json::Value;

fn golden() -> Value {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/search/analyzer-v1.json");
    let text = std::fs::read_to_string(path).expect("analyzer golden is committed");
    serde_json::from_str(&text).expect("analyzer golden is JSON")
}

fn cases<'a>(golden: &'a Value, key: &str) -> &'a Vec<Value> {
    golden[key].as_array().unwrap_or_else(|| panic!("golden has no {key}"))
}

/// Postgres prints an empty tsquery as the empty string (with a NOTICE).
fn expected(case: &Value, key: &str) -> String {
    case[key].as_str().unwrap_or("").to_string()
}

#[test]
fn to_tsvector_matches_postgres_on_every_captured_text() {
    let golden = golden();
    let mismatches: Vec<String> = cases(&golden, "tsvector_cases")
        .iter()
        .filter_map(|case| {
            let text = case["text"].as_str().expect("text");
            let want = expected(case, "tsvector");
            let got = to_tsvector(text).to_pg_text();
            (got != want).then(|| format!("{text:?}\n  pg:   {want}\n  rust: {got}"))
        })
        .collect();
    assert!(mismatches.is_empty(), "{} tsvector mismatches:\n{}", mismatches.len(), mismatches.join("\n"));
}

#[test]
fn websearch_to_tsquery_matches_postgres_on_every_captured_query() {
    let golden = golden();
    let mismatches: Vec<String> = cases(&golden, "tsquery_cases")
        .iter()
        .filter_map(|case| {
            let query = case["query"].as_str().expect("query");
            let want = expected(case, "websearch");
            let got = pg_text(&websearch_to_tsquery(query));
            (got != want).then(|| format!("{query:?}\n  pg:   {want}\n  rust: {got}"))
        })
        .collect();
    assert!(mismatches.is_empty(), "{} websearch mismatches:\n{}", mismatches.len(), mismatches.join("\n"));
}

#[test]
fn plainto_tsquery_matches_postgres_on_every_captured_query() {
    let golden = golden();
    let mismatches: Vec<String> = cases(&golden, "tsquery_cases")
        .iter()
        .filter_map(|case| {
            let query = case["query"].as_str().expect("query");
            let want = expected(case, "plainto");
            let got = pg_text(&plainto_tsquery(query));
            (got != want).then(|| format!("{query:?}\n  pg:   {want}\n  rust: {got}"))
        })
        .collect();
    assert!(mismatches.is_empty(), "{} plainto mismatches:\n{}", mismatches.len(), mismatches.join("\n"));
}

#[test]
fn or_top_up_query_matches_the_app_rewrite_on_every_captured_query() {
    let golden = golden();
    let mismatches: Vec<String> = cases(&golden, "tsquery_cases")
        .iter()
        .filter_map(|case| {
            let query = case["query"].as_str().expect("query");
            let want = expected(case, "or");
            let got = pg_text(&plainto_or_query(query));
            (got != want).then(|| format!("{query:?}\n  pg:   {want}\n  rust: {got}"))
        })
        .collect();
    assert!(mismatches.is_empty(), "{} OR-query mismatches:\n{}", mismatches.len(), mismatches.join("\n"));
}
