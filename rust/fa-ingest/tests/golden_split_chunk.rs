//! Tier S replay of the ingest goldens (`fa-ingest-golden-v1`) for slices 5.4
//! and 5.5: `split_sections`, `chunking` and `chunking_edge`
//! (tests/golden/ingest/*.json, written by scripts/capture_ingest_golden.py
//! from `fa.parse.split_items` / `split_press_release` and
//! `fa.chunking.SectionAwareSplitter(350, 50, 1500).split_filing`).
//!
//! The split input is the committed Python `html_to_text` output
//! (inputs/text/*.txt.gz, embedded at compile time so the same test runs on
//! wasm32-wasip1 under wasmtime). `chunking` cases chunk the sections this
//! crate's split produces, so they also re-check the split. `chunking_edge`
//! holds synthetic sections: replacement characters at token cuts and in
//! overlap seeds, special-token text (`ValueError`), tables over 350 tokens.

use std::io::Read;

use fa_ingest::canon;
use fa_ingest::chunk::{self, FilingContext, SectionText, SplitterConfig};
use fa_ingest::pyjson::{self, Value};
use fa_ingest::split::{self, Section};

macro_rules! golden {
    ($group:literal) => {
        include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/", $group, ".json"))
    };
}

macro_rules! text_input {
    ($key:literal, $full:literal) => {
        (
            $key,
            $full,
            include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/inputs/text/", $key, ".txt.gz"))
                as &[u8],
        )
    };
}

/// The 8 tier S documents: key, whether the goldens hold full outputs
/// (`full` in inputs/sources.json), and the committed Python text.
static TEXTS: &[(&str, bool, &[u8])] = &[
    text_input!("0001628280-24-041816_ex991.htm", true),
    text_input!("0001783879-22-000219_ex991606a_crfnx2022q3xfi.htm", true),
    text_input!("0001193125-26-380542_gold-ex99_1.htm", false),
    text_input!("0000320193-26-000006_aapl-20251227.htm", false),
    text_input!("0001628280-25-047240_meta-20250930.htm", false),
    text_input!("0000723125-25-000028_mu-20250828.htm", false),
    text_input!("0000037996-26-000015_f-20251231.htm", false),
    text_input!("0000886982-24-000012_gs-20231231.htm", true),
];

fn document(key: &str) -> (String, bool) {
    let (_, full, gz) = TEXTS.iter().find(|(known, _, _)| *known == key).unwrap_or_else(|| panic!("no text for {key}"));
    let mut text = String::new();
    flate2::read::GzDecoder::new(*gz).read_to_string(&mut text).expect("gzip UTF-8 text");
    (text, *full)
}

fn get<'v, 'a>(value: &'v Value<'a>, key: &str) -> &'v Value<'a> {
    value.as_object().and_then(|object| object.get(key)).unwrap_or_else(|| panic!("missing key {key}"))
}

fn text(value: &Value<'_>) -> String {
    value.as_raw_str().expect("string").decode().expect("decodes").into_owned()
}

fn optional_text(value: &Value<'_>) -> Option<String> {
    match value {
        Value::Null => None,
        other => Some(text(other)),
    }
}

fn cases<'v, 'a>(golden: &'v Value<'a>, group: &str) -> &'v [Value<'a>] {
    assert_eq!(text(get(golden, "schema")), "fa-ingest-golden-v1");
    assert_eq!(text(get(golden, "group")), group);
    match get(golden, "cases") {
        Value::Array(items) => items,
        other => panic!("cases is {other:?}"),
    }
}

/// The section split `ingest_filing` applies to this case's document.
fn split_case<'t>(case: &Value<'_>, input: &'t str) -> Vec<Section<'t>> {
    match text(get(case, "fn")).as_str() {
        "fa.parse.split_press_release" => split::split_press_release(input),
        "fa.parse.split_items" => split::split_items(input, &text(get(get(case, "args"), "form"))),
        other => panic!("unexpected fn {other}"),
    }
}

#[test]
fn split_sections_match_python_goldens() {
    let golden = pyjson::parse(golden!("split_sections").as_bytes()).expect("golden JSON");
    let cases = cases(&golden, "split_sections");
    assert_eq!(cases.len(), 8);
    for case in cases {
        let id = text(get(case, "id"));
        let (input, full) = document(&text(get(get(case, "args"), "document")));
        let sections = split_case(case, &input);
        let expected = canon::dumps(get(case, "result")).unwrap();
        assert_eq!(split::golden_tier_s_result(&input, &sections, full), expected, "{id}");
    }
}

