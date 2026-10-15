//! Calculation benchmark over exported statement tables (phase 1 exit evidence 5).
//!
//! Reads the JSON-lines file written by `scripts/bench_calc.py export`
//! (one company per line: `{"ticker": ..., "cik": ..., "tables": <golden encoding>}`)
//! and times, per company, with the tables already decoded:
//!
//! * `grid`: `Grid::new(tables, 1)` (the set-up `analyze` does first);
//! * `ttm`: `ttm_facts(&grid, ..)` on a prebuilt grid, the way `analyze` calls it;
//! * `analyze_off` / `analyze_on`: `analyze_with(tables, 1, None, review, Py314)`;
//! * `to_json_off`: `Analysis::to_json()` of the review-off result (output
//!   encoding only; Python returns its own objects, so this is reported apart).
//!
//! Decoding each company's JSON into `PyDict` happens before each timed call and
//! is never timed; its cost is reported once as `decode`. Every repetition
//! re-decodes the tables, as the Python side unpickles fresh objects.
//!
//! ```sh
//! cargo run --release -p fa-core --example bench_calc -- TABLES.jsonl --reps 5 --out native.json \
//!     [--write-results RESULTS.jsonl]
//! ```
//!
//! `--write-results` writes each company's review-off and review-on analysis in
//! golden form, for `scripts/bench_calc.py verify-native` to compare with Python.

use std::fs;
use std::hint::black_box;
use std::io::{BufWriter, Write};
use std::time::Instant;

use fa_core::analytics::{analyze_with, ttm_facts, Grid};
use fa_core::{codec, PyDict, SumSemantics};
use serde_json::{json, Map, Value};

const MEASURES: [&str; 5] = ["grid", "ttm", "analyze_off", "analyze_on", "to_json_off"];

struct Options {
    tables: String,
    reps: usize,
    out: String,
    write_results: Option<String>,
}

fn options() -> Options {
    let mut args = std::env::args().skip(1);
    let mut options = Options { tables: String::new(), reps: 5, out: "native.json".into(), write_results: None };
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--reps" => options.reps = args.next().and_then(|v| v.parse().ok()).expect("--reps N"),
            "--out" => options.out = args.next().expect("--out PATH"),
            "--write-results" => options.write_results = Some(args.next().expect("--write-results PATH")),
            other if !other.starts_with("--") => options.tables = other.to_string(),
            other => panic!("unknown argument {other}"),
        }
    }
    assert!(!options.tables.is_empty(), "usage: bench_calc TABLES.jsonl [--reps N] [--out PATH] [--write-results PATH]");
    options
}

fn decode(line: &str) -> (String, PyDict) {
    let value: Value = serde_json::from_str(line).expect("a JSON line");
    let ticker = value["ticker"].as_str().expect("ticker").to_string();
    let tables = codec::decode_map(value["tables"].as_object().expect("tables object")).expect("decodable tables");
    (ticker, tables)
}

fn seconds(start: Instant) -> f64 {
    start.elapsed().as_secs_f64()
}

