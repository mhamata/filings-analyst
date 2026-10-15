//! fa-search: build the shadow index and run the captured Postgres queries.
//!
//!   fa-search build --input chunks.jsonl --index DIR [--threads N]
//!   fa-search search-golden --index DIR --golden G.json --out R.jsonl [--repeat N]
//!   fa-search analyze-compare --sample tsv-sample.jsonl --chunks chunks.jsonl --out S.json
//!   fa-search analyze TEXT        (prints the tsvector text)
//!   fa-search tsquery QUERY       (prints the websearch and OR tsquery text)

use std::collections::{BTreeMap, HashMap};
use std::fs::File;
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::time::Instant;

use fa_search::analyzer::to_tsvector;
use fa_search::index::{add_chunk, ChunkRow, Filters, SearchIndex};
use fa_search::tsquery::{pg_text, plainto_or_query, websearch_to_tsquery};
use serde_json::{json, Value};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

fn arg(args: &[String], name: &str) -> Option<String> {
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned()
}

fn required(args: &[String], name: &str) -> Result<String> {
    arg(args, name).ok_or_else(|| format!("missing {name}").into())
}

fn dir_bytes(path: &Path) -> u64 {
    std::fs::read_dir(path)
        .map(|entries| {
            entries
                .flatten()
                .map(|e| match e.metadata() {
                    Ok(m) if m.is_dir() => dir_bytes(&e.path()),
                    Ok(m) => m.len(),
                    Err(_) => 0,
                })
                .sum()
        })
        .unwrap_or(0)
}

fn build(args: &[String]) -> Result<()> {
    let input = PathBuf::from(required(args, "--input")?);
    let dir = PathBuf::from(required(args, "--index")?);
    let threads: usize = arg(args, "--threads").map(|v| v.parse()).transpose()?.unwrap_or(4);
    std::fs::create_dir_all(&dir)?;
    let started = Instant::now();
    let index = SearchIndex::create_in_dir(&dir)?;
    let mut writer = index.index.writer_with_num_threads(threads, 100_000_000 * threads)?;
    let mut docs = 0u64;
    let mut text_bytes = 0u64;
    for line in BufReader::new(File::open(&input)?).lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let row: ChunkRow = serde_json::from_str(&line)?;
        text_bytes += row.indexed_text().len() as u64;
        add_chunk(&writer, &index.fields, &row)?;
        docs += 1;
    }
    writer.commit()?;
    let committed = started.elapsed().as_secs_f64();
    writer.wait_merging_threads()?;
    let total = started.elapsed().as_secs_f64();
    let reopened = SearchIndex::open(&dir)?;
    let segments = reopened.reader.searcher().segment_readers().len();
    println!(
        "{}",
        json!({"docs": docs, "text_bytes": text_bytes, "commit_seconds": committed, "build_seconds": total,
               "index_bytes": dir_bytes(&dir), "segments": segments, "threads": threads})
    );
    Ok(())
}

fn median(values: &mut [f64]) -> f64 {
    values.sort_by(f64::total_cmp);
    values[values.len() / 2]
}

fn search_golden(args: &[String]) -> Result<()> {
    let index = SearchIndex::open(Path::new(&required(args, "--index")?))?;
    let golden: Value = serde_json::from_reader(BufReader::new(File::open(required(args, "--golden")?)?))?;
    let repeat: usize = arg(args, "--repeat").map(|v| v.parse()).transpose()?.unwrap_or(3);
    let queries = golden["queries"].as_array().ok_or("golden has no queries")?;
    let parsed: Vec<(String, String, Filters)> = queries
        .iter()
        .map(|q| {
            let filters: Filters = serde_json::from_value(q["index_filters"].clone()).expect("index_filters");
            (q["id"].as_str().unwrap_or_default().to_string(), q["query"].as_str().unwrap_or_default().to_string(), filters)
        })
        .collect();
    // Warm-up pass (page cache, segment readers), then timed passes.
    for (_, text, filters) in &parsed {
        index.lexical_search(text, filters, 30)?;
    }
    let mut times: Vec<Vec<f64>> = vec![Vec::new(); parsed.len()];
    for _ in 0..repeat {
        for (i, (_, text, filters)) in parsed.iter().enumerate() {
            let started = Instant::now();
            let outcome = index.lexical_search(text, filters, 30)?;
            times[i].push(started.elapsed().as_secs_f64() * 1000.0);
            std::hint::black_box(outcome);
        }
    }
    let mut out = BufWriter::new(File::create(required(args, "--out")?)?);
    let (mut web_equal, mut or_equal) = (0, 0);
    for (i, ((id, text, filters), q)) in parsed.iter().zip(queries).enumerate() {
        let outcome = index.lexical_search(text, filters, 30)?;
        let web = pg_text(&websearch_to_tsquery(text));
        let or = pg_text(&plainto_or_query(text));
        web_equal += usize::from(q["pg_websearch"].as_str() == Some(web.as_str()));
        or_equal += usize::from(q["pg_or"].as_str() == Some(or.as_str()));
        let mut row = serde_json::to_value(&outcome)?;
        row["id"] = json!(id);
        row["latency_ms"] = json!(median(&mut times[i]));
        row["websearch"] = json!(web);
        row["or"] = json!(or);
        writeln!(out, "{row}")?;
    }
    out.flush()?;
    println!("{}", json!({"queries": parsed.len(), "repeat": repeat, "websearch_text_equal": web_equal, "or_text_equal": or_equal}));
    Ok(())
}

