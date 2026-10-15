//! `fa-ingest-cli`: runs fa-ingest over the read-only EDGAR cache.
//!
//! The cache is only read: bodies at `<cache>/<sha256(url)>` and sidecars at
//! `<sha256(url)>.meta.json`, verified like `read_cache` in
//! scripts/capture_ingest_golden.py (url, status 200, sha256, fetched_at).
//! No lock file is created, nothing is quarantined, nothing is fetched.
//!
//! ```text
//! fa-ingest-cli facts       --cache DIR --urls FILE [--out FILE.jsonl]
//! fa-ingest-cli submissions --cache DIR --urls FILE [--out FILE.jsonl]
//! fa-ingest-cli press       --cache DIR --urls FILE [--out FILE.jsonl]
//! fa-ingest-cli rows        --cache DIR --url URL [--out FILE.jsonl]   (written fact rows)
//! fa-ingest-cli tier-m      --cache DIR --manifest tests/golden/ingest/manifest-tier-m.json
//! fa-ingest-cli fuzz        --kind datetime|exhibit|facts|float --input FILE.jsonl
//! ```
//! Batch modes write one JSON line per input in the golden canonical form
//! (the tier M manifest's result shapes) and print stage timings to stderr.
//! The timed stage covers the fa-ingest call only (bytes already in memory).

use std::collections::HashMap;
use std::fs;
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::{Duration, Instant};

use fa_ingest::canon::{self, sha256_hex};
use fa_ingest::facts::{first_occurrence_rows, flatten_companyfacts_counted, golden_result};
use fa_ingest::isodate::parse_acceptance_text;
use fa_ingest::pyjson::{self, PyKey, Value};
use fa_ingest::submissions::{filings_json, registered_json, submission_page_names, submissions_to_filings};
use fa_ingest::{pick_press_release, INGEST_FORMS};

const SEC_DATA: &str = "https://data.sec.gov";

struct Args {
    command: String,
    options: HashMap<String, String>,
}

fn parse_args() -> Result<Args, String> {
    let mut raw = std::env::args().skip(1);
    let command = raw.next().ok_or("missing command (facts, submissions, press, tier-m, fuzz)")?;
    let mut options = HashMap::new();
    while let Some(flag) = raw.next() {
        let name = flag.strip_prefix("--").ok_or_else(|| format!("unexpected argument {flag}"))?;
        let value = raw.next().ok_or_else(|| format!("--{name} needs a value"))?;
        options.insert(name.to_string(), value);
    }
    Ok(Args { command, options })
}

impl Args {
    fn path(&self, name: &str) -> Result<PathBuf, String> {
        self.options.get(name).map(PathBuf::from).ok_or_else(|| format!("--{name} is required"))
    }
}

/// One cached body, verified like the golden script's `read_cache`.
fn read_cache(cache: &Path, url: &str) -> Result<Vec<u8>, String> {
    let name = sha256_hex(url.as_bytes());
    let body = fs::read(cache.join(&name)).map_err(|error| format!("not in the EDGAR cache: {url} ({error})"))?;
    let sidecar = cache.join(format!("{name}.meta.json"));
    if sidecar.is_file() {
        let text = fs::read(&sidecar).map_err(|error| format!("{}: {error}", sidecar.display()))?;
        let metadata = pyjson::parse(&text).map_err(|error| format!("{}: {error}", sidecar.display()))?;
        let ok = metadata.as_object().is_some_and(|object| {
            let text_is = |key: &str, expected: &str| {
                matches!(object.get(key), Some(Value::Str(raw)) if raw.eq_str(expected))
            };
            text_is("url", url)
                && object.get("status").is_some_and(|status| {
                    matches!(PyKey::of(status), Ok(PyKey::Integer(ref digits)) if digits == "200")
                })
                && text_is("sha256", &sha256_hex(&body))
                && matches!(object.get("fetched_at"), Some(Value::Str(_)))
        });
        if !ok {
            return Err(format!("cache entry fails EdgarClient verification: {url}"));
        }
    }
    Ok(body)
}

fn read_lines(path: &Path) -> Result<Vec<String>, String> {
    let text = fs::read_to_string(path).map_err(|error| format!("{}: {error}", path.display()))?;
    Ok(text.lines().map(str::trim).filter(|line| !line.is_empty()).map(str::to_string).collect())
}

/// `CIK##########` in a data.sec.gov URL.
fn cik_of(url: &str) -> Result<i64, String> {
    let start = url.rfind("CIK").ok_or_else(|| format!("no CIK in {url}"))? + 3;
    url[start..start + 10].parse().map_err(|_| format!("bad CIK in {url}"))
}

fn output(args: &Args) -> Result<Box<dyn Write>, String> {
    Ok(match args.options.get("out") {
        Some(path) => Box::new(BufWriter::new(fs::File::create(path).map_err(|error| format!("{path}: {error}"))?)),
        None => Box::new(BufWriter::new(std::io::stdout())),
    })
}

