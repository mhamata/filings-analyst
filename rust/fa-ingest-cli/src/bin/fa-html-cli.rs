//! Batch runner for HTML to text and the inline-XBRL fiscal label
//! (`fa_ingest::html`, `fa_ingest::html_tree`, `fa_ingest::label`): parity
//! runs over the read-only EDGAR cache and timing (slices 5.6 and 5.7).
//!
//! ```text
//! fa-html-cli run --docs DOCS.jsonl --cache DIR --out RESULTS.jsonl [--repeat 3] [--events 1] [--dump DIR] [--keys K1,K2]
//! fa-html-cli fuzz --input CASES.jsonl [--out MISMATCHES.jsonl] [--builder html5]
//! fa-html-cli tree5 --docs DOCS.jsonl --cache DIR --out RESULTS.jsonl [--dump DIR]
//! ```
//!
//! `tree5` is a measurement only: `html_to_text` through html5ever's own
//! HTML5 tree builder instead of the libxml2 port, to quantify why the port
//! builds libxml2's tree (docs/rust/S5.6-REPORT.md).
//!
//! `fuzz` replays scripts/fa_ingest_html_parity.py `fuzz` cases (random tag
//! soup with Python's digests of the lxml event stream, `html_to_text` and the
//! `html.parser` tree) and reports every case that differs.
//!
//! Each `DOCS.jsonl` line names a document (`key`, `url`, and optionally
//! `content_sha256`, `form`, `report_date`, `cik`), as written by
//! scripts/fa_ingest_html_parity.py. The body is read from
//! `<cache>/<sha256(url)>` (never written; no lock file), checked against
//! `content_sha256`, and decoded as `EdgarClient.document` does (UTF-8 with
//! `errors="replace"`). Each output line holds the text digest and length,
//! the median `html_to_text` time of `--repeat` runs (bytes already decoded),
//! the fiscal label and its time, and with `--events 1` the digest of the
//! libxml2 event stream. `--dump DIR` also writes `<key>.rs.text.txt` and
//! `<key>.rs.events.json`. No database, no network.

use std::collections::{HashMap, HashSet};
use std::fs::{self, File};
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::PathBuf;
use std::process::ExitCode;
use std::time::Instant;

use fa_ingest::canon::{self, sha256_hex};
use fa_ingest::pyjson::{self, Value};
use fa_ingest::{html, html_tree, label, label_tree};

