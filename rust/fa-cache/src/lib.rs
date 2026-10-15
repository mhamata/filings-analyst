//! Read-only audit of the local EDGAR cache (`<cache>/<sha256(url)>` bodies
//! with `<name>.meta.json` sidecars, see `fa/edgar_client.py`).
//!
//! - [`list_cache`] reads the directory once.
//! - [`read_entry`] opens an entry's files read-only and asks
//!   [`fa_ingest::cache::verify_listed_entry`] what `EdgarClient._read_cache`
//!   would do with them. Nothing is created, locked, renamed or written in the
//!   cache: no `.lock` file, no adoption sidecar, no quarantine rename.
//! - [`walk`] does that for every entry on several threads.
//! - [`write_manifest`] stores the result as SQLite (`fa-cache-manifest-v1`),
//!   always outside the cache.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

use fa_ingest::cache::{classify_url, is_entry_name, verify_listed_entry, EntryKind, FileState, Mtime, Verdict};

pub const MANIFEST_FORMAT: &str = "fa-cache-manifest-v1";
const SIDECAR_SUFFIX: &str = ".meta.json";
const LOCK_SUFFIX: &str = ".lock";

/// What one directory listing holds.
#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct Listing {
    /// Every entry key that has a body or a sidecar, sorted.
    pub names: Vec<String>,
    pub content_files: usize,
    pub sidecar_files: usize,
    pub lock_files: usize,
    /// Anything else (`*.corrupt-<uuid>`, `.tmp-` files, strays), by name.
    pub other_files: Vec<String>,
}

pub fn list_cache(cache: &Path) -> io::Result<Listing> {
    let mut listing = Listing::default();
    let mut names = BTreeSet::new();
    for item in fs::read_dir(cache)? {
        let name = item?.file_name().to_string_lossy().into_owned();
        if is_entry_name(&name) {
            listing.content_files += 1;
            names.insert(name);
        } else if let Some(base) = name.strip_suffix(SIDECAR_SUFFIX).filter(|base| is_entry_name(base)) {
            listing.sidecar_files += 1;
            names.insert(base.to_string());
        } else if name.strip_suffix(LOCK_SUFFIX).is_some_and(is_entry_name) {
            listing.lock_files += 1;
        } else {
            listing.other_files.push(name);
        }
    }
    listing.names = names.into_iter().collect();
    listing.other_files.sort();
    Ok(listing)
}

/// One audited entry.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Entry {
    pub key: String,
    pub verdict: Verdict,
    pub kind: EntryKind,
}

/// A file as `Path.exists()` then `read_bytes()` see it: a stat failure
/// (missing, dangling symlink, no permission on the directory) is absent; a
/// read failure of something that exists (a directory, no permission) is
/// unreadable.
fn read_file(path: &Path) -> (Option<io::Result<Vec<u8>>>, Option<Mtime>) {
    let Ok(metadata) = fs::metadata(path) else {
        return (None, None);
    };
    let mtime = metadata.modified().ok().map(|time| match time.duration_since(UNIX_EPOCH) {
        Ok(after) => Mtime { secs: after.as_secs() as i64, nanos: after.subsec_nanos() },
        Err(before) => {
            let before = before.duration();
            let (secs, nanos) = (before.as_secs() as i64, before.subsec_nanos());
            if nanos == 0 {
                Mtime { secs: -secs, nanos: 0 }
            } else {
                Mtime { secs: -secs - 1, nanos: 1_000_000_000 - nanos }
            }
        }
    });
    // fs::read opens with O_RDONLY: no lock, no write, no truncation.
    (Some(fs::read(path)), mtime)
}

fn state(file: &Option<io::Result<Vec<u8>>>) -> FileState<'_> {
    match file {
        None => FileState::Absent,
        Some(Err(_)) => FileState::Unreadable,
        Some(Ok(bytes)) => FileState::Bytes(bytes),
    }
}