fn json_str(text: &str) -> String {
    let mut out = String::new();
    canon::write_str(&mut out, text);
    out
}

struct Totals {
    files: usize,
    bytes: usize,
    rows: usize,
    errors: usize,
    stage: Duration,
}

impl Totals {
    fn new() -> Self {
        Totals { files: 0, bytes: 0, rows: 0, errors: 0, stage: Duration::ZERO }
    }

    fn report(&self, label: &str, unit: &str) {
        let seconds = self.stage.as_secs_f64();
        eprintln!(
            "{{\"stage\":{},\"files\":{},\"bytes\":{},\"{unit}\":{},\"errors\":{},\"stage_seconds\":{seconds:.6},\"{unit}_per_second\":{:.1},\"mb_per_second\":{:.1}}}",
            json_str(label),
            self.files,
            self.bytes,
            self.rows,
            self.errors,
            self.rows as f64 / seconds.max(1e-12),
            self.bytes as f64 / 1e6 / seconds.max(1e-12),
        );
    }
}

fn run_facts(args: &Args) -> Result<bool, String> {
    let cache = args.path("cache")?;
    let mut out = output(args)?;
    let mut totals = Totals::new();
    for url in read_lines(&args.path("urls")?)? {
        let cik = cik_of(&url)?;
        let body = read_cache(&cache, &url)?;
        let started = Instant::now();
        let flattened = flatten_companyfacts_counted(&body, cik);
        totals.stage += started.elapsed();
        totals.files += 1;
        totals.bytes += body.len();
        let line = match flattened.and_then(|flattened| {
            totals.rows += flattened.rows.len();
            golden_result(&flattened, false, false)
        }) {
            Ok(result) => format!("{{\"url\":{},\"cik\":{cik},\"result\":{result}}}", json_str(&url)),
            Err(error) => {
                totals.errors += 1;
                format!("{{\"url\":{},\"cik\":{cik},\"error\":{}}}", json_str(&url), json_str(error.class()))
            }
        };
        writeln!(out, "{line}").map_err(|error| error.to_string())?;
    }
    out.flush().map_err(|error| error.to_string())?;
    totals.report("facts_flatten", "rows");
    Ok(true)
}

/// The rows `on conflict do nothing` would write for one companyfacts URL, one JSON array per line.
fn run_rows(args: &Args) -> Result<bool, String> {
    let cache = args.path("cache")?;
    let url = args.options.get("url").ok_or("--url is required")?;
    let body = read_cache(&cache, url)?;
    let flattened = flatten_companyfacts_counted(&body, cik_of(url)?).map_err(|error| error.to_string())?;
    let written = first_occurrence_rows(&flattened.rows).map_err(|error| error.to_string())?;
    let mut out = output(args)?;
    let mut line = String::new();
    for row in written {
        line.clear();
        row.write_json(&mut line).map_err(|error| error.to_string())?;
        writeln!(out, "{line}").map_err(|error| error.to_string())?;
    }
    out.flush().map_err(|error| error.to_string())?;
    Ok(true)
}

fn submissions_result(cik: i64, base: &[u8], cache: &Path, totals: &mut Totals) -> Result<String, String> {
    // Page bodies are read before the timed stage; the stage parses the base for
    // its page names and then builds the records (Python's iter_filings also
    // parses the base once and every page).
    let names = submission_page_names(base).map_err(|error| error.class().to_string())?;
    let bodies: Vec<Vec<u8>> = names
        .iter()
        .map(|name| read_cache(cache, &format!("{SEC_DATA}/submissions/{name}")))
        .collect::<Result<_, _>>()?;
    let pages: Vec<&[u8]> = bodies.iter().map(Vec::as_slice).collect();
    let started = Instant::now();
    let names_again = submission_page_names(base);
    let records = submissions_to_filings(cik, base, &pages, &INGEST_FORMS, None);
    totals.stage += started.elapsed();
    totals.bytes += base.len() + bodies.iter().map(Vec::len).sum::<usize>();
    debug_assert_eq!(names_again.map(|names| names.len()).ok(), Some(pages.len()));
    let records = records.map_err(|error| error.class().to_string())?;
    totals.rows += records.len();
    let filings = filings_json(&records).map_err(|error| error.class().to_string())?;
    let (registered, registered_text) = registered_json(&records).map_err(|error| error.class().to_string())?;
    Ok(format!(
        "{{\"since\":null,\"count\":{},\"sha256\":\"{}\",\"registered\":{registered},\"registered_sha256\":\"{}\"}}",
        records.len(),
        sha256_hex(filings.as_bytes()),
        sha256_hex(registered_text.as_bytes())
    ))
}

