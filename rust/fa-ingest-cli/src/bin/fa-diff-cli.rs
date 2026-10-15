//! Batch runner for the heading-diff engine (`fa_ingest::diff`): parity and timing.
//!
//! Usage: `fa-diff-cli --input CASES.jsonl --out RESULTS.jsonl [--full DIR]`
//!
//! Each input line is `{"id": ..., "input": ChangesInput.to_json(), ...}`
//! (written by scripts/fa_diff_parity.py). Each output line is
//! `{"id", "sha256", "reason", "rows", "error"}` where `sha256` is the digest
//! of the `ChangesOut` compact JSON (the golden `digest`). `--full DIR` also
//! writes each result's JSON to `DIR/<n>.json` for debugging a difference.
//! Stage timing (parse, compare, render) goes to stderr. No database, no cache.

use std::fs::File;
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::PathBuf;
use std::process::ExitCode;
use std::time::{Duration, Instant};

use fa_ingest::canon;
use fa_ingest::diff::{self, ChangesInput};
use fa_ingest::pyjson::{self, Value};

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().collect();
    let value = |flag: &str| args.iter().position(|arg| arg == flag).and_then(|index| args.get(index + 1)).cloned();
    let (Some(input), Some(out)) = (value("--input"), value("--out")) else {
        eprintln!("usage: fa-diff-cli --input CASES.jsonl --out RESULTS.jsonl [--full DIR]");
        return ExitCode::from(2);
    };
    let full = value("--full").map(PathBuf::from);
    match run(&input, &out, full) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("fa-diff-cli: {error}");
            ExitCode::FAILURE
        }
    }
}

fn run(input: &str, out: &str, full: Option<PathBuf>) -> Result<(), Box<dyn std::error::Error>> {
    if let Some(dir) = &full {
        std::fs::create_dir_all(dir)?;
    }
    let reader = BufReader::new(File::open(input)?);
    let mut writer = BufWriter::new(File::create(out)?);
    let (mut parse, mut compare, mut render) = (Duration::ZERO, Duration::ZERO, Duration::ZERO);
    let mut count = 0usize;
    for line in reader.lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let started = Instant::now();
        let document = pyjson::parse(line.as_bytes())?;
        let id = match document.as_object().and_then(|object| object.get("id")) {
            Some(Value::Str(raw)) => raw.decode()?.into_owned(),
            _ => return Err("a case has no string id".into()),
        };
        let parsed = document
            .as_object()
            .and_then(|object| object.get("input"))
            .ok_or("a case has no input")
            .map(ChangesInput::from_value)?;
        parse += started.elapsed();
        let mut record = String::from("{");
        canon::write_str(&mut record, "id");
        record.push(':');
        canon::write_str(&mut record, &id);
        let outcome = parsed.and_then(|input| {
            let started = Instant::now();
            let changes = diff::build_changes(&input)?;
            compare += started.elapsed();
            let started = Instant::now();
            let json = diff::render(&input, &changes)?;
            render += started.elapsed();
            let rows = changes.comparison.as_ref().map_or(0, |comparison| comparison.rows.len());
            Ok((json, changes.reason.as_str(), rows))
        });
        match outcome {
            Ok((json, reason, rows)) => {
                record.push_str(&format!(
                    ",\"sha256\":\"{}\",\"reason\":\"{reason}\",\"rows\":{rows},\"error\":null}}",
                    canon::sha256_hex(json.as_bytes())
                ));
                if let Some(dir) = &full {
                    std::fs::write(dir.join(format!("{count}.json")), json)?;
                }
            }
            Err(error) => {
                record.push_str(",\"sha256\":null,\"reason\":null,\"rows\":0,\"error\":");
                canon::write_str(&mut record, error.class());
                record.push('}');
            }
        }
        writeln!(writer, "{record}")?;
        count += 1;
    }
    writer.flush()?;
    eprintln!(
        "cases={count} parse_s={:.6} compare_s={:.6} render_s={:.6} engine_s={:.6}",
        parse.as_secs_f64(),
        compare.as_secs_f64(),
        render.as_secs_f64(),
        (compare + render).as_secs_f64()
    );
    Ok(())
}