#[test]
fn chunking_matches_python_goldens() {
    let split_golden = pyjson::parse(golden!("split_sections").as_bytes()).expect("golden JSON");
    let split_cases = cases(&split_golden, "split_sections");
    let golden = pyjson::parse(golden!("chunking").as_bytes()).expect("golden JSON");
    let cases = cases(&golden, "chunking");
    assert_eq!(cases.len(), 8);
    for case in cases {
        let id = text(get(case, "id"));
        let args = get(case, "args");
        let (input, full) = document(&text(get(args, "document")));
        let sections_id = text(get(args, "sections"));
        let split_case_value = split_cases.iter().find(|item| text(get(item, "id")) == sections_id).expect("split case");
        let sections = split_case(split_case_value, &input);
        let section_texts: Vec<SectionText<'_>> = sections.iter().map(SectionText::from).collect();
        let (company, form, filing_date) = (text(get(args, "company")), text(get(args, "form")), text(get(args, "filing_date")));
        let (report_date, fiscal_label) = (optional_text(get(args, "report_date")), optional_text(get(args, "fiscal_label")));
        let filing = FilingContext {
            company: &company,
            form: &form,
            report_date: report_date.as_deref(),
            filing_date: &filing_date,
            fiscal_label: fiscal_label.as_deref(),
        };
        let chunks = chunk::split_filing(&section_texts, &filing, &SplitterConfig::default())
            .unwrap_or_else(|error| panic!("{id}: {error}"));
        let expected = canon::dumps(get(case, "result")).unwrap();
        assert_eq!(chunk::golden_tier_s_result(&chunks, full), expected, "{id}");
    }
}

#[test]
fn chunking_edge_cases_match_python_goldens() {
    let golden = pyjson::parse(golden!("chunking_edge").as_bytes()).expect("golden JSON");
    let cases = cases(&golden, "chunking_edge");
    assert_eq!(cases.len(), 13);
    let mut errors = 0;
    for case in cases {
        let id = text(get(case, "id"));
        let args = get(case, "args");
        let Value::Array(raw_sections) = get(args, "sections") else { panic!("{id}: sections") };
        let owned: Vec<(String, String, String)> = raw_sections
            .iter()
            .map(|section| (text(get(section, "label")), text(get(section, "title")), text(get(section, "text"))))
            .collect();
        let sections: Vec<SectionText<'_>> =
            owned.iter().map(|(label, title, body)| SectionText { label, title, text: body }).collect();
        let (company, form, filing_date) = (text(get(args, "company")), text(get(args, "form")), text(get(args, "filing_date")));
        let (report_date, fiscal_label) = (optional_text(get(args, "report_date")), optional_text(get(args, "fiscal_label")));
        let filing = FilingContext {
            company: &company,
            form: &form,
            report_date: report_date.as_deref(),
            filing_date: &filing_date,
            fiscal_label: fiscal_label.as_deref(),
        };
        let result = chunk::split_filing(&sections, &filing, &SplitterConfig::default());
        match get(case, "error") {
            Value::Null => {
                let chunks = result.unwrap_or_else(|error| panic!("{id}: {error}"));
                let expected = canon::dumps(get(case, "result")).unwrap();
                assert_eq!(chunk::chunks_json(&chunks), expected, "{id}");
                if id.contains("replacement-char") {
                    assert!(chunks.iter().any(|chunk| chunk.content.contains('\u{FFFD}')), "{id}: no U+FFFD");
                }
            }
            error => {
                errors += 1;
                assert!(matches!(get(case, "result"), Value::Null), "{id}");
                let class = result.err().unwrap_or_else(|| panic!("{id}: Python raised, Rust did not")).class();
                assert_eq!(class, text(error), "{id}");
            }
        }
    }
    assert_eq!(errors, 2, "special-token cases");
}

#[test]
fn embedding_input_is_header_blank_line_content() {
    let section = SectionText { label: "PR-0", title: "Press release", text: "Revenue grew 12%." };
    let filing = FilingContext { company: "Example Corp", form: "8-K", report_date: None, filing_date: "2026-07-30", fiscal_label: None };
    let chunks = chunk::split_filing(&[section], &filing, &SplitterConfig::default()).unwrap();
    assert_eq!(chunks[0].embedding_input(), "Example Corp | 8-K (filed 2026-07-30) | PR-0: Press release\n\nRevenue grew 12%.");
}