fn run_submissions(args: &Args) -> Result<bool, String> {
    let cache = args.path("cache")?;
    let mut out = output(args)?;
    let mut totals = Totals::new();
    for url in read_lines(&args.path("urls")?)? {
        let cik = cik_of(&url)?;
        let base = read_cache(&cache, &url)?;
        totals.files += 1;
        let line = match submissions_result(cik, &base, &cache, &mut totals) {
            Ok(result) => format!("{{\"url\":{},\"cik\":{cik},\"result\":{result}}}", json_str(&url)),
            Err(error) => {
                totals.errors += 1;
                format!("{{\"url\":{},\"cik\":{cik},\"error\":{}}}", json_str(&url), json_str(&error))
            }
        };
        writeln!(out, "{line}").map_err(|error| error.to_string())?;
    }
    out.flush().map_err(|error| error.to_string())?;
    totals.report("submissions_filings", "filings");
    Ok(true)
}

fn run_press(args: &Args) -> Result<bool, String> {
    let cache = args.path("cache")?;
    let mut out = output(args)?;
    let mut totals = Totals::new();
    for url in read_lines(&args.path("urls")?)? {
        let body = read_cache(&cache, &url)?;
        let started = Instant::now();
        let pick = pick_press_release(&body);
        totals.stage += started.elapsed();
        totals.files += 1;
        totals.rows += 1;
        totals.bytes += body.len();
        let line = match pick {
            Ok(Some(name)) => format!("{{\"url\":{},\"pick\":{}}}", json_str(&url), json_str(&name)),
            Ok(None) => format!("{{\"url\":{},\"pick\":null}}", json_str(&url)),
            Err(error) => {
                totals.errors += 1;
                format!("{{\"url\":{},\"error\":{}}}", json_str(&url), json_str(error.class()))
            }
        };
        writeln!(out, "{line}").map_err(|error| error.to_string())?;
    }
    out.flush().map_err(|error| error.to_string())?;
    totals.report("press_release_pick", "indexes");
    Ok(true)
}

fn text(value: &Value<'_>) -> String {
    value.as_raw_str().and_then(|raw| raw.decode().ok()).map(|text| text.into_owned()).unwrap_or_default()
}

fn field<'v, 'a>(value: &'v Value<'a>, key: &str) -> &'v Value<'a> {
    static NULL: Value<'static> = Value::Null;
    value.as_object().and_then(|object| object.get(key)).unwrap_or(&NULL)
}

/// Tier M: the three groups' manifest cases recomputed from the cache by Rust.
fn run_tier_m(args: &Args) -> Result<bool, String> {
    let cache = args.path("cache")?;
    let manifest_text = fs::read(args.path("manifest")?).map_err(|error| error.to_string())?;
    let manifest = pyjson::parse(&manifest_text).map_err(|error| error.to_string())?;
    let Value::Array(sources) = field(&manifest, "sources") else { return Err("manifest sources".into()) };
    let Value::Array(cases) = field(&manifest, "cases") else { return Err("manifest cases".into()) };
    let Value::Array(companies) = field(field(&manifest, "inputs"), "companies") else {
        return Err("manifest inputs.companies".into());
    };
    let verified = |url: &str| -> Result<Vec<u8>, String> {
        let body = read_cache(&cache, url)?;
        let source = sources.iter().find(|source| text(field(source, "url")) == url);
        if let Some(source) = source {
            if text(field(source, "content_sha256")) != sha256_hex(&body) {
                return Err(format!("cache body differs from the manifest: {url}"));
            }
        }
        Ok(body)
    };
    let mut counts: Vec<(String, usize, usize)> = Vec::new();
    let mut mismatches = Vec::new();
    for case in cases {
        let group = text(field(case, "group"));
        let id = text(field(case, "id"));
        let tag = id.split_once('/').map(|(_, tag)| tag.to_string()).unwrap_or_default();
        let expected = canon::dumps(field(case, "result")).map_err(|error| error.to_string())?;
        let actual = match group.as_str() {
            "facts_flatten" => {
                let source = sources
                    .iter()
                    .find(|source| text(field(source, "kind")) == "companyfacts" && text(field(source, "ticker")).to_lowercase() == tag)
                    .ok_or_else(|| format!("{id}: no source"))?;
                let url = text(field(source, "url"));
                let cik = cik_of(&url)?;
                let body = verified(&url)?;
                flatten_companyfacts_counted(&body, cik)
                    .and_then(|flattened| golden_result(&flattened, false, false))
                    .map_err(|error| error.to_string())
            }
            "submissions_filings" => {
                let company = companies
                    .iter()
                    .find(|company| text(field(company, "ticker")).to_lowercase() == tag)
                    .ok_or_else(|| format!("{id}: no company"))?;
                let Value::Int(cik) = field(company, "cik") else { return Err(format!("{id}: cik")) };
                let cik: i64 = cik.parse().map_err(|_| format!("{id}: cik"))?;
                let base = verified(&format!("{SEC_DATA}/submissions/CIK{cik:010}.json"))?;
                let mut totals = Totals::new();
                submissions_result(cik, &base, &cache, &mut totals)
            }
            "press_release_pick" => {
                let source = sources
                    .iter()
                    .find(|source| text(field(source, "kind")) == "index" && text(field(source, "accession")) == tag)
                    .ok_or_else(|| format!("{id}: no source"))?;
                let body = verified(&text(field(source, "url")))?;
                pick_press_release(&body)
                    .map(|pick| pick.map_or_else(|| "null".to_string(), |name| json_str(&name)))
                    .map_err(|error| error.to_string())
            }
            _ => continue,
        };
        let entry = match counts.iter_mut().find(|(name, _, _)| *name == group) {
            Some(entry) => entry,
            None => {
                counts.push((group.clone(), 0, 0));
                counts.last_mut().expect("pushed")
            }
        };
        entry.1 += 1;
        match actual {
            Ok(actual) if actual == expected => entry.2 += 1,
            Ok(actual) => mismatches.push(format!("{id}: expected {expected} got {actual}")),
            Err(error) => mismatches.push(format!("{id}: error {error}")),
        }
    }
    for (group, total, equal) in &counts {
        println!("{{\"group\":{},\"cases\":{total},\"equal\":{equal}}}", json_str(group));
    }
    for mismatch in &mismatches {
        println!("MISMATCH {mismatch}");
    }
    Ok(mismatches.is_empty())
}

