//! Golden parity for `analyze` (tests/golden/calc/analytics_<source>.json),
//! over the statement tables of tests/golden/calc/statements_<source>.json:
//! the Apple fixture, the demo AAPL book and the 20 benchmark issuers from
//! the local corpus copy; review off and on; the Apple change bridge.
//!
//! Each case compares the whole `Analysis` (derived facts in `to_dict()` key
//! order, notes, movers, headline rows, chart series) with floats by bits.
//! The only tolerance is the spec's 1 ulp on `cagr` fact values (`powf`).

mod common;

use common::*;
use serde_json::Value;

/// Compare one analyze result; returns (facts compared, cagr facts within
/// the tolerance but not bit-exact).
fn compare_analysis(case: &Case, actual: &Value) -> Result<(usize, usize), String> {
    let expected = &case.result;
    let keys = |v: &Value| v.as_object().map(|m| m.keys().cloned().collect::<Vec<_>>()).unwrap_or_default();
    if keys(expected) != keys(actual) {
        return Err(format!("$: keys {:?} vs {:?}", keys(expected), keys(actual)));
    }
    let (Some(expected_facts), Some(actual_facts)) = (expected["derived"].as_array(), actual["derived"].as_array()) else {
        return Err("$.derived is not a list".into());
    };
    if expected_facts.len() != actual_facts.len() {
        let first = expected_facts
            .iter()
            .zip(actual_facts)
            .position(|(e, a)| e["evidence_id"] != a["evidence_id"] || e["key"] != a["key"]);
        return Err(format!(
            "$.derived: {} facts vs {} (first differing position {first:?}: expected {} got {})",
            expected_facts.len(),
            actual_facts.len(),
            first.map_or(Value::Null, |i| expected_facts[i].clone()),
            first.map_or(Value::Null, |i| actual_facts[i].clone()),
        ));
    }
    let mut within = 0;
    for (position, (e, a)) in expected_facts.iter().zip(actual_facts).enumerate() {
        let ulps = if e["op"] == "cagr" { 1 } else { 0 };
        compare(e, a, &format!("$.derived[{position}]"), ulps)?;
        if ulps > 0 && compare(e, a, "$", 0).is_err() {
            within += 1;
        }
    }
    for key in ["notes", "movers", "headline", "series"] {
        compare(&expected[key], &actual[key], &format!("$.{key}"), 0)?;
    }
    Ok((expected_facts.len(), within))
}

/// The binding converts only what `analyze` reads
/// (`fa_core::analytics::input`): on pruned tables `analyze` must return the
/// same result, or raise the same error class. None when they agree.
fn pruned_difference(args: &Value) -> Option<String> {
    let Some(Value::Object(tables)) = args.get("tables") else { return None };
    let full = fa_core::codec::decode_map(tables).ok()?;
    let pruned = fa_core::analytics::input::prune_tables(&full);
    let mut pruned_args = args.clone();
    pruned_args["tables"] = fa_core::codec::encode_dict(&pruned).ok()?;
    let class = |result: Result<Value, fa_core::PyError>| result.map_err(|error| error.class_name().to_string());
    let (expected, actual) = (class(fa_core::analyze_value(args)), class(fa_core::analyze_value(&pruned_args)));
    (expected != actual).then(|| format!("{:?} vs {:?}", expected.err(), actual.err()))
}

fn run_source(source: &str, statements: &str, analytics: &str) {
    let statements_group = format!("statements_{source}");
    let analytics_group = format!("analytics_{source}");
    let set = GoldenSet::new(&[(statements_group.as_str(), statements), (analytics_group.as_str(), analytics)]);
    let golden = set.resolved(&analytics_group);
    let mut failures = Vec::new();
    let (mut facts, mut within) = (0, 0);
    for case in &golden.cases {
        assert_eq!(case.function, "analyze", "{}", case.id);
        let args = Value::Object(case.args.clone());
        if let Some(difference) = pruned_difference(&args) {
            failures.push(format!("{}: pruned tables differ: {difference}", case.id));
        }
        match fa_core::analyze_value(&args) {
            Err(error) => {
                if case.error.as_deref() != Some(error.class_name()) {
                    failures.push(format!("{}: raised {error} (expected {:?})", case.id, case.error));
                }
            }
            Ok(actual) => {
                if case.error.is_some() {
                    failures.push(format!("{}: expected {:?}, got a result", case.id, case.error));
                    continue;
                }
                match compare_analysis(case, &actual) {
                    Ok((count, near)) => {
                        facts += count;
                        within += near;
                    }
                    Err(difference) => failures.push(format!("{}: {difference}", case.id)),
                }
            }
        }
    }
    eprintln!(
        "golden {analytics_group} (python {}): {} cases, {} passed, {facts} derived facts compared ({within} cagr within 1 ulp, rest bit-exact)",
        golden.python,
        golden.cases.len(),
        golden.cases.len() - failures.len()
    );
    assert!(failures.is_empty(), "{} of {} {analytics_group} cases differ from Python:\n{}", failures.len(), golden.cases.len(), failures.join("\n"));
}

macro_rules! golden_sources {
    ($($name:ident: $source:literal),* $(,)?) => {
        $(
            #[test]
            fn $name() {
                run_source(
                    $source,
                    include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/statements_", $source, ".json")),
                    include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/analytics_", $source, ".json")),
                );
            }
        )*
    };
}

golden_sources! {
    analytics_apple_fixture: "apple_fixture",
    analytics_demo_aapl: "demo_aapl",
    analytics_aapl: "aapl",
    analytics_amzn: "amzn",
    analytics_dhi: "dhi",
    analytics_f: "f",
    analytics_gold: "gold",
    analytics_googl: "googl",
    analytics_gs: "gs",
    analytics_hd: "hd",
    analytics_hood: "hood",
    analytics_hpe: "hpe",
    analytics_jnj: "jnj",
    analytics_jpm: "jpm",
    analytics_low: "low",
    analytics_lulu: "lulu",
    analytics_meta: "meta",
    analytics_msft: "msft",
    analytics_mu: "mu",
    analytics_nvda: "nvda",
    analytics_tsla: "tsla",
    analytics_xom: "xom",
    // Coverage issuers (COVERAGE_TICKERS): utility revenue from the fallback
    // concept (DTE, XEL), the balance-sheet axis fallback (SYF), a fiscal name
    // withheld as out of sequence (STX) and a fiscal-year TTM withheld because
    // it does not reconcile to the filed year (NI).
    analytics_dte: "dte",
    analytics_syf: "syf",
    analytics_xel: "xel",
    analytics_stx: "stx",
    analytics_ni: "ni",
}
