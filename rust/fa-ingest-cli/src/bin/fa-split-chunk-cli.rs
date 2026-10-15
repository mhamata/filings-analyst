//! Batch runner for the section split and the chunker (`fa_ingest::split`,
//! `fa_ingest::chunk`, `fa_ingest::bpe`): tier M parity, wider parity runs,
//! timing, and BPE differential fuzzing.
//!
//! The input text is Python's `fa.parse.html_to_text` output, one file per
//! document at `<texts>/<key>.text.txt` (what `capture_ingest_golden.py --dump`
//! and `fa_ingest_chunk_parity.py text` write), because HTML to text is a later
//! slice (5.6). No EDGAR cache access, no database, no network.
//!
//! ```text
//! fa-split-chunk-cli tier-m   --manifest tests/golden/ingest/manifest-tier-m.json --texts DIR
//! fa-split-chunk-cli run      --docs DOCS.jsonl --texts DIR --out RESULTS.jsonl [--repeat 3]
//! fa-split-chunk-cli fuzz-bpe --input CASES.jsonl
//! ```
//!
//! `tier-m` checks each document's text against the manifest's `html_to_text`
//! digest, then compares the `split_sections` and `chunking` results (the
//! fiscal label comes from the manifest's `fiscal_label` case). `run` writes
//! one line per document with the tier M result shapes and the median split
//! and chunk times of `--repeat` runs (bytes already in memory; the BPE ranks
//! are loaded before timing starts). `fuzz-bpe` replays Python-generated
//! `encode` / `decode` cases (scripts/fa_ingest_chunk_parity.py fuzz-bpe).

use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::Instant;

use fa_ingest::bpe::cl100k;
use fa_ingest::canon::{self, sha256_hex};
use fa_ingest::chunk::{self, FilingContext, SectionText, SplitterConfig};
use fa_ingest::pyjson::{self, Value};
use fa_ingest::split;

fn options() -> Result<(String, HashMap<String, String>), String> {
    let mut raw = std::env::args().skip(1);
    let command = raw.next().ok_or("missing command (tier-m, run, fuzz-bpe)")?;
    let mut options = HashMap::new();
    while let Some(flag) = raw.next() {
        let name = flag.strip_prefix("--").ok_or_else(|| format!("unexpected argument {flag}"))?;
        let value = raw.next().ok_or_else(|| format!("--{name} needs a value"))?;
        options.insert(name.to_string(), value);
    }
    Ok((command, options))
}

fn required(options: &HashMap<String, String>, name: &str) -> Result<PathBuf, String> {
    options.get(name).map(PathBuf::from).ok_or_else(|| format!("--{name} is required"))
}

fn get<'v, 'a>(value: &'v Value<'a>, key: &str) -> Option<&'v Value<'a>> {
    value.as_object().and_then(|object| object.get(key))
}

fn text(value: Option<&Value<'_>>) -> Option<String> {
    match value? {
        Value::Str(raw) => raw.decode().ok().map(|text| text.into_owned()),
        _ => None,
    }
}

fn need(value: &Value<'_>, key: &str) -> Result<String, String> {
    text(get(value, key)).ok_or_else(|| format!("missing string {key}"))
}

fn json_str(value: &str) -> String {
    let mut out = String::new();
    canon::write_str(&mut out, value);
    out
}

/// One document to split and chunk.
struct Doc {
    key: String,
    doc_type: String,
    form: String,
    company: String,
    report_date: Option<String>,
    filing_date: String,
    fiscal_label: Option<String>,
}

impl Doc {
    fn from_json(value: &Value<'_>) -> Result<Doc, String> {
        Ok(Doc {
            key: need(value, "key")?,
            doc_type: need(value, "doc_type")?,
            form: need(value, "form")?,
            company: need(value, "company")?,
            report_date: text(get(value, "report_date")),
            filing_date: need(value, "filing_date")?,
            fiscal_label: text(get(value, "fiscal_label")),
        })
    }

    fn read_text(&self, dir: &Path) -> Result<String, String> {
        let path = dir.join(format!("{}.text.txt", self.key));
        fs::read_to_string(&path).map_err(|error| format!("{}: {error}", path.display()))
    }

