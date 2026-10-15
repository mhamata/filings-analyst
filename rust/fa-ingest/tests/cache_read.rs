//! Replays `tests/golden/ingest/cache_read.json` (written by
//! `scripts/fa_cache_parity.py cases`): every case's decision, caught
//! exception family and `fetched_at` came from running
//! `EdgarClient._read_cache` itself on the case materialized in a scratch
//! directory. Embedded at compile time, so it runs unchanged under wasmtime.

use fa_ingest::cache::{verify_entry, verify_listed_entry, Decision, FileState, Mtime, Reason, Verdict};
use fa_ingest::canon::sha256_hex;
use fa_ingest::pyjson::{self, Value};

const FIXTURE: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/cache_read.json"));

fn text(value: Option<&Value<'_>>) -> Option<String> {
    value.and_then(Value::as_raw_str).and_then(|raw| raw.decode().ok()).map(|text| text.into_owned())
}

fn hex(text: &str) -> Vec<u8> {
    (0..text.len()).step_by(2).map(|index| u8::from_str_radix(&text[index..index + 2], 16).expect("hex")).collect()
}

/// A file's bytes, or None for absent / Some(None) for unreadable.
fn file(value: &Value<'_>) -> Option<Option<Vec<u8>>> {
    let object = value.as_object().expect("file object");
    match text(object.get("state")).as_deref() {
        Some("absent") => None,
        Some("unreadable") => Some(None),
        Some("bytes") => Some(Some(match text(object.get("text")) {
            Some(text) => text.into_bytes(),
            None => hex(&text(object.get("hex")).expect("hex or text")),
        })),
        other => panic!("unknown file state {other:?}"),
    }
}

fn state(file: &Option<Option<Vec<u8>>>) -> FileState<'_> {
    match file {
        None => FileState::Absent,
        Some(None) => FileState::Unreadable,
        Some(Some(bytes)) => FileState::Bytes(bytes),
    }
}

#[test]
fn rust_decisions_equal_python_read_cache_for_every_case() {
    let document = pyjson::parse(FIXTURE.as_bytes()).expect("fixture parses");
    let root = document.as_object().expect("object");
    assert_eq!(text(root.get("format")).as_deref(), Some("fa-cache-read-cases-v1"));
    let Some(Value::Array(cases)) = root.get("cases") else { panic!("cases") };
    assert!(cases.len() >= 80, "fixture shrank: {}", cases.len());
    let mut failures = Vec::new();
    let mut seen_reasons = std::collections::BTreeSet::new();
    for case in cases {
        let case = case.as_object().expect("case");
        let id = text(case.get("id")).expect("id");
        let url = text(case.get("url")).expect("url");
        let key = text(case.get("key")).expect("key");
        assert_eq!(sha256_hex(url.as_bytes()), key, "{id}: key is sha256(url)");
        let content = file(case.get("content").expect("content"));
        let sidecar = file(case.get("sidecar").expect("sidecar"));
        let mtime = match case.get("mtime_ns") {
            Some(Value::Int(ns)) => {
                let ns: i64 = ns.parse().expect("mtime");
                Some(Mtime { secs: ns.div_euclid(1_000_000_000), nanos: ns.rem_euclid(1_000_000_000) as u32 })
            }
            _ => None,
        };
        let expected = text(case.get("rust_expected")).expect("rust_expected");
        let python = case.get("python").and_then(Value::as_object).expect("python");
        let python_decision = text(python.get("decision")).expect("decision");
        let python_exception = text(python.get("python_exception"));
        let python_fetched_at = python.get("fetched_at").and_then(Value::as_raw_str).map(|raw| raw.decode().ok().map(|t| t.into_owned()));

        let known = verify_entry(&url, state(&content), state(&sidecar), mtime);
        let listed = verify_listed_entry(&key, state(&content), state(&sidecar), mtime);
        let check = |label: &str, verdict: &Verdict, failures: &mut Vec<String>| {
            if expected == "unsupported" {
                if verdict.decision != Decision::Unsupported {
                    failures.push(format!("{id} ({label}): expected Unsupported, got {:?}", verdict.decision));
                }
                return;
            }
            if verdict.decision.code() != python_decision {
                failures.push(format!("{id} ({label}): Rust {:?}, Python {python_decision}", verdict.decision));
            }
            if verdict.python_exception != python_exception.as_deref() {
                failures.push(format!("{id} ({label}): exception {:?}, Python {python_exception:?}", verdict.python_exception));
            }
            if let Some(reason) = Reason::from_code(&expected) {
                if verdict.decision.reason() != Some(reason) {
                    failures.push(format!("{id} ({label}): reason {:?}, labelled {expected}", verdict.decision));
                }
            }
            if verdict.decision.serves_content() {
                // A Python fetched_at holding a lone surrogate cannot be a Rust String.
                let expected_fetched_at = python_fetched_at.clone().flatten();
                if verdict.fetched_at != expected_fetched_at {
                    failures.push(format!("{id} ({label}): fetched_at {:?}, Python {expected_fetched_at:?}", verdict.fetched_at));
                }
            }
        };
        check("known url", &known, &mut failures);
        check("listed", &listed, &mut failures);
        if let Some(reason) = known.decision.reason() {
            seen_reasons.insert(reason.code());
        }
    }
    assert!(failures.is_empty(), "{} differences:\n{}", failures.len(), failures.join("\n"));
    // Every quarantine reason is exercised by at least one case.
    assert_eq!(seen_reasons.len(), Reason::ALL.len(), "reasons covered: {seen_reasons:?}");
}