fn options() -> Result<(String, HashMap<String, String>), String> {
    let mut raw = std::env::args().skip(1);
    let command = raw.next().ok_or("missing command (run)")?;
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

fn int(value: Option<&Value<'_>>) -> Option<i64> {
    match value? {
        Value::Int(raw) => raw.parse().ok(),
        _ => None,
    }
}

fn json_str(value: &str) -> String {
    let mut out = String::new();
    canon::write_str(&mut out, value);
    out
}

fn json_opt(value: Option<&str>) -> String {
    value.map_or_else(|| "null".to_string(), json_str)
}

fn median(values: &mut [f64]) -> f64 {
    values.sort_by(f64::total_cmp);
    values[values.len() / 2]
}

fn run(options: &HashMap<String, String>) -> Result<bool, String> {
    let docs = required(options, "docs")?;
    let cache = required(options, "cache")?;
    let out_path = required(options, "out")?;
    let repeat: usize = options.get("repeat").map_or(Ok(1), |value| value.parse()).map_err(|_| "--repeat")?;
    let events = options.get("events").is_some_and(|value| value == "1");
    let dump = options.get("dump").map(PathBuf::from);
    let keys: Option<HashSet<String>> = options.get("keys").map(|value| value.split(',').map(str::to_string).collect());
    if let Some(dir) = &dump {
        fs::create_dir_all(dir).map_err(|error| format!("{}: {error}", dir.display()))?;
    }
    let mut out = BufWriter::new(File::create(&out_path).map_err(|error| format!("{}: {error}", out_path.display()))?);
    let reader = BufReader::new(File::open(&docs).map_err(|error| format!("{}: {error}", docs.display()))?);
    let (mut count, mut total_seconds, mut total_bytes) = (0usize, 0f64, 0usize);
    for line in reader.lines() {
        let line = line.map_err(|error| error.to_string())?;
        if line.trim().is_empty() {
            continue;
        }
        let value = pyjson::parse(line.as_bytes()).map_err(|error| format!("docs line: {error}"))?;
        let key = text(get(&value, "key")).ok_or("missing key")?;
        if keys.as_ref().is_some_and(|keys| !keys.contains(&key)) {
            continue;
        }
        let url = text(get(&value, "url")).ok_or("missing url")?;
        let path = cache.join(sha256_hex(url.as_bytes()));
        let raw = fs::read(&path).map_err(|error| format!("{}: {error}", path.display()))?;
        if let Some(expected) = text(get(&value, "content_sha256")) {
            if sha256_hex(&raw) != expected {
                return Err(format!("{key}: cached body does not match content_sha256"));
            }
        }
        let html_source = String::from_utf8_lossy(&raw);
        let mut times = Vec::with_capacity(repeat);
        let mut result = String::new();
        for _ in 0..repeat.max(1) {
            let started = Instant::now();
            result = html::html_to_text(&html_source);
            times.push(started.elapsed().as_secs_f64());
        }
        let seconds = median(&mut times);
        total_seconds += seconds;
        total_bytes += raw.len();
        count += 1;
        let form = text(get(&value, "form"));
        let report_date = text(get(&value, "report_date"));
        let cik = int(get(&value, "cik"));
        let mut label_times = Vec::with_capacity(repeat);
        let mut fiscal = None;
        for _ in 0..repeat.max(1) {
            let started = Instant::now();
            fiscal = label::fiscal_label_for(form.as_deref().unwrap_or(""), report_date.as_deref(), Some(&html_source), cik);
            label_times.push(started.elapsed().as_secs_f64());
        }
        let label_seconds = median(&mut label_times);
        let events_json = events.then(|| html_tree::events_json(&html_source));
        if let Some(dir) = &dump {
            fs::write(dir.join(format!("{key}.rs.text.txt")), &result).map_err(|error| error.to_string())?;
            if let Some(json) = &events_json {
                fs::write(dir.join(format!("{key}.rs.events.json")), json).map_err(|error| error.to_string())?;
            }
        }
        writeln!(
            out,
            "{{\"key\":{},\"bytes\":{},\"chars\":{},\"sha256\":{},\"seconds\":{:.6},\"fiscal_label\":{},\"label_seconds\":{:.6},\"events_sha256\":{}}}",
            json_str(&key),
            raw.len(),
            result.chars().count(),
            json_str(&sha256_hex(result.as_bytes())),
            seconds,
            json_opt(fiscal.as_deref()),
            label_seconds,
            json_opt(events_json.as_ref().map(|json| sha256_hex(json.as_bytes())).as_deref()),
        )
        .map_err(|error| error.to_string())?;
    }
    out.flush().map_err(|error| error.to_string())?;
    eprintln!(
        "{count} documents, {:.1} MB, html_to_text {:.3} s ({:.4} s per MB)",
        total_bytes as f64 / 1e6,
        total_seconds,
        if total_bytes > 0 { total_seconds / (total_bytes as f64 / 1e6) } else { 0.0 }
    );
    Ok(true)
}

fn fuzz(options: &HashMap<String, String>) -> Result<bool, String> {
    let input = required(options, "input")?;
    let reader = BufReader::new(File::open(&input).map_err(|error| format!("{}: {error}", input.display()))?);
    let mut out = match options.get("out") {
        Some(path) => Some(BufWriter::new(File::create(path).map_err(|error| format!("{path}: {error}"))?)),
        None => None,
    };
    let html5 = match options.get("builder").map(String::as_str) {
        None | Some("libxml2") => false,
        Some("html5") => true,
        Some(other) => return Err(format!("--builder {other}: expected libxml2 or html5")),
    };
    let (mut cases, mut events_differ, mut text_differ, mut tree_differ) = (0usize, 0usize, 0usize, 0usize);
    for line in reader.lines() {
        let line = line.map_err(|error| error.to_string())?;
        if line.trim().is_empty() {
            continue;
        }
        let value = pyjson::parse(line.as_bytes()).map_err(|error| format!("case: {error}"))?;
        let source = text(get(&value, "html")).ok_or("missing html")?;
        cases += 1;
        let events = sha256_hex(html_tree::events_json(&source).as_bytes());
        // `--builder html5` measures html5ever's own HTML5 tree builder instead (tree5).
        let converted = if html5 { html5_tree::html_to_text(&source) } else { html::html_to_text(&source) };
        let text_digest = sha256_hex(converted.as_bytes());
        let tree = sha256_hex(label_tree::dump_json(&label_tree::parse(&source)).as_bytes());
        let checks = [
            ("events", text(get(&value, "events_sha256")), events, &mut events_differ),
            ("text", text(get(&value, "text_sha256")), text_digest, &mut text_differ),
            ("tree", text(get(&value, "tree_sha256")), tree, &mut tree_differ),
        ];
        let mut failed = Vec::new();
        for (name, want, got, counter) in checks {
            if want.as_deref() != Some(got.as_str()) {
                *counter += 1;
                failed.push(name);
            }
        }
        if !failed.is_empty() {
            if let Some(out) = out.as_mut() {
                writeln!(out, "{{\"index\":{},\"differ\":{},\"html\":{}}}", int(get(&value, "index")).unwrap_or(-1),
                    json_str(&failed.join(",")), json_str(&source)).map_err(|error| error.to_string())?;
            }
        }
    }
    if let Some(out) = out.as_mut() {
        out.flush().map_err(|error| error.to_string())?;
    }
    eprintln!("{cases} cases: events differ {events_differ}, html_to_text differ {text_differ}, html.parser tree differ {tree_differ}");
    Ok(events_differ + text_differ + tree_differ == 0)
}

fn main() -> ExitCode {
    let result = options().and_then(|(command, options)| match command.as_str() {
        "run" => run(&options),
        "fuzz" => fuzz(&options),
        "tree5" => tree5(&options),
        "events" => {
            // Debugging aid: the event stream and text of one HTML file.
            let path = required(&options, "html")?;
            let source = fs::read_to_string(&path).map_err(|error| format!("{}: {error}", path.display()))?;
            println!("{}", html_tree::events_json(&source));
            println!("{}", json_str(&html::html_to_text(&source)));
            Ok(true)
        }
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

/// Measurement only (`tree5`): html5ever's own HTML5 tree builder, replayed
/// into the same BeautifulSoup layer, to show what the libxml2 port changes.
mod html5_tree {
    use std::borrow::Cow;
    use std::cell::{Ref, RefCell};

    use fa_ingest::html_tree::{EventSink, Soup};
    use html5ever::interface::{ElementFlags, NodeOrText, QualName, QuirksMode, TreeSink};
    use html5ever::tendril::{StrTendril, TendrilSink};
    use html5ever::{parse_document, Attribute, ParseOpts};

    enum Kind {
        Document,
        Element(QualName, Vec<Attribute>),
        Text(String),
        Other,
    }

    struct DNode {
        kind: Kind,
        parent: Option<usize>,
        children: Vec<usize>,
        contents: Option<usize>,
    }

    #[derive(Default)]
    pub struct Dom {
        nodes: RefCell<Vec<DNode>>,
    }

    impl Dom {
        fn add(&self, kind: Kind) -> usize {
            let mut nodes = self.nodes.borrow_mut();
            nodes.push(DNode { kind, parent: None, children: Vec::new(), contents: None });
            nodes.len() - 1
        }

        fn detach(&self, node: usize) {
            let mut nodes = self.nodes.borrow_mut();
            if let Some(parent) = nodes[node].parent.take() {
                nodes[parent].children.retain(|&child| child != node);
            }
        }

        fn insert(&self, parent: usize, at: usize, child: NodeOrText<usize>) {
            match child {
                NodeOrText::AppendNode(node) => {
                    self.detach(node);
                    let mut nodes = self.nodes.borrow_mut();
                    nodes[parent].children.insert(at, node);
                    nodes[node].parent = Some(parent);
                }
                NodeOrText::AppendText(text) => {
                    {
                        let mut nodes = self.nodes.borrow_mut();
                        if at > 0 {
                            let previous = nodes[parent].children[at - 1];
                            if let Kind::Text(existing) = &mut nodes[previous].kind {
                                existing.push_str(&text);
                                return;
                            }
                        }
                    }
                    let node = self.add(Kind::Text(text.to_string()));
                    let mut nodes = self.nodes.borrow_mut();
                    nodes[parent].children.insert(at, node);
                    nodes[node].parent = Some(parent);
                }
            }
        }

        /// Walk the tree in document order into the BeautifulSoup layer
        /// (iterative: filings nest deeply).
        fn replay(&self, root: usize, soup: &mut Soup) {
            let nodes = self.nodes.borrow();
            let kids = |node: usize| -> &Vec<usize> { nodes[node].contents.map_or(&nodes[node].children, |c| &nodes[c].children) };
            // (node, next child index)
            let mut stack: Vec<(usize, usize)> = vec![(root, 0)];
            while let Some(&mut (node, ref mut next)) = stack.last_mut() {
                if *next == 0 {
                    match &nodes[node].kind {
                        Kind::Element(name, attrs) => soup.start(&name.local, attrs),
                        Kind::Text(text) => soup.data(text),
                        Kind::Other => soup.comment(""),
                        Kind::Document => {}
                    }
                }
                if let Some(&child) = kids(node).get(*next) {
                    *next += 1;
                    stack.push((child, 0));
                    continue;
                }
                if let Kind::Element(name, _) = &nodes[node].kind {
                    soup.end(&name.local);
                }
                stack.pop();
            }
        }
    }

    impl TreeSink for Dom {
        type Handle = usize;
        type Output = Self;
        type ElemName<'a> = Ref<'a, QualName>;

        fn finish(self) -> Self {
            self
        }
        fn parse_error(&self, _msg: Cow<'static, str>) {}
        fn get_document(&self) -> usize {
            0
        }
        fn elem_name<'a>(&'a self, target: &'a usize) -> Ref<'a, QualName> {
            Ref::map(self.nodes.borrow(), |nodes| match &nodes[*target].kind {
                Kind::Element(name, _) => name,
                _ => panic!("not an element"),
            })
        }
        fn create_element(&self, name: QualName, attrs: Vec<Attribute>, flags: ElementFlags) -> usize {
            let node = self.add(Kind::Element(name, attrs));
            if flags.template {
                let contents = self.add(Kind::Document);
                self.nodes.borrow_mut()[node].contents = Some(contents);
            }
            node
        }
        fn create_comment(&self, _text: StrTendril) -> usize {
            self.add(Kind::Other)
        }
        fn create_pi(&self, _target: StrTendril, _data: StrTendril) -> usize {
            self.add(Kind::Other)
        }
        fn append(&self, parent: &usize, child: NodeOrText<usize>) {
            let at = self.nodes.borrow()[*parent].children.len();
            self.insert(*parent, at, child);
        }
        fn append_based_on_parent_node(&self, element: &usize, prev_element: &usize, child: NodeOrText<usize>) {
            if self.nodes.borrow()[*element].parent.is_some() {
                self.append_before_sibling(element, child);
            } else {
                self.append(prev_element, child);
            }
        }
        fn append_doctype_to_document(&self, _name: StrTendril, _public_id: StrTendril, _system_id: StrTendril) {}
        fn get_template_contents(&self, target: &usize) -> usize {
            self.nodes.borrow()[*target].contents.expect("template contents")
        }
        fn same_node(&self, x: &usize, y: &usize) -> bool {
            x == y
        }
        fn set_quirks_mode(&self, _mode: QuirksMode) {}
        fn append_before_sibling(&self, sibling: &usize, child: NodeOrText<usize>) {
            let (parent, at) = {
                let nodes = self.nodes.borrow();
                let parent = nodes[*sibling].parent.expect("sibling has a parent");
                (parent, nodes[parent].children.iter().position(|&c| c == *sibling).expect("child"))
            };
            self.insert(parent, at, child);
        }
        fn add_attrs_if_missing(&self, target: &usize, attrs: Vec<Attribute>) {
            if let Kind::Element(_, existing) = &mut self.nodes.borrow_mut()[*target].kind {
                for attr in attrs {
                    if !existing.iter().any(|known| known.name == attr.name) {
                        existing.push(attr);
                    }
                }
            }
        }
        fn remove_from_parent(&self, target: &usize) {
            self.detach(*target);
        }
        fn reparent_children(&self, node: &usize, new_parent: &usize) {
            let children = std::mem::take(&mut self.nodes.borrow_mut()[*node].children);
            let mut nodes = self.nodes.borrow_mut();
            for &child in &children {
                nodes[child].parent = Some(*new_parent);
            }
            nodes[*new_parent].children.extend(children);
        }
    }

    /// `html_to_text` with html5ever's HTML5 tree instead of libxml2's.
    pub fn html_to_text(html: &str) -> String {
        let html = html.strip_prefix('\u{FEFF}').unwrap_or(html);
        // `get_document` is node 0, so the document node must exist before parsing;
        // otherwise the first element becomes the document and is appended to itself.
        let dom = Dom::default();
        dom.add(Kind::Document);
        let dom = parse_document(dom, ParseOpts::default()).one(html);
        let mut soup = Soup::new();
        dom.replay(0, &mut soup);
        fa_ingest::html::soup_to_text(&soup.finish())
    }
}

/// `tree5`: html_to_text through html5ever's HTML5 tree builder (measurement only).
fn tree5(options: &HashMap<String, String>) -> Result<bool, String> {
    let docs = required(options, "docs")?;
    let cache = required(options, "cache")?;
    let out_path = required(options, "out")?;
    let dump = options.get("dump").map(PathBuf::from);
    let mut out = BufWriter::new(File::create(&out_path).map_err(|error| format!("{}: {error}", out_path.display()))?);
    for line in BufReader::new(File::open(&docs).map_err(|error| error.to_string())?).lines() {
        let line = line.map_err(|error| error.to_string())?;
        if line.trim().is_empty() {
            continue;
        }
        let value = pyjson::parse(line.as_bytes()).map_err(|error| format!("docs line: {error}"))?;
        let key = text(get(&value, "key")).ok_or("missing key")?;
        let url = text(get(&value, "url")).ok_or("missing url")?;
        let raw = fs::read(cache.join(sha256_hex(url.as_bytes()))).map_err(|error| error.to_string())?;
        let result = html5_tree::html_to_text(&String::from_utf8_lossy(&raw));
        if let Some(dir) = &dump {
            fs::write(dir.join(format!("{key}.h5.text.txt")), &result).map_err(|error| error.to_string())?;
        }
        writeln!(out, "{{\"key\":{},\"chars\":{},\"sha256\":{}}}", json_str(&key), result.chars().count(), json_str(&sha256_hex(result.as_bytes())))
            .map_err(|error| error.to_string())?;
    }
    out.flush().map_err(|error| error.to_string())?;
    Ok(true)
}