    /// The tier M `split_sections` and `chunking` results, with the time of each stage.
    fn run(&self, input: &str) -> (String, String, f64, f64) {
        let started = Instant::now();
        let sections = split::split_document(input, &self.doc_type, &self.form);
        let split_seconds = started.elapsed().as_secs_f64();
        let texts: Vec<SectionText<'_>> = sections.iter().map(SectionText::from).collect();
        let filing = FilingContext {
            company: &self.company,
            form: &self.form,
            report_date: self.report_date.as_deref(),
            filing_date: &self.filing_date,
            fiscal_label: self.fiscal_label.as_deref(),
        };
        let started = Instant::now();
        let chunks = chunk::split_filing(&texts, &filing, &SplitterConfig::default());
        let chunk_seconds = started.elapsed().as_secs_f64();
        (split::golden_tier_m_result(&self.doc_type, &sections), chunk::golden_tier_m_result(&chunks), split_seconds, chunk_seconds)
    }
}

fn median(values: &mut [f64]) -> f64 {
    values.sort_by(f64::total_cmp);
    values[values.len() / 2]
}

/// Tier M: every manifest document, split and chunk results against the digests.
fn run_tier_m(options: &HashMap<String, String>) -> Result<bool, String> {
    let manifest_path = required(options, "manifest")?;
    let texts = required(options, "texts")?;
    let manifest_bytes = fs::read(&manifest_path).map_err(|error| format!("{}: {error}", manifest_path.display()))?;
    let manifest = pyjson::parse(&manifest_bytes).map_err(|error| format!("manifest: {error}"))?;
    let Some(Value::Array(sources)) = get(&manifest, "sources") else { return Err("manifest has no sources".into()) };
    let Some(Value::Array(cases)) = get(&manifest, "cases") else { return Err("manifest has no cases".into()) };
    let mut expected: HashMap<String, &Value<'_>> = HashMap::new();
    for case in cases {
        if let (Some(id), Some(result)) = (text(get(case, "id")), get(case, "result")) {
            expected.insert(id, result);
        }
    }
    let (mut docs, mut split_ok, mut chunk_ok, mut errors) = (0, 0, 0, 0);
    let mut mismatches = Vec::new();
    cl100k();
    for source in sources.iter().filter(|source| text(get(source, "kind")).as_deref() == Some("document")) {
        let key = need(source, "key")?;
        let fiscal = expected.get(&format!("fiscal_label/{key}")).and_then(|result| text(get(result, "result")));
        let doc = Doc { fiscal_label: fiscal, ..Doc::from_json(source)? };
        let input = doc.read_text(&texts)?;
        let text_case = expected.get(&format!("html_to_text/{key}")).ok_or_else(|| format!("no html_to_text case for {key}"))?;
        if text(get(text_case, "sha256")).as_deref() != Some(sha256_hex(input.as_bytes()).as_str()) {
            return Err(format!("{key}: text file does not match the manifest's html_to_text digest"));
        }
        docs += 1;
        let (split_result, chunk_result, _, _) = doc.run(&input);
        for (group, actual, counter) in [("split_sections", split_result, &mut split_ok), ("chunking", chunk_result, &mut chunk_ok)] {
            let id = format!("{group}/{key}");
            let want = expected.get(&id).ok_or_else(|| format!("no case {id}"))?;
            let want = canon::dumps(want).map_err(|error| format!("{id}: {error}"))?;
            if want == actual {
                *counter += 1;
                if actual.starts_with("{\"error\"") {
                    errors += 1;
                }
            } else {
                mismatches.push(format!("{id}: expected {want} got {actual}"));
            }
        }
    }
    println!("tier M documents {docs}: split_sections {split_ok}/{docs}, chunking {chunk_ok}/{docs} (recorded errors matched: {errors})");
    for line in &mismatches {
        println!("MISMATCH {line}");
    }
    Ok(mismatches.is_empty())
}

