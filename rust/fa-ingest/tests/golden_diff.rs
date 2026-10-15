//! Tier S replay of the heading-diff goldens (`fa-ingest-golden-v1`).
//!
//! - `heading_diff` (10-K Item 1A, captured in slice 5.0): each case's engine
//!   input is rebuilt from its recorded queries. The compared filings are the
//!   result's `latest` and `prior` identities (gathered by Python, passed
//!   through by the engine); their passages are the rows of the trailing chunk
//!   queries, one per filing.
//! - `heading_diff_scopes` (10-K Item 7 and 10-Q Part II Item 1A, slice 5.3):
//!   each case carries the engine input Python built (`ChangesInput.to_json()`).
//!
//! Every committed input is embedded at compile time, so the test runs
//! unchanged under wasmtime (wasm32-wasip1).

use std::io::Read;

use fa_ingest::canon;
use fa_ingest::diff::{self, ChangesInput, Chunk, Filing};
use fa_ingest::pyjson::{self, Value};

macro_rules! golden {
    ($group:literal) => {
        include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/", $group, ".json"))
    };
}

macro_rules! input {
    ($dir:literal, $file:literal) => {
        (
            concat!("tests/golden/ingest/inputs/", $dir, "/", $file),
            include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/inputs/", $dir, "/", $file))
                as &[u8],
        )
    };
}

static RECORDINGS: &[(&str, &[u8])] = &[
    input!("heading_diff", "AAPL_latest.json.gz"),
    input!("heading_diff", "AAPL_0000320193-24-000123.json.gz"),
    input!("heading_diff", "AAPL_0000320193-21-000105.json.gz"),
    input!("heading_diff", "F_latest.json.gz"),
];

fn gunzip(path: &str, files: &[(&str, &[u8])]) -> Vec<u8> {
    let (_, gz) = files.iter().find(|(name, _)| *name == path).unwrap_or_else(|| panic!("{path} is not embedded"));
    let mut body = Vec::new();
    flate2::read::GzDecoder::new(*gz).read_to_end(&mut body).expect("gzip input");
    body
}

fn get<'v, 'a>(value: &'v Value<'a>, key: &str) -> &'v Value<'a> {
    value.as_object().and_then(|object| object.get(key)).unwrap_or_else(|| panic!("missing {key}"))
}

fn text(value: &Value<'_>) -> String {
    value.as_raw_str().expect("string").decode().expect("utf-8").into_owned()
}

fn cases<'v, 'a>(group: &'v Value<'a>) -> &'v [Value<'a>] {
    match get(group, "cases") {
        Value::Array(items) => items,
        _ => panic!("cases is not a list"),
    }
}

#[test]
fn heading_diff_replays_every_recorded_10k_risk_comparison() {
    let group = pyjson::parse(golden!("heading_diff").as_bytes()).expect("golden json");
    let mut checked = 0;
    for case in cases(&group) {
        let id = text(get(case, "id"));
        let args = get(case, "args");
        let result = get(case, "result");
        let recorded = gunzip(&text(get(args, "queries")), RECORDINGS);
        let calls = pyjson::parse(&recorded).expect("recorded queries");
        let Value::Array(calls) = &calls else { panic!("recordings are not a list") };
        let pair: Vec<Filing> = ["latest", "prior"]
            .iter()
            .map(|side| get(result, side))
            .filter(|identity| !matches!(identity, Value::Null))
            .map(|identity| Filing::from_value(identity).expect("identity"))
            .collect();
        let chunk_sets = calls[calls.len() - pair.len()..]
            .iter()
            .map(|call| match get(call, "rows") {
                Value::Array(rows) => rows.iter().map(|row| Chunk::from_value(row).expect("chunk row")).collect(),
                _ => panic!("rows is not a list"),
            })
            .collect();
        let input = ChangesInput {
            ticker: text(get(args, "ticker")),
            form: "10-K".to_string(),
            item: "1A".to_string(),
            selected: !matches!(get(args, "accession"), Value::Null),
            synthetic: false,
            skipped: 0,
            max_chunks: diff::MAX_CHUNKS,
            max_headings: diff::MAX_HEADINGS,
            pair,
            chunk_sets,
        };
        let got = diff::changes_json(&input).unwrap_or_else(|error| panic!("{id}: {error}"));
        assert_eq!(got, canon::dumps(result).expect("dumps"), "{id}");
        checked += 1;
    }
    assert_eq!(checked, 4);
}

static ENGINE_INPUTS: &[(&str, &[u8])] = &[
    input!("heading_diff_scopes", "AAPL_latest_10-K_7.input.json.gz"),
    input!("heading_diff_scopes", "AAPL_0000320193-24-000123_10-K_7.input.json.gz"),
    input!("heading_diff_scopes", "F_latest_10-K_7.input.json.gz"),
    input!("heading_diff_scopes", "AAPL_latest_10-Q_1A.input.json.gz"),
    input!("heading_diff_scopes", "AAPL_0000320193-25-000008_10-Q_1A.input.json.gz"),
    input!("heading_diff_scopes", "COF_0000927628-25-000247_10-Q_1A.input.json.gz"),
    input!("heading_diff_scopes", "A_0001090872-25-000021_10-Q_1A.input.json.gz"),
    input!("heading_diff_scopes", "KO_latest_10-Q_1A.input.json.gz"),
    input!("heading_diff_scopes", "COF_0000927628-21-000309_10-Q_1A.input.json.gz"),
    input!("heading_diff_scopes", "F_latest_10-Q_1A.input.json.gz"),
];

#[test]
fn heading_diff_scopes_replays_every_mdna_and_quarterly_comparison() {
    let group = pyjson::parse(golden!("heading_diff_scopes").as_bytes()).expect("golden json");
    let mut reasons = Vec::new();
    for case in cases(&group) {
        let id = text(get(case, "id"));
        let args = get(case, "args");
        let result = get(case, "result");
        let body = gunzip(&text(get(args, "engine_input")), ENGINE_INPUTS);
        let got = diff::changes_from_json(&body).unwrap_or_else(|error| panic!("{id}: {error}"));
        assert_eq!(got, canon::dumps(result).expect("dumps"), "{id}");
        reasons.push(text(get(result, "reason")));
    }
    reasons.sort();
    reasons.dedup();
    assert_eq!(reasons, ["insufficient_filings", "missing_section", "no_headings", "ready"]);
}