/// Parses Postgres `tsvector::text` into lexeme -> positions.
fn parse_pg_tsvector(text: &str) -> BTreeMap<String, Vec<u32>> {
    let mut out = BTreeMap::new();
    let chars: Vec<char> = text.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        if chars[i] != '\'' {
            i += 1;
            continue;
        }
        i += 1;
        let mut lexeme = String::new();
        while i < chars.len() {
            if chars[i] == '\'' {
                if chars.get(i + 1) == Some(&'\'') {
                    lexeme.push('\'');
                    i += 2;
                    continue;
                }
                i += 1;
                break;
            }
            if chars[i] == '\\' && i + 1 < chars.len() {
                lexeme.push(chars[i + 1]);
                i += 2;
                continue;
            }
            lexeme.push(chars[i]);
            i += 1;
        }
        let mut positions = Vec::new();
        if chars.get(i) == Some(&':') {
            i += 1;
            let mut number = String::new();
            while i < chars.len() && chars[i] != ' ' {
                if chars[i].is_ascii_digit() {
                    number.push(chars[i]);
                } else if chars[i] == ',' {
                    positions.extend(number.parse::<u32>().ok());
                    number.clear();
                }
                i += 1;
            }
            positions.extend(number.parse::<u32>().ok());
        }
        out.insert(lexeme, positions);
    }
    out
}

fn analyze_compare(args: &[String]) -> Result<()> {
    let mut expected: HashMap<u64, String> = HashMap::new();
    for line in BufReader::new(File::open(required(args, "--sample")?)?).lines() {
        let v: Value = serde_json::from_str(&line?)?;
        expected.insert(v["id"].as_u64().unwrap_or(0), v["tsv"].as_str().unwrap_or_default().to_string());
    }
    let (mut compared, mut exact, mut same_lexemes) = (0u64, 0u64, 0u64);
    let (mut pg_entries, mut rust_entries, mut matched_entries) = (0u64, 0u64, 0u64);
    let mut missing: HashMap<String, u64> = HashMap::new();
    let mut extra: HashMap<String, u64> = HashMap::new();
    let mut examples = Vec::new();
    for line in BufReader::new(File::open(required(args, "--chunks")?)?).lines() {
        let line = line?;
        let row: ChunkRow = serde_json::from_str(&line)?;
        let Some(pg) = expected.get(&row.id) else { continue };
        compared += 1;
        let ours = to_tsvector(&row.indexed_text());
        if ours.to_pg_text() == *pg {
            exact += 1;
        }
        let theirs = parse_pg_tsvector(pg);
        if theirs.keys().eq(ours.entries.keys()) {
            same_lexemes += 1;
        }
        let mut doc_missing = Vec::new();
        let mut doc_extra = Vec::new();
        for (lexeme, positions) in &theirs {
            pg_entries += positions.len() as u64;
            let ours_positions = ours.entries.get(lexeme);
            matched_entries += positions.iter().filter(|p| ours_positions.is_some_and(|o| o.contains(p))).count() as u64;
            if ours_positions.is_none() {
                *missing.entry(lexeme.clone()).or_default() += 1;
                doc_missing.push(lexeme.clone());
            }
        }
        for (lexeme, positions) in &ours.entries {
            rust_entries += positions.len() as u64;
            if !theirs.contains_key(lexeme) {
                *extra.entry(lexeme.clone()).or_default() += 1;
                doc_extra.push(lexeme.clone());
            }
        }
        if (!doc_missing.is_empty() || !doc_extra.is_empty()) && examples.len() < 40 {
            examples.push(json!({"id": row.id, "missing": doc_missing, "extra": doc_extra}));
        }
    }
    let top = |m: HashMap<String, u64>| {
        let mut v: Vec<(String, u64)> = m.into_iter().collect();
        v.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
        v.truncate(60);
        v
    };
    let summary = json!({
        "compared": compared, "exact_tsvector": exact, "same_lexeme_set": same_lexemes,
        "pg_position_entries": pg_entries, "rust_position_entries": rust_entries,
        "pg_entries_reproduced": matched_entries,
        "missing_top": top(missing), "extra_top": top(extra), "examples": examples,
    });
    std::fs::write(required(args, "--out")?, serde_json::to_string_pretty(&summary)?)?;
    println!(
        "{}",
        json!({"compared": compared, "exact_tsvector": exact, "same_lexeme_set": same_lexemes,
               "pg_position_entries": pg_entries, "pg_entries_reproduced": matched_entries, "rust_position_entries": rust_entries})
    );
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    match args.get(1).map(String::as_str) {
        Some("build") => build(&args),
        Some("search-golden") => search_golden(&args),
        Some("analyze-compare") => analyze_compare(&args),
        Some("analyze") => {
            println!("{}", to_tsvector(args.get(2).map(String::as_str).unwrap_or_default()).to_pg_text());
            Ok(())
        }
        Some("tsquery") => {
            let q = args.get(2).map(String::as_str).unwrap_or_default();
            println!("websearch: {}\nor:        {}", pg_text(&websearch_to_tsquery(q)), pg_text(&plainto_or_query(q)));
            Ok(())
        }
        _ => Err("usage: fa-search build|search-golden|analyze-compare|analyze|tsquery (see src/main.rs)".into()),
    }
}