/// `_read_cache(<cache>/<key>, url)` for a listed entry, read-only.
pub fn read_entry(cache: &Path, key: &str) -> Entry {
    let (content, mtime) = read_file(&cache.join(key));
    let (sidecar, _) = read_file(&cache.join(format!("{key}{SIDECAR_SUFFIX}")));
    let verdict = verify_listed_entry(key, state(&content), state(&sidecar), mtime);
    let kind = classify_url(verdict.url.as_deref());
    Entry { key: key.to_string(), verdict, kind }
}

/// [`read_entry`] for every name, on `jobs` threads; results keep the name order.
pub fn walk(cache: &Path, names: &[String], jobs: usize) -> Vec<Entry> {
    let next = AtomicUsize::new(0);
    let slots: Mutex<Vec<Option<Entry>>> = Mutex::new(vec![None; names.len()]);
    std::thread::scope(|scope| {
        for _ in 0..jobs.max(1) {
            scope.spawn(|| loop {
                let index = next.fetch_add(1, Ordering::Relaxed);
                let Some(name) = names.get(index) else { break };
                let entry = read_entry(cache, name);
                slots.lock().expect("walk results")[index] = Some(entry);
            });
        }
    });
    slots.into_inner().expect("walk results").into_iter().map(|entry| entry.expect("every entry walked")).collect()
}

/// Counts by decision code.
pub fn decision_counts(entries: &[Entry]) -> BTreeMap<&'static str, usize> {
    let mut counts = BTreeMap::new();
    for entry in entries {
        *counts.entry(entry.verdict.decision.code()).or_insert(0) += 1;
    }
    counts
}

/// Counts by quarantine reason code.
pub fn reason_counts(entries: &[Entry]) -> BTreeMap<&'static str, usize> {
    let mut counts = BTreeMap::new();
    for entry in entries {
        if let Some(reason) = entry.verdict.decision.reason() {
            *counts.entry(reason.code()).or_insert(0) += 1;
        }
    }
    counts
}

/// A JSON string literal.
pub fn json_str(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 2);
    out.push('"');
    for ch in text.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn json_opt(value: Option<&str>) -> String {
    value.map_or_else(|| "null".to_string(), json_str)
}

/// One JSONL line with the fields `scripts/fa_cache_parity.py compare` reads.
pub fn entry_json(entry: &Entry) -> String {
    let verdict = &entry.verdict;
    format!(
        "{{\"content_sha256\":{},\"decision\":{},\"fetched_at\":{},\"key\":{},\"kind\":{},\"python_exception\":{},\"reason\":{},\"size\":{},\"url\":{}}}",
        json_opt(verdict.content_sha256.as_deref()),
        json_str(verdict.decision.code()),
        json_opt(verdict.fetched_at.as_deref()),
        json_str(&entry.key),
        json_str(entry.kind.kind),
        json_opt(verdict.python_exception),
        json_opt(verdict.decision.reason().map(|reason| reason.code())),
        verdict.size.map_or_else(|| "null".to_string(), |size| size.to_string()),
        json_opt(verdict.url.as_deref()),
    )
}

/// Whether `path` would be inside `cache` (both resolved; `path` may not exist yet).
pub fn is_inside(cache: &Path, path: &Path) -> io::Result<bool> {
    let cache = fs::canonicalize(cache)?;
    let absolute = if path.is_absolute() { path.to_path_buf() } else { std::env::current_dir()?.join(path) };
    let parent = absolute.parent().map(Path::to_path_buf).unwrap_or_else(|| PathBuf::from("/"));
    let parent = fs::canonicalize(&parent)?;
    Ok(parent.starts_with(&cache))
}

/// Current UTC time as `datetime.isoformat()` text.
pub fn now_isoformat() -> String {
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    fa_ingest::cache::adopted_fetched_at(Mtime { secs: now.as_secs() as i64, nanos: now.subsec_micros() * 1000 })
        .unwrap_or_default()
}

