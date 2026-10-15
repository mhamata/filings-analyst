//! `fa-cache`: read-only audit of the local EDGAR cache.
//!
//! ```text
//! fa-cache verify   --cache DIR [--out FILE.jsonl] [--jobs N]
//! fa-cache manifest --cache DIR --out FILE.sqlite [--jsonl FILE.jsonl] [--jobs N]
//! fa-cache lookup   --manifest FILE.sqlite (--accession A | --cik N | --key K)
//! ```
//!
//! `verify` prints `EdgarClient._read_cache`'s decision for every entry as
//! JSONL; `manifest` stores the same walk as SQLite (`fa-cache-manifest-v1`).
//! Cache files are only opened for reading, and outputs inside the cache are
//! refused.

use std::collections::HashMap;
use std::fs;
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::Instant;

use fa_cache::{
    decision_counts, entry_json, is_inside, json_str, list_cache, now_isoformat, reason_counts, walk, write_manifest,
    Entry, Listing, MANIFEST_FORMAT,
};

struct Args {
    command: String,
    options: HashMap<String, String>,
}

impl Args {
    fn parse() -> Result<Args, String> {
        let mut raw = std::env::args().skip(1);
        let command = raw.next().ok_or("usage: fa-cache verify|manifest|lookup --cache DIR ...")?;
        let mut options = HashMap::new();
        while let Some(flag) = raw.next() {
            let name = flag.strip_prefix("--").ok_or_else(|| format!("unexpected argument {flag}"))?;
            let value = raw.next().ok_or_else(|| format!("--{name} needs a value"))?;
            options.insert(name.to_string(), value);
        }
        Ok(Args { command, options })
    }

    fn get(&self, name: &str) -> Option<&str> {
        self.options.get(name).map(String::as_str)
    }

    fn path(&self, name: &str) -> Result<PathBuf, String> {
        self.get(name).map(PathBuf::from).ok_or_else(|| format!("--{name} is required"))
    }

    fn jobs(&self) -> Result<usize, String> {
        match self.get("jobs") {
            Some(text) => text.parse().map_err(|_| format!("--jobs {text} is not a number")),
            None => Ok(std::thread::available_parallelism().map_or(4, |n| n.get()).min(8)),
        }
    }
}

/// Refuses any output path inside the cache directory.
fn output_outside(cache: &Path, out: &Path) -> Result<(), String> {
    match is_inside(cache, out) {
        Ok(false) => Ok(()),
        Ok(true) => Err(format!("refusing to write {} inside the read-only cache {}", out.display(), cache.display())),
        Err(error) => Err(format!("{}: {error}", out.display())),
    }
}

fn counts_json<K: AsRef<str>>(counts: impl IntoIterator<Item = (K, usize)>) -> String {
    let body: Vec<String> = counts.into_iter().map(|(key, count)| format!("{}:{count}", json_str(key.as_ref()))).collect();
    format!("{{{}}}", body.join(","))
}

fn kind_counts(entries: &[Entry]) -> std::collections::BTreeMap<&'static str, usize> {
    let mut counts = std::collections::BTreeMap::new();
    for entry in entries {
        *counts.entry(entry.kind.kind).or_insert(0) += 1;
    }
    counts
}

struct Walked {
    listing: Listing,
    entries: Vec<Entry>,
    seconds: f64,
    jobs: usize,
}

fn run_walk(args: &Args) -> Result<Walked, String> {
    let cache = args.path("cache")?;
    let jobs = args.jobs()?;
    let started = Instant::now();
    let listing = list_cache(&cache).map_err(|error| format!("{}: {error}", cache.display()))?;
    let entries = walk(&cache, &listing.names, jobs);
    Ok(Walked { listing, entries, seconds: started.elapsed().as_secs_f64(), jobs })
}

fn summary(walked: &Walked, extra: &[(&str, String)]) -> String {
    let bytes: u64 = walked.entries.iter().filter_map(|entry| entry.verdict.size).sum();
    let mut fields = vec![
        ("entries", walked.entries.len().to_string()),
        ("decisions", counts_json(decision_counts(&walked.entries))),
        ("reasons", counts_json(reason_counts(&walked.entries))),
        ("kinds", counts_json(kind_counts(&walked.entries))),
        ("content_files", walked.listing.content_files.to_string()),
        ("sidecar_files", walked.listing.sidecar_files.to_string()),
        ("lock_files", walked.listing.lock_files.to_string()),
        ("other_files", walked.listing.other_files.len().to_string()),
        ("body_bytes_read", bytes.to_string()),
        ("walk_seconds", format!("{:.3}", walked.seconds)),
        ("jobs", walked.jobs.to_string()),
    ];
    fields.extend(extra.iter().map(|(key, value)| (*key, value.clone())));
    let body: Vec<String> = fields.iter().map(|(key, value)| format!("{}:{value}", json_str(key))).collect();
    format!("{{{}}}", body.join(","))
}

fn write_jsonl(path: &Path, entries: &[Entry]) -> Result<(), String> {
    let file = fs::File::create(path).map_err(|error| format!("{}: {error}", path.display()))?;
    let mut out = BufWriter::new(file);
    for entry in entries {
        writeln!(out, "{}", entry_json(entry)).map_err(|error| error.to_string())?;
    }
    out.flush().map_err(|error| error.to_string())
}

