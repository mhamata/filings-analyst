//! fa-cache over temporary caches: the file-system mapping against Python's
//! decisions (the committed `cache_read.json` cases), and the CLI's manifest,
//! lookup and read-only guarantees.

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use fa_cache::read_entry;
use fa_ingest::canon::sha256_hex;
use fa_ingest::pyjson::{self, Value};

const FIXTURE: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/cache_read.json"));

/// A scratch directory removed on drop.
struct TempDir(PathBuf);

impl TempDir {
    fn new(label: &str) -> TempDir {
        static COUNTER: AtomicUsize = AtomicUsize::new(0);
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().subsec_nanos();
        let path = std::env::temp_dir().join(format!(
            "fa-cache-test-{label}-{}-{}-{nanos}",
            std::process::id(),
            COUNTER.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir_all(&path).unwrap();
        TempDir(path)
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn text(value: Option<&Value<'_>>) -> Option<String> {
    value.and_then(Value::as_raw_str).and_then(|raw| raw.decode().ok()).map(|text| text.into_owned())
}

fn hex(text: &str) -> Vec<u8> {
    (0..text.len()).step_by(2).map(|index| u8::from_str_radix(&text[index..index + 2], 16).unwrap()).collect()
}

/// Writes one fixture file: absent, a directory (unreadable), or bytes.
fn materialize(path: &Path, value: &Value<'_>) {
    let object = value.as_object().unwrap();
    match text(object.get("state")).as_deref() {
        Some("absent") => {}
        Some("unreadable") => fs::create_dir(path).unwrap(),
        Some("bytes") => {
            let bytes = match text(object.get("text")) {
                Some(text) => text.into_bytes(),
                None => hex(&text(object.get("hex")).unwrap()),
            };
            fs::write(path, bytes).unwrap();
        }
        other => panic!("unknown state {other:?}"),
    }
}

#[test]
fn fixture_cases_decide_like_python_through_the_file_system() {
    let document = pyjson::parse(FIXTURE.as_bytes()).unwrap();
    let Some(Value::Array(cases)) = document.as_object().unwrap().get("cases") else { panic!() };
    let mut failures = Vec::new();
    for case in cases {
        let case = case.as_object().unwrap();
        let id = text(case.get("id")).unwrap();
        let key = text(case.get("key")).unwrap();
        let scratch = TempDir::new("case");
        let body = scratch.0.join(&key);
        materialize(&body, case.get("content").unwrap());
        materialize(&scratch.0.join(format!("{key}.meta.json")), case.get("sidecar").unwrap());
        if let Some(Value::Int(ns)) = case.get("mtime_ns") {
            let ns: u64 = ns.parse().unwrap();
            let time = UNIX_EPOCH + Duration::new(ns / 1_000_000_000, (ns % 1_000_000_000) as u32);
            fs::File::options().write(true).open(&body).unwrap().set_modified(time).unwrap();
        }
        let entry = read_entry(&scratch.0, &key);
        let python = case.get("python").and_then(Value::as_object).unwrap();
        let expected = text(case.get("rust_expected")).unwrap();
        let decision = entry.verdict.decision.code();
        if expected == "unsupported" {
            if decision != "unsupported" {
                failures.push(format!("{id}: {decision}, expected unsupported"));
            }
            continue;
        }
        if decision != text(python.get("decision")).unwrap() {
            failures.push(format!("{id}: {decision}, Python {:?}", text(python.get("decision"))));
        }
        if entry.verdict.python_exception.map(str::to_string) != text(python.get("python_exception")) {
            failures.push(format!("{id}: exception {:?}", entry.verdict.python_exception));
        }
        if entry.verdict.decision.serves_content() && entry.verdict.fetched_at != text(python.get("fetched_at")) {
            failures.push(format!("{id}: fetched_at {:?} vs {:?}", entry.verdict.fetched_at, text(python.get("fetched_at"))));
        }
    }
    assert!(failures.is_empty(), "{}", failures.join("\n"));
}

/// Names, sizes, modification times and content hashes of a directory.
fn snapshot(dir: &Path) -> BTreeMap<String, (u64, SystemTime, String)> {
    fs::read_dir(dir)
        .unwrap()
        .map(|item| {
            let item = item.unwrap();
            let metadata = item.metadata().unwrap();
            let digest = if metadata.is_file() { sha256_hex(&fs::read(item.path()).unwrap()) } else { "dir".to_string() };
            (item.file_name().to_string_lossy().into_owned(), (metadata.len(), metadata.modified().unwrap(), digest))
        })
        .collect()
}

fn put(cache: &Path, url: &str, body: &[u8], sidecar: Option<&str>) -> String {
    let key = sha256_hex(url.as_bytes());
    fs::write(cache.join(&key), body).unwrap();
    if let Some(sidecar) = sidecar {
        fs::write(cache.join(format!("{key}.meta.json")), sidecar).unwrap();
    }
    key
}

fn meta(url: &str, body: &[u8]) -> String {
    format!(
        r#"{{"fetched_at":"2026-09-01T12:00:00.000001+00:00","sha256":"{}","status":200,"url":"{url}","validators":{{"content_type":"text/html"}}}}"#,
        sha256_hex(body)
    )
}

const INDEX: &str = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/index.json";
const DOC: &str = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm";
const FACTS: &str = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json";
const PAGE: &str = "https://data.sec.gov/submissions/CIK0000320193-submissions-001.json";

fn small_cache(dir: &Path) -> BTreeMap<&'static str, String> {
    let mut keys = BTreeMap::new();
    keys.insert("index", put(dir, INDEX, b"{\"directory\":{}}", Some(&meta(INDEX, b"{\"directory\":{}}"))));
    keys.insert("doc", put(dir, DOC, b"<html>10-K</html>", Some(&meta(DOC, b"<html>10-K</html>"))));
    keys.insert("facts", put(dir, FACTS, b"{\"facts\":{}}", Some(&meta(FACTS, b"{\"facts\":{}}"))));
    keys.insert("page", put(dir, PAGE, b"{}", Some(&meta(PAGE, b"{}"))));
    let truncated_url = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/ex99.htm";
    keys.insert("truncated_body", put(dir, truncated_url, b"<html>cut", Some(&meta(truncated_url, b"<html>cut short</html>"))));
    let half_url = "https://www.sec.gov/Archives/edgar/data/1/000000000124000001/index.json";
    let half = meta(half_url, b"{}");
    keys.insert("truncated_sidecar", put(dir, half_url, b"{}", Some(&half[..half.len() / 2])));
    let renamed = sha256_hex(b"https://example.invalid/renamed");
    fs::write(dir.join(&renamed), b"{}").unwrap();
    fs::write(dir.join(format!("{renamed}.meta.json")), meta(INDEX, b"{}")).unwrap();
    keys.insert("renamed", renamed);
    keys.insert("legacy", put(dir, "https://efts.sec.gov/LATEST/search-index?q=x", b"{\"took\":1}", None));
    let orphan = sha256_hex(b"https://example.invalid/orphan-sidecar");
    fs::write(dir.join(format!("{orphan}.meta.json")), "{}").unwrap();
    keys.insert("orphan_sidecar", orphan);
    fs::write(dir.join(format!("{}.lock", keys["index"])), b"").unwrap();
    fs::write(dir.join("stray.corrupt-0123"), b"x").unwrap();
    keys
}

fn binary() -> Command {
    Command::new(env!("CARGO_BIN_EXE_fa-cache"))
}

#[test]
fn manifest_has_one_row_per_entry_with_python_decisions_and_leaves_the_cache_untouched() {
    let cache = TempDir::new("cache");
    let out = TempDir::new("out");
    let keys = small_cache(&cache.0);
    let before = snapshot(&cache.0);
    let manifest = out.0.join("manifest.sqlite");
    let jsonl = out.0.join("entries.jsonl");
    let run = binary()
        .args(["manifest", "--cache"])
        .arg(&cache.0)
        .arg("--out")
        .arg(&manifest)
        .arg("--jsonl")
        .arg(&jsonl)
        .args(["--jobs", "3"])
        .output()
        .unwrap();
    assert!(run.status.success(), "{}", String::from_utf8_lossy(&run.stderr));
    assert_eq!(snapshot(&cache.0), before, "the cache directory changed");

    let connection = rusqlite::Connection::open(&manifest).unwrap();
    let format: String = connection.query_row("SELECT value FROM manifest WHERE key = 'format'", [], |row| row.get(0)).unwrap();
    assert_eq!(format, "fa-cache-manifest-v1");
    let rows: i64 = connection.query_row("SELECT count(*) FROM entries", [], |row| row.get(0)).unwrap();
    assert_eq!(rows, 9, "one row per body or sidecar key; lock and stray files are not entries");
    let decision = |key: &str| -> (String, Option<String>, String) {
        connection
            .query_row("SELECT decision, reason, kind FROM entries WHERE key = ?1", [key], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))
            .unwrap()
    };
    assert_eq!(decision(&keys["index"]), ("accept".into(), None, "index".into()));
    assert_eq!(decision(&keys["doc"]), ("accept".into(), None, "body".into()));
    assert_eq!(decision(&keys["facts"]), ("accept".into(), None, "companyfacts".into()));
    assert_eq!(decision(&keys["page"]), ("accept".into(), None, "submissions".into()));
    assert_eq!(decision(&keys["truncated_body"]), ("quarantine".into(), Some("sha256_mismatch".into()), "body".into()));
    assert_eq!(decision(&keys["truncated_sidecar"]), ("quarantine".into(), Some("metadata_not_json".into()), "unknown".into()));
    assert_eq!(decision(&keys["renamed"]), ("quarantine".into(), Some("url_mismatch".into()), "index".into()));
    assert_eq!(decision(&keys["legacy"]), ("adopt".into(), None, "unknown".into()));
    assert_eq!(decision(&keys["orphan_sidecar"]), ("miss".into(), None, "unknown".into()));

    let (accession, filename, cik): (String, String, i64) = connection
        .query_row("SELECT accession, filename, cik FROM entries WHERE key = ?1", [&keys["doc"]], |row| {
            Ok((row.get(0)?, row.get(1)?, row.get(2)?))
        })
        .unwrap();
    assert_eq!((accession.as_str(), filename.as_str(), cik), ("0000320193-24-000123", "aapl-20240928.htm", 320_193));

    let plan = |sql: &str| -> String {
        let mut statement = connection.prepare(&format!("EXPLAIN QUERY PLAN {sql}")).unwrap();
        let details: Vec<String> = statement.query_map([], |row| row.get::<_, String>(3)).unwrap().map(Result::unwrap).collect();
        details.join(" | ")
    };
    assert!(plan("SELECT * FROM entries WHERE accession = '0000320193-24-000123'").contains("entries_by_accession"));
    assert!(plan("SELECT * FROM entries WHERE cik = 320193").contains("entries_by_cik"));

    let lines = fs::read_to_string(&jsonl).unwrap();
    assert_eq!(lines.lines().count(), 9);
    assert!(lines.contains("\"reason\":\"sha256_mismatch\""));

    let lookup = binary().args(["lookup", "--manifest"]).arg(&manifest).args(["--accession", "0000320193-24-000123"]).output().unwrap();
    assert!(lookup.status.success());
    let found = String::from_utf8(lookup.stdout).unwrap();
    assert_eq!(found.lines().count(), 4, "index, document, ex99 and the renamed pair's index URL: {found}");
}

#[test]
fn outputs_inside_the_cache_are_refused_and_nothing_is_written() {
    let cache = TempDir::new("cache");
    small_cache(&cache.0);
    let before = snapshot(&cache.0);
    for command in ["manifest", "verify"] {
        let run = binary().arg(command).arg("--cache").arg(&cache.0).arg("--out").arg(cache.0.join("manifest.sqlite")).output().unwrap();
        assert!(!run.status.success(), "{command} wrote inside the cache");
        assert!(String::from_utf8_lossy(&run.stderr).contains("refusing"));
    }
    assert_eq!(snapshot(&cache.0), before);
}