/// Replays Python-generated differential cases (scripts/fa_ingest_parity.py fuzz-*).
fn run_fuzz(args: &Args) -> Result<bool, String> {
    let kind = args.options.get("kind").ok_or("--kind is required")?.clone();
    let lines = read_lines(&args.path("input")?)?;
    let (mut equal, mut differ) = (0usize, 0usize);
    let mut shown = 0;
    for line in &lines {
        let case = pyjson::parse(line.as_bytes()).map_err(|error| format!("bad case line: {error}"))?;
        let expected = canon::dumps(field(&case, "expect")).map_err(|error| error.to_string())?;
        let actual = match kind.as_str() {
            "datetime" => {
                let input = text(field(&case, "input"));
                match parse_acceptance_text(&input) {
                    Ok(Some(value)) => format!("{{\"value\":{}}}", json_str(&value.isoformat())),
                    Ok(None) => "{\"value\":null}".to_string(),
                    Err(error) => format!("{{\"error\":{}}}", json_str(error.class())),
                }
            }
            "exhibit" => {
                let input = text(field(&case, "input"));
                match pick_press_release(input.as_bytes()) {
                    Ok(Some(name)) => format!("{{\"value\":{}}}", json_str(&name)),
                    Ok(None) => "{\"value\":null}".to_string(),
                    Err(error) => format!("{{\"error\":{}}}", json_str(error.class())),
                }
            }
            "facts" => {
                let input = text(field(&case, "input"));
                match flatten_companyfacts_counted(input.as_bytes(), 1)
                    .and_then(|flattened| golden_result(&flattened, true, true))
                {
                    Ok(result) => format!("{{\"value\":{result}}}"),
                    Err(error) => format!("{{\"error\":{}}}", json_str(error.class())),
                }
            }
            "float" => {
                // repr(json.loads(literal)) as a string: compares Rust's repr text with Python's directly.
                let input = text(field(&case, "input"));
                match pyjson::parse(input.as_bytes()).and_then(|value| value.py_repr()) {
                    Ok(repr) => format!("{{\"value\":{}}}", json_str(&repr)),
                    Err(error) => format!("{{\"error\":{}}}", json_str(error.class())),
                }
            }
            other => return Err(format!("unknown fuzz kind {other}")),
        };
        if actual == expected {
            equal += 1;
        } else {
            differ += 1;
            if shown < 25 {
                shown += 1;
                println!("DIFF input={} expected={expected} actual={actual}", json_str(&text(field(&case, "input"))));
            }
        }
    }
    println!("{{\"kind\":{},\"cases\":{},\"equal\":{equal},\"differ\":{differ}}}", json_str(&kind), lines.len());
    Ok(differ == 0)
}

fn main() -> ExitCode {
    let result = parse_args().and_then(|args| match args.command.as_str() {
        "facts" => run_facts(&args),
        "submissions" => run_submissions(&args),
        "press" => run_press(&args),
        "rows" => run_rows(&args),
        "tier-m" => run_tier_m(&args),
        "fuzz" => run_fuzz(&args),
        other => Err(format!("unknown command {other}")),
    });
    match result {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::from(1),
        Err(message) => {
            eprintln!("fa-ingest-cli: {message}");
            ExitCode::from(2)
        }
    }
}