/// Wider run: split and chunk each listed document `--repeat` times; one JSON line each.
fn run_batch(options: &HashMap<String, String>) -> Result<bool, String> {
    let docs_path = required(options, "docs")?;
    let texts = required(options, "texts")?;
    let out_path = required(options, "out")?;
    let repeat: usize = options.get("repeat").map_or(Ok(3), |value| value.parse()).map_err(|_| "--repeat needs a number")?;
    let mut out = BufWriter::new(File::create(&out_path).map_err(|error| format!("{}: {error}", out_path.display()))?);
    cl100k();
    let (mut count, mut text_bytes, mut split_total, mut chunk_total, mut both_total) = (0usize, 0usize, 0.0, 0.0, 0.0);
    for line in BufReader::new(File::open(&docs_path).map_err(|error| format!("{}: {error}", docs_path.display()))?).lines() {
        let line = line.map_err(|error| error.to_string())?;
        if line.trim().is_empty() {
            continue;
        }
        let value = pyjson::parse(line.as_bytes()).map_err(|error| format!("docs: {error}"))?;
        let doc = Doc::from_json(&value)?;
        let input = doc.read_text(&texts)?;
        let mut results = None;
        let (mut splits, mut chunks, mut both) = (Vec::new(), Vec::new(), Vec::new());
        for _ in 0..repeat.max(1) {
            let (split_result, chunk_result, split_seconds, chunk_seconds) = doc.run(&input);
            splits.push(split_seconds);
            chunks.push(chunk_seconds);
            both.push(split_seconds + chunk_seconds);
            match &results {
                None => results = Some((split_result, chunk_result)),
                Some(first) if *first != (split_result.clone(), chunk_result.clone()) => {
                    return Err(format!("{}: results differ between repetitions", doc.key));
                }
                Some(_) => {}
            }
        }
        let (split_result, chunk_result) = results.expect("one repetition");
        let (split_seconds, chunk_seconds, both_seconds) = (median(&mut splits), median(&mut chunks), median(&mut both));
        writeln!(
            out,
            "{{\"key\":{},\"text_bytes\":{},\"split\":{split_result},\"chunking\":{chunk_result},\"split_s\":{split_seconds:.6},\"chunk_s\":{chunk_seconds:.6},\"total_s\":{both_seconds:.6}}}",
            json_str(&doc.key),
            input.len()
        )
        .map_err(|error| error.to_string())?;
        count += 1;
        text_bytes += input.len();
        split_total += split_seconds;
        chunk_total += chunk_seconds;
        both_total += both_seconds;
    }
    out.flush().map_err(|error| error.to_string())?;
    let megabytes = text_bytes as f64 / 1e6;
    eprintln!(
        "documents {count}, text {megabytes:.1} MB: split {split_total:.3} s, chunk {chunk_total:.3} s, split+chunk {both_total:.3} s \
         (sum of per-document medians of {repeat}); {:.4} s per MB",
        both_total / megabytes.max(1e-9)
    );
    Ok(true)
}

/// Replay Python's tiktoken outputs: `{"text", "ids"}`, `{"text", "error"}` or `{"decode": [ids], "text"}`.
fn run_fuzz_bpe(options: &HashMap<String, String>) -> Result<bool, String> {
    let input = required(options, "input")?;
    let encoding = cl100k();
    let (mut cases, mut encodes, mut errors, mut decodes) = (0, 0, 0, 0);
    let mut mismatches = Vec::new();
    for (index, line) in BufReader::new(File::open(&input).map_err(|error| format!("{}: {error}", input.display()))?).lines().enumerate() {
        let line = line.map_err(|error| error.to_string())?;
        let value = pyjson::parse(line.as_bytes()).map_err(|error| format!("line {index}: {error}"))?;
        let ids_of = |key: &str| -> Option<Vec<u32>> {
            match get(&value, key)? {
                Value::Array(items) => {
                    items.iter().map(|item| if let Value::Int(digits) = item { digits.parse().ok() } else { None }).collect()
                }
                _ => None,
            }
        };
        cases += 1;
        let expected_text = text(get(&value, "text")).ok_or_else(|| format!("line {index}: no text"))?;
        if let Some(ids) = ids_of("decode") {
            decodes += 1;
            let actual = encoding.decode(&ids).map_err(|error| format!("line {index}: {error}"))?;
            if actual != expected_text {
                mismatches.push(format!("line {index}: decode {ids:?}: expected {expected_text:?} got {actual:?}"));
            }
        } else if let Some(class) = text(get(&value, "error")) {
            errors += 1;
            match encoding.encode(&expected_text) {
                Err(error) if error.class() == class => {}
                other => mismatches.push(format!("line {index}: expected {class}, got {other:?} for {expected_text:?}")),
            }
        } else {
            encodes += 1;
            let ids = ids_of("ids").ok_or_else(|| format!("line {index}: no ids"))?;
            match encoding.encode(&expected_text) {
                Ok(actual) if actual == ids => {}
                other => mismatches.push(format!("line {index}: {expected_text:?}: expected {ids:?} got {other:?}")),
            }
        }
    }
    println!("fuzz-bpe cases {cases} (encode {encodes}, special-token errors {errors}, decode {decodes}): {} differ", mismatches.len());
    for line in mismatches.iter().take(20) {
        println!("MISMATCH {line}");
    }
    Ok(mismatches.is_empty())
}

fn main() -> ExitCode {
    let result = options().and_then(|(command, options)| match command.as_str() {
        "tier-m" => run_tier_m(&options),
        "run" => run_batch(&options),
        "fuzz-bpe" => run_fuzz_bpe(&options),
        other => Err(format!("unknown command {other}")),
    });
    match result {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::from(1),
        Err(error) => {
            eprintln!("error: {error}");
            ExitCode::from(2)
        }
    }
}