pub const SCHEMA: &str = "
CREATE TABLE manifest (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
) WITHOUT ROWID;
-- One row per cache entry: every <sha256(url)> body and every sidecar's key.
CREATE TABLE entries (
    key                  TEXT PRIMARY KEY,   -- sha256(url), the cache file name
    url                  TEXT,               -- sidecar url; NULL without a readable sidecar
    kind                 TEXT NOT NULL,      -- body | index | submissions | companyfacts | tickers | search | other | unknown
    cik                  INTEGER,
    accession            TEXT,               -- dashed (0000950170-22-013113), Archives URLs only
    filename             TEXT,               -- file inside the filing folder, Archives URLs only
    content_sha256       TEXT,               -- sha256 of the body bytes as read
    size                 INTEGER,            -- body bytes
    fetched_at           TEXT,               -- sidecar fetched_at, or what adoption would write
    status               TEXT,               -- sidecar status as a number, when numeric
    content_type         TEXT,               -- sidecar validators.content_type
    has_sidecar          INTEGER NOT NULL,
    adopted_legacy_entry INTEGER NOT NULL,   -- sidecar written by _adopt_legacy_cache
    decision             TEXT NOT NULL,      -- accept | adopt | miss | quarantine | unsupported
    reason               TEXT,               -- quarantine reason code
    python_exception     TEXT                -- exception _read_cache would catch
) WITHOUT ROWID;
";

pub const INDEXES: &str = "
CREATE INDEX entries_by_accession ON entries (accession, filename) WHERE accession IS NOT NULL;
CREATE INDEX entries_by_cik ON entries (cik, kind) WHERE cik IS NOT NULL;
CREATE INDEX entries_by_decision ON entries (decision) WHERE decision <> 'accept';
";

/// Writes the manifest to `out` (replacing it) via a sibling temporary file.
pub fn write_manifest(out: &Path, entries: &[Entry], meta: &[(&str, String)]) -> Result<(), Box<dyn std::error::Error>> {
    let temporary = out.with_file_name(format!(
        ".{}.tmp-{}",
        out.file_name().map(|name| name.to_string_lossy().into_owned()).unwrap_or_default(),
        std::process::id()
    ));
    let _ = fs::remove_file(&temporary);
    let mut connection = rusqlite::Connection::open(&temporary)?;
    connection.execute_batch("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF; PRAGMA page_size = 4096;")?;
    connection.execute_batch(SCHEMA)?;
    let transaction = connection.transaction()?;
    {
        let mut insert = transaction.prepare(
            "INSERT INTO entries (key, url, kind, cik, accession, filename, content_sha256, size, fetched_at, status,
                                  content_type, has_sidecar, adopted_legacy_entry, decision, reason, python_exception)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16)",
        )?;
        for entry in entries {
            let verdict = &entry.verdict;
            insert.execute(rusqlite::params![
                entry.key,
                verdict.url,
                entry.kind.kind,
                entry.kind.cik,
                entry.kind.accession,
                entry.kind.filename,
                verdict.content_sha256,
                verdict.size.map(|size| size as i64),
                verdict.fetched_at,
                verdict.status,
                verdict.content_type,
                verdict.has_sidecar,
                verdict.adopted_legacy_entry,
                verdict.decision.code(),
                verdict.decision.reason().map(|reason| reason.code()),
                verdict.python_exception,
            ])?;
        }
        let mut put = transaction.prepare("INSERT INTO manifest (key, value) VALUES (?1, ?2)")?;
        for (key, value) in meta {
            put.execute(rusqlite::params![key, value])?;
        }
    }
    transaction.commit()?;
    connection.execute_batch(INDEXES)?;
    connection.execute_batch("ANALYZE; VACUUM;")?;
    drop(connection);
    fs::rename(&temporary, out)?;
    Ok(())
}