fn run_verify(args: &Args) -> Result<(), String> {
    let cache = args.path("cache")?;
    if let Some(out) = args.get("out") {
        output_outside(&cache, Path::new(out))?;
    }
    let walked = run_walk(args)?;
    match args.get("out") {
        Some(out) => write_jsonl(Path::new(out), &walked.entries)?,
        None => {
            let stdout = std::io::stdout();
            let mut lock = stdout.lock();
            for entry in &walked.entries {
                writeln!(lock, "{}", entry_json(entry)).map_err(|error| error.to_string())?;
            }
        }
    }
    eprintln!("{}", summary(&walked, &[]));
    Ok(())
}

fn run_manifest(args: &Args) -> Result<(), String> {
    let cache = args.path("cache")?;
    let out = args.path("out")?;
    output_outside(&cache, &out)?;
    if let Some(jsonl) = args.get("jsonl") {
        output_outside(&cache, Path::new(jsonl))?;
    }
    let walked = run_walk(args)?;
    let started = Instant::now();
    let canonical = fs::canonicalize(&cache).map_err(|error| error.to_string())?;
    let meta = vec![
        ("format", MANIFEST_FORMAT.to_string()),
        ("tool", format!("fa-cache {}", env!("CARGO_PKG_VERSION"))),
        ("built_at", now_isoformat()),
        ("cache_dir", canonical.display().to_string()),
        ("rows", walked.entries.len().to_string()),
        ("content_files", walked.listing.content_files.to_string()),
        ("sidecar_files", walked.listing.sidecar_files.to_string()),
        ("lock_files", walked.listing.lock_files.to_string()),
        ("other_files", walked.listing.other_files.len().to_string()),
        ("decisions", counts_json(decision_counts(&walked.entries))),
        ("reasons", counts_json(reason_counts(&walked.entries))),
        ("walk_seconds", format!("{:.3}", walked.seconds)),
        ("decided_like", "fa/edgar_client.py EdgarClient._read_cache (fa_ingest::cache::verify_listed_entry)".to_string()),
    ];
    write_manifest(&out, &walked.entries, &meta).map_err(|error| format!("{}: {error}", out.display()))?;
    let write_seconds = started.elapsed().as_secs_f64();
    if let Some(jsonl) = args.get("jsonl") {
        write_jsonl(Path::new(jsonl), &walked.entries)?;
    }
    let size = fs::metadata(&out).map(|metadata| metadata.len()).unwrap_or(0);
    println!(
        "{}",
        summary(&walked, &[("write_seconds", format!("{write_seconds:.3}")), ("manifest_bytes", size.to_string())])
    );
    Ok(())
}

fn run_lookup(args: &Args) -> Result<(), String> {
    let manifest = args.path("manifest")?;
    let connection = rusqlite::Connection::open_with_flags(&manifest, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)
        .map_err(|error| format!("{}: {error}", manifest.display()))?;
    let (sql, value) = if let Some(accession) = args.get("accession") {
        ("SELECT key, url, kind, cik, accession, filename, size, decision FROM entries WHERE accession = ?1 ORDER BY filename", accession.to_string())
    } else if let Some(cik) = args.get("cik") {
        ("SELECT key, url, kind, cik, accession, filename, size, decision FROM entries WHERE cik = ?1 ORDER BY kind, accession, filename", cik.to_string())
    } else if let Some(key) = args.get("key") {
        ("SELECT key, url, kind, cik, accession, filename, size, decision FROM entries WHERE key = ?1", key.to_string())
    } else {
        return Err("lookup needs --accession, --cik or --key".to_string());
    };
    let mut statement = connection.prepare(sql).map_err(|error| error.to_string())?;
    let parameter: rusqlite::types::Value = match args.get("cik") {
        Some(cik) if args.get("accession").is_none() => {
            rusqlite::types::Value::Integer(cik.parse().map_err(|_| format!("--cik {cik} is not a number"))?)
        }
        _ => rusqlite::types::Value::Text(value),
    };
    let rows = statement
        .query_map([parameter], |row| {
            let text = |index: usize| -> rusqlite::Result<String> {
                Ok(row.get::<_, Option<String>>(index)?.map_or_else(|| "null".to_string(), |text| json_str(&text)))
            };
            let number = |index: usize| -> rusqlite::Result<String> {
                Ok(row.get::<_, Option<i64>>(index)?.map_or_else(|| "null".to_string(), |number| number.to_string()))
            };
            Ok(format!(
                "{{\"key\":{},\"url\":{},\"kind\":{},\"cik\":{},\"accession\":{},\"filename\":{},\"size\":{},\"decision\":{}}}",
                text(0)?,
                text(1)?,
                text(2)?,
                number(3)?,
                text(4)?,
                text(5)?,
                number(6)?,
                text(7)?
            ))
        })
        .map_err(|error| error.to_string())?;
    for row in rows {
        println!("{}", row.map_err(|error| error.to_string())?);
    }
    Ok(())
}

fn main() -> ExitCode {
    let result = Args::parse().and_then(|args| match args.command.as_str() {
        "verify" => run_verify(&args),
        "manifest" => run_manifest(&args),
        "lookup" => run_lookup(&args),
        other => Err(format!("unknown command {other}; expected verify, manifest or lookup")),
    });
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("fa-cache: {message}");
            ExitCode::FAILURE
        }
    }
}