fn main() {
    let options = options();
    let text = fs::read_to_string(&options.tables).expect("readable tables file");
    let lines: Vec<&str> = text.lines().filter(|line| !line.trim().is_empty()).collect();
    let companies = lines.len();
    let semantics = SumSemantics::GOLDEN;

    // Decode cost (JSON text -> PyDict), measured once per company.
    let mut tickers = Vec::with_capacity(companies);
    let mut decode_seconds = Vec::with_capacity(companies);
    for line in &lines {
        let start = Instant::now();
        let (ticker, tables) = decode(line);
        decode_seconds.push(seconds(start));
        black_box(&tables);
        tickers.push(ticker);
    }

    // per_company[measure][company][rep]
    let mut per_company: Vec<Vec<Vec<f64>>> = vec![vec![Vec::with_capacity(options.reps); companies]; MEASURES.len()];
    let mut counts: Map<String, Value> = Map::new();
    let mut ttm_counts = vec![0usize; companies];
    let mut off_counts = vec![0usize; companies];
    let mut on_counts = vec![0usize; companies];
    let mut errors: Vec<String> = Vec::new();

    // Repetition 0 is an untimed warm-up pass.
    for rep in 0..=options.reps {
        let timed = rep > 0;
        // grid + ttm
        for (company, line) in lines.iter().enumerate() {
            let (_, tables) = decode(line);
            let start = Instant::now();
            let grid = match Grid::new(&tables, 1) {
                Ok(grid) => grid,
                Err(error) => {
                    if rep == 0 {
                        errors.push(format!("{} grid: {error:?}", tickers[company]));
                    }
                    continue;
                }
            };
            let grid_time = seconds(start);
            let mut facts = Vec::new();
            let start = Instant::now();
            let index = ttm_facts(&grid, &mut facts);
            let ttm_time = seconds(start);
            black_box(&index);
            if rep == 0 {
                if let Err(error) = &index {
                    errors.push(format!("{} ttm: {error:?}", tickers[company]));
                }
                ttm_counts[company] = facts.len();
            }
            if timed {
                per_company[0][company].push(grid_time);
                per_company[1][company].push(ttm_time);
            }
        }
        // analyze, review off (+ output encoding) and on
        for (slot, review) in [(2usize, false), (3usize, true)] {
            for (company, line) in lines.iter().enumerate() {
                let (_, tables) = decode(line);
                let start = Instant::now();
                let result = analyze_with(&tables, 1, None, review, semantics);
                let elapsed = seconds(start);
                match &result {
                    Ok(analysis) => {
                        if rep == 0 {
                            if review { on_counts[company] = analysis.derived.len() } else { off_counts[company] = analysis.derived.len() }
                        }
                        if timed {
                            per_company[slot][company].push(elapsed);
                        }
                        if !review {
                            let start = Instant::now();
                            let encoded = analysis.to_json();
                            let encode_time = seconds(start);
                            black_box(&encoded);
                            if timed {
                                per_company[4][company].push(encode_time);
                            }
                        }
                    }
                    Err(error) => {
                        if rep == 0 {
                            errors.push(format!("{} analyze review={review}: {error:?}", tickers[company]));
                        }
                    }
                }
                black_box(result.is_ok());
            }
        }
    }

    if let Some(path) = &options.write_results {
        let mut out = BufWriter::new(fs::File::create(path).expect("writable results file"));
        for line in &lines {
            let (ticker, tables) = decode(line);
            let off = analyze_with(&tables, 1, None, false, semantics).and_then(|a| a.to_json());
            let on = analyze_with(&tables, 1, None, true, semantics).and_then(|a| a.to_json());
            let record = json!({
                "ticker": ticker,
                "off": off.map_err(|e| format!("{e:?}")).unwrap_or_else(|e| json!({"$error": e})),
                "on": on.map_err(|e| format!("{e:?}")).unwrap_or_else(|e| json!({"$error": e})),
            });
            serde_json::to_writer(&mut out, &record).expect("write");
            out.write_all(b"\n").expect("write");
        }
    }

    let mut measures = Map::new();
    for (slot, name) in MEASURES.iter().enumerate() {
        let per_rep_total: Vec<f64> = (0..options.reps)
            .map(|rep| per_company[slot].iter().filter_map(|reps| reps.get(rep)).sum())
            .collect();
        measures.insert(
            (*name).to_string(),
            json!({"per_rep_total": per_rep_total, "per_company": per_company[slot]}),
        );
    }
    counts.insert("ttm_facts".into(), json!(ttm_counts));
    counts.insert("derived_review_off".into(), json!(off_counts));
    counts.insert("derived_review_on".into(), json!(on_counts));
    let report = json!({
        "identity": {
            "runner": "rust native (cargo --release example bench_calc)",
            "fa_core_version": env!("CARGO_PKG_VERSION"),
            "sum_semantics": format!("{semantics:?}"),
            "reps": options.reps,
            "companies": companies,
            "decode_total_seconds": decode_seconds.iter().sum::<f64>(),
        },
        "tickers": tickers,
        "measures": measures,
        "counts": counts,
        "decode_seconds": decode_seconds,
        "errors": errors,
    });
    fs::write(&options.out, serde_json::to_string(&report).expect("json")).expect("writable --out");
    eprintln!("bench_calc: {companies} companies, {} reps, {} errors -> {}", options.reps, errors.len(), options.out);
}
