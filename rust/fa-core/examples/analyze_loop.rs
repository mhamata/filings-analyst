//! Profiling aid: decode every company's tables once, then run `analyze`
//! over all of them `--passes` times, so a sampler (macOS `sample`, `perf`)
//! sees only the analysis and not the JSON decoding.
//!
//! ```sh
//! cargo build --release -p fa-core --example analyze_loop
//! target/release/examples/analyze_loop TABLES.jsonl --passes 20 [--review]
//! ```

use std::hint::black_box;
use std::time::Instant;

use fa_core::analytics::analyze_with;
use fa_core::{codec, PyDict, SumSemantics};
use serde_json::Value;

fn main() {
    let mut path = String::new();
    let mut passes = 10usize;
    let mut review = false;
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--passes" => passes = args.next().and_then(|v| v.parse().ok()).expect("--passes N"),
            "--review" => review = true,
            other => path = other.to_string(),
        }
    }
    let text = std::fs::read_to_string(&path).expect("readable tables file");
    let tables: Vec<PyDict> = text
        .lines()
        .filter(|line| !line.trim().is_empty())
        .map(|line| {
            let value: Value = serde_json::from_str(line).expect("a JSON line");
            codec::decode_map(value["tables"].as_object().expect("tables")).expect("decodable tables")
        })
        .collect();
    let started = Instant::now();
    let mut derived = 0usize;
    for _ in 0..passes {
        for company in &tables {
            if let Ok(analysis) = analyze_with(company, 1, None, review, SumSemantics::GOLDEN) {
                derived += analysis.derived.len();
                black_box(&analysis);
            }
        }
    }
    let seconds = started.elapsed().as_secs_f64();
    println!("{passes} passes over {} companies: {:.3} s per pass, {derived} derived facts", tables.len(), seconds / passes as f64);
}
