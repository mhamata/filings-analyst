//! Tier S replay of the ingest goldens for slices 5.6 and 5.7: `html_to_text`
//! and `fiscal_label` (tests/golden/ingest/*.json, written by
//! scripts/capture_ingest_golden.py from `fa.parse.html_to_text` and
//! `fa.ingest.fiscal_label_for`), plus synthetic edge cases with their Python
//! outputs (tests/data/html_edge_cases.json, written by
//! scripts/fa_ingest_html_parity.py `edge`).
//!
//! The 8 tier S SEC bodies are the committed gzip blobs, embedded at compile
//! time, so the same test runs on wasm32-wasip1 under wasmtime. Bodies are
//! decoded as `EdgarClient.document` does (UTF-8 with `errors="replace"`).

use std::io::Read;

use fa_ingest::canon::sha256_hex;
use fa_ingest::pyjson::{self, Value};
use fa_ingest::{html, label};

macro_rules! golden {
    ($group:literal) => {
        include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/", $group, ".json"))
    };
}

macro_rules! body {
    ($key:literal, $file:literal) => {
        ($key, include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/inputs/blobs/", $file)) as &[u8])
    };
}

/// The 8 tier S documents (key -> gzip body).
static BODIES: &[(&str, &[u8])] = &[
    body!("0001628280-24-041816_ex991.htm", "4573deaeb3aff57f97966c5f9592a6dc5954d3b2e310c54751e803c545f68a3d.gz"),
    body!("0001783879-22-000219_ex991606a_crfnx2022q3xfi.htm", "20f26884658acbaa4ecfa3678ee7a211c3fdc95cf7c5d9eb9f3c5dfe13fd219c.gz"),
    body!("0001193125-26-380542_gold-ex99_1.htm", "c46f79e5b3b63314802a90838dab1f722aff1c893b3e01ca2cc67bc71fe603fd.gz"),
    body!("0000320193-26-000006_aapl-20251227.htm", "7e7d3a9ca6fca897f0c4e11ac9152c25652d1fc250c06ba0a11ed3ec23bdd348.gz"),
    body!("0001628280-25-047240_meta-20250930.htm", "02a646935a9f37556aa395fd9de64cd57fa56847c48049003790d5d81c3c9697.gz"),
    body!("0000723125-25-000028_mu-20250828.htm", "7d1e7056aefc48a38de696e9568385e22553bd4fbff2233252ba92b744ddcb0e.gz"),
    body!("0000037996-26-000015_f-20251231.htm", "9598444bab4b2aa98b980b1251e9a764266d19d06aad27ff1bf883b2db45914e.gz"),
    body!("0000886982-24-000012_gs-20231231.htm", "5d608a1e64ce4ce9a4051de85327ec7efa74b05eda4d812b27f4126184e7c40f.gz"),
];

fn document(key: &str) -> String {
    let (_, gz) = BODIES.iter().find(|(known, _)| *known == key).unwrap_or_else(|| panic!("no body for {key}"));
    let mut raw = Vec::new();
    flate2::read::GzDecoder::new(*gz).read_to_end(&mut raw).expect("gzip body");
    String::from_utf8_lossy(&raw).into_owned()
}

fn get<'v, 'a>(value: &'v Value<'a>, key: &str) -> &'v Value<'a> {
    value.as_object().and_then(|object| object.get(key)).unwrap_or_else(|| panic!("missing key {key}"))
}

fn opt<'v, 'a>(value: &'v Value<'a>, key: &str) -> Option<&'v Value<'a>> {
    value.as_object().and_then(|object| object.get(key))
}

fn text(value: &Value<'_>) -> String {
    value.as_raw_str().expect("string").decode().expect("decodes").into_owned()
}

fn text_or_none(value: &Value<'_>) -> Option<String> {
    match value {
        Value::Null => None,
        other => Some(text(other)),
    }
}

fn int(value: &Value<'_>) -> i64 {
    match value {
        Value::Int(literal) => literal.parse().expect("i64"),
        other => panic!("not an int: {other:?}"),
    }
}

fn items<'v, 'a>(value: &'v Value<'a>) -> &'v [Value<'a>] {
    match value {
        Value::Array(items) => items,
        other => panic!("not an array: {other:?}"),
    }
}

fn cases<'v, 'a>(golden: &'v Value<'a>, group: &str) -> &'v [Value<'a>] {
    assert_eq!(text(get(golden, "schema")), "fa-ingest-golden-v1");
    assert_eq!(text(get(golden, "group")), group);
    items(get(golden, "cases"))
}

