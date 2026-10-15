//! Tier S replay of the ingest goldens (`fa-ingest-golden-v1`) for the three
//! slice 5.1/5.2 groups: `facts_flatten`, `submissions_filings`,
//! `press_release_pick` (tests/golden/ingest/*.json, written by
//! scripts/capture_ingest_golden.py from the Python originals).
//!
//! Inputs are the committed gzip blobs, embedded at compile time so the same
//! test runs natively and on wasm32-wasip1 under wasmtime. Every case's
//! `result` is compared as canonical JSON text (Python `dumps`): the golden
//! value is re-serialised by this crate's Python-compatible JSON layer, which
//! keeps integers and floats exactly as Python does.

use std::io::Read;

use fa_ingest::canon;
use fa_ingest::facts::{flatten_companyfacts_counted, golden_result};
use fa_ingest::pyjson::{self, Value};
use fa_ingest::submissions::{filings_json, registered_json, submissions_to_filings};

macro_rules! golden {
    ($group:literal) => {
        include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/", $group, ".json"))
    };
}

macro_rules! blob {
    ($url:literal, $file:literal) => {
        ($url, include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/ingest/inputs/blobs/", $file)) as &[u8])
    };
}

/// Every committed input these groups read (url -> gzip body).
static BLOBS: &[(&str, &[u8])] = &[
    blob!("https://data.sec.gov/api/xbrl/companyfacts/CIK0002115436.json", "852b451052c4fd70b18a9e06deb6e85bcf6b411d148cf1613090e2942288757a.gz"),
    blob!("https://data.sec.gov/api/xbrl/companyfacts/CIK0001783879.json", "e57d0585736ffa7c3251de6e864396dbc15d2d55b63900e332a5c5c3637984b5.gz"),
    blob!("https://data.sec.gov/submissions/CIK0002115436.json", "6184e86d63ee20e590a23859d25a9fa36503d36de0a23c67c4c766c07cbcb03c.gz"),
    blob!("https://data.sec.gov/submissions/CIK0001783879.json", "92542f56e1ee2fdd62f9acb44db0485c147872f04fd1773ff82288b1d5addc6f.gz"),
    blob!("https://data.sec.gov/submissions/CIK0001783879-submissions-001.json", "e944390b73ad725f8df0350013c0207f5aa2567b14697e9939133471641585d4.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1318605/000162828024041816/index.json", "5ccc5e326763a23e70b7dd474b48db146e40dc75ba49f9d26cabe3fb5445ab3b.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1783879/000178387922000219/index.json", "8f0f325e3e6c896a9a0d8522e48f4080471f9b4baf3bf094858f22a7a8ec1e24.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1591588/000119312526380542/index.json", "6ff31242ea4dec807280083293952c65dba8a010341b9b8a6162218184e9df97.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1001250/000100125023000110/index.json", "0018b8efbd2baacf23578c90eab98d482e2def5a3e72b0f0fe7333dc50e7c64e.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1097864/000114036125017228/index.json", "003bf2a8872eaa8ef6cd3d60cc659b3b5cf71aa257b37da41586f43243b5881f.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1262039/000126203924000006/index.json", "004868d282b9841e032eb850b7080feab32fd39cc7e323008e97273ef54cc273.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1067983/000119312525172579/index.json", "004a3dfcacb066b87744bc806558f85f1dad266bc8f459e4b038f72303ca726f.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1674101/000162828025005006/index.json", "000a5eb237c133e164872bad47fc5f7cfbe2ffeb63983c35cba66fe925f086fb.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/872589/000180422022000013/index.json", "0043190a41d688ee1d2d78ee1e668d9bb81528586d37a661dae0152c8ede8115.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/849399/000084939922000010/index.json", "0060c55db9a335c78f7a982d051d5b50604acfe83ff9127054090378d985e5e4.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/38777/000003877725000133/index.json", "00882a41ee7a1e61485b89cf577d569732cfb8a7d5d6756a6d5acbc22e51595d.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1045810/000104581025000228/index.json", "1640b6da50fb77e731dfbf739e4f3986352ec7dacf9a0b922173c0d83501421d.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/766704/000076670425000037/index.json", "000b31d7cec9f1ec2d8a6cfe915d05769f418fc40baddf0e537dd25c3a5d86df.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1964738/000196473826000005/index.json", "001c03e7f55c70127536b233a6145ecd2bf609fcd38485356ecdd6d9d9baea44.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/820027/000162828024017118/index.json", "004745451cd3105b38afd2b201c2e6c431554ae7e546f1d1f6f11e466727470b.gz"),
    blob!("https://www.sec.gov/Archives/edgar/data/1004980/000100498025000085/index.json", "006452c9577be9ed5c732ea0c9670b767b6033b2d3e90c3769b243cdf3424e57.gz"),
];

fn blob(url: &str) -> Vec<u8> {
    let (_, gz) = BLOBS.iter().find(|(known, _)| *known == url).unwrap_or_else(|| panic!("no committed blob for {url}"));
    let mut body = Vec::new();
    flate2::read::GzDecoder::new(*gz).read_to_end(&mut body).expect("gzip blob");
    body
}

fn get<'v, 'a>(value: &'v Value<'a>, key: &str) -> &'v Value<'a> {
    value.as_object().and_then(|object| object.get(key)).unwrap_or_else(|| panic!("missing key {key}"))
}

fn text(value: &Value<'_>) -> String {
    value.as_raw_str().expect("string").decode().expect("decodes").into_owned()
}

fn int(value: &Value<'_>) -> i64 {
    match value {
        Value::Int(literal) => literal.parse().expect("i64"),
        other => panic!("not an int: {other:?}"),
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

fn expected(case: &Value<'_>) -> String {
    assert!(matches!(get(case, "error"), Value::Null), "{}: golden recorded an error", text(get(case, "id")));
    canon::dumps(get(case, "result")).expect("golden result re-serialises")
}

#[test]
fn facts_flatten_matches_python_goldens() {
    let golden = pyjson::parse(golden!("facts_flatten").as_bytes()).expect("golden JSON");
    let cases = cases(&golden, "facts_flatten");
    assert_eq!(cases.len(), 3);
    for case in cases {
        let id = text(get(case, "id"));
        let args = get(case, "args");
        let cik = int(get(args, "cik"));
        let payload = match args.as_object().unwrap().get("source") {
            Some(url) => blob(&text(url)),
            None => text(get(args, "payload_text")).into_bytes(),
        };
        let full = get(case, "result").as_object().unwrap().get("emitted_rows").is_some();
        let flattened = flatten_companyfacts_counted(&payload, cik).unwrap_or_else(|error| panic!("{id}: {error}"));
        let actual = golden_result(&flattened, full, true).unwrap_or_else(|error| panic!("{id}: {error}"));
        assert_eq!(actual, expected(case), "{id}");
    }
}

#[test]
fn submissions_filings_match_python_goldens() {
    let golden = pyjson::parse(golden!("submissions_filings").as_bytes()).expect("golden JSON");
    let cases = cases(&golden, "submissions_filings");
    assert_eq!(cases.len(), 4);
    let Value::Array(inputs) = get(&golden, "inputs") else { panic!("inputs") };
    for case in cases {
        let id = text(get(case, "id"));
        let args = get(case, "args");
        let cik = int(get(args, "cik"));
        let Value::Array(forms) = get(args, "forms") else { panic!("forms") };
        let forms: Vec<String> = forms.iter().map(text).collect();
        let forms: Vec<&str> = forms.iter().map(String::as_str).collect();
        let since = match get(args, "since") {
            Value::Null => None,
            value => Some(text(value)),
        };
        let input = inputs.iter().find(|input| int(get(input, "cik")) == cik).expect("input files for cik");
        let Value::Array(files) = get(input, "files") else { panic!("files") };
        let bodies: Vec<Vec<u8>> = files.iter().map(|file| blob(&text(get(file, "url")))).collect();
        let pages: Vec<&[u8]> = bodies[1..].iter().map(Vec::as_slice).collect();
        let records = submissions_to_filings(cik, &bodies[0], &pages, &forms, since.as_deref())
            .unwrap_or_else(|error| panic!("{id}: {error}"));
        let (_, registered) = registered_json(&records).unwrap();
        let actual = format!("{{\"count\":{},\"filings\":{},\"registered\":{registered}}}", records.len(), filings_json(&records).unwrap());
        assert_eq!(actual, expected(case), "{id}");
    }
}

#[test]
fn press_release_pick_matches_python_goldens() {
    let golden = pyjson::parse(golden!("press_release_pick").as_bytes()).expect("golden JSON");
    let cases = cases(&golden, "press_release_pick");
    assert_eq!(cases.len(), 27);
    for case in cases {
        let id = text(get(case, "id"));
        let args = get(case, "args");
        let body = match args.as_object().unwrap().get("source") {
            Some(url) => blob(&text(url)),
            // _synthetic_index: dumps({...}).encode() and the golden stores json.loads of it.
            None => canon::dumps(get(args, "index")).unwrap().into_bytes(),
        };
        let pick = fa_ingest::pick_press_release(&body).unwrap_or_else(|error| panic!("{id}: {error}"));
        let mut actual = String::new();
        match pick {
            Some(name) => canon::write_str(&mut actual, &name),
            None => actual.push_str("null"),
        }
        assert_eq!(actual, expected(case), "{id}");
    }
}