#[test]
fn html_to_text_matches_python_goldens() {
    let golden = pyjson::parse(golden!("html_to_text").as_bytes()).expect("golden JSON");
    let all = cases(&golden, "html_to_text");
    assert_eq!(all.len(), 8);
    for case in all {
        let id = text(get(case, "id"));
        assert!(matches!(get(case, "error"), Value::Null), "{id}: golden recorded an error");
        let key = text(get(get(case, "args"), "document"));
        let result = get(case, "result");
        let out = html::html_to_text(&document(&key));
        if let Some(full) = opt(result, "text") {
            assert_eq!(out, text(full), "{id}: text");
        }
        assert_eq!(out.chars().count() as i64, int(get(result, "chars")), "{id}: chars");
        assert_eq!(out.len() as i64, int(get(result, "utf8_bytes")), "{id}: utf8_bytes");
        assert_eq!(out.matches('\n').count() as i64 + 1, int(get(result, "lines")), "{id}: lines");
        assert_eq!(sha256_hex(out.as_bytes()), text(get(result, "sha256")), "{id}: sha256");
    }
}

#[test]
fn fiscal_label_matches_python_goldens() {
    let golden = pyjson::parse(golden!("fiscal_label").as_bytes()).expect("golden JSON");
    let all = cases(&golden, "fiscal_label");
    assert_eq!(all.len(), 13);
    let mut labelled = 0;
    for case in all {
        let id = text(get(case, "id"));
        assert!(matches!(get(case, "error"), Value::Null), "{id}: golden recorded an error");
        let args = get(case, "args");
        let html_source = document(&text(get(args, "document")));
        let report_date = text_or_none(get(args, "report_date"));
        let out = label::fiscal_label_for(
            &text(get(args, "form")),
            report_date.as_deref(),
            Some(&html_source),
            Some(int(get(args, "cik"))),
        );
        let want = text_or_none(get(case, "result"));
        labelled += usize::from(want.is_some());
        assert_eq!(out, want, "{id}");
    }
    assert_eq!(labelled, 4, "Q1 FY2026, Q3 FY2025, FY2025 and the string report date");
}

#[test]
fn fiscal_label_preconditions_follow_python() {
    let html_source = document("0000320193-26-000006_aapl-20251227.htm");
    let call = |form: &str, report: Option<&str>, cik: Option<i64>| label::fiscal_label_for(form, report, Some(&html_source), cik);
    assert_eq!(call("10-Q", Some("2025-12-27"), Some(320193)).as_deref(), Some("Q1 FY2026"));
    assert_eq!(call("10-Q", None, Some(320193)), None); // str(None) is not a date
    assert_eq!(call("10-Q", Some("2025-12-27T00:00:00"), Some(320193)), None);
    assert_eq!(call("10-Q", Some("2025-12-27"), None), None);
    assert_eq!(call("10-Q", Some("2025-12-27"), Some(0)), None);
    assert_eq!(call("10-Q", Some("2025-12-27"), Some(10_000_000_000)), None);
    assert_eq!(call("10-K/A", Some("2025-12-27"), Some(320193)), None);
    assert_eq!(label::fiscal_label_for("10-Q", Some("2025-12-27"), Some(""), Some(320193)), None);
    assert_eq!(label::fiscal_label_for("10-Q", Some("2025-12-27"), None, Some(320193)), None);
}

#[test]
fn synthetic_edge_cases_match_python() {
    let fixture = include_str!("data/html_edge_cases.json");
    let data = pyjson::parse(fixture.as_bytes()).expect("fixture JSON");
    let mut failures = Vec::new();
    for case in items(get(&data, "html_to_text")) {
        let source = text(get(case, "html"));
        let want = text(get(case, "text"));
        let out = html::html_to_text(&source);
        if out != want {
            failures.push(format!("html_to_text({source:?})\n  python {want:?}\n  rust   {out:?}"));
        }
    }
    for case in items(get(&data, "fiscal_label")) {
        let source = text(get(case, "html"));
        let want = text_or_none(get(case, "label"));
        let out = label::fiscal_label_for(
            &text(get(case, "form")),
            Some(&text(get(case, "report_date"))),
            Some(&source),
            Some(int(get(case, "cik"))),
        );
        if out != want {
            let tail: String = source.chars().rev().take(300).collect::<Vec<_>>().into_iter().rev().collect();
            failures.push(format!("fiscal_label(...{tail:?})\n  python {want:?}\n  rust   {out:?}"));
        }
    }
    assert!(failures.is_empty(), "{} edge cases differ:\n{}", failures.len(), failures.join("\n"));
}
