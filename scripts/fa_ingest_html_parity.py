#!/usr/bin/env python3
"""HTML to text and inline-XBRL fiscal label parity, Python vs rust/fa-ingest (slices 5.6, 5.7).

The Rust side is `fa-html-cli` (rust/fa-ingest-cli/src/bin/). Both sides read
the same cached SEC bodies from the read-only EDGAR cache, decoded as
`EdgarClient.document` does (UTF-8, errors="replace"); nothing is fetched or
written to the cache. Python results come from the real functions:
`fa.parse.html_to_text` and `fa.ingest.fiscal_label_for` (through
scripts/capture_ingest_golden.py's `doc_fiscal_label`, which passes the report
date as a `date`, as the ingest does).

    python scripts/fa_ingest_html_parity.py docs    --from LIST.jsonl --out DOCS.jsonl     # adds url and content digests
    python scripts/fa_ingest_html_parity.py python  --docs DOCS.jsonl --out PY.jsonl [--repeat 3] [--workers 4] [--events]
    fa-html-cli run --docs DOCS.jsonl --cache DIR --out RS.jsonl [--repeat 3] [--events 1]
    python scripts/fa_ingest_html_parity.py compare --python PY.jsonl --rust RS.jsonl [--docs DOCS.jsonl] [--manifest M]
    python scripts/fa_ingest_html_parity.py dump    --docs DOCS.jsonl --keys K1,K2 --dir DIR    # full Python text and events
    python scripts/fa_ingest_html_parity.py edge    --out rust/fa-ingest/tests/data/html_edge_cases.json
    python scripts/fa_ingest_html_parity.py fuzz    --n 20000 --seed 56 --out CASES.jsonl
    fa-html-cli fuzz --input CASES.jsonl [--out MISMATCHES.jsonl]

`LIST.jsonl` is any document list with `key`, `url`, `cik`, `form`,
`report_date`, `fiscal_year_end`, `doc_type` (for example the output of
`fa_ingest_chunk_parity.py docs`). `--events` also records the digest of the
lxml parser-target event stream that BeautifulSoup builds its tree from, in
the canonical form `fa_ingest::html_tree::events_json` writes, so a text
difference can be traced to the tree. `edge` writes synthetic HTML snippets
with their Python `html_to_text` output and fiscal labels for the Rust unit
tests (no cache needed). `fuzz` writes random tag soup with the digests of
the lxml event stream, `html_to_text` and the `html.parser` tree that
`fiscal_label_for` reads (`fa_ingest::label_tree::dump_json` form).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import capture_ingest_golden as cig  # noqa: E402  (read-only cache reader, DocSource, doc_fiscal_label)
from fa import ingest, parse  # noqa: E402

DOC_FIELDS = tuple(cig.DocSource.__dataclass_fields__)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows) -> None:
    with path.open("w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------- events --

class _Recorder:
    """The lxml parser-target calls BeautifulSoup's LXMLTreeBuilder receives."""

    def __init__(self):
        self.events = []

    def start(self, tag, attrib, nsmap=None):
        self.events.append(["S", tag, [[key, value] for key, value in attrib.items()]])

    def end(self, tag):
        self.events.append(["E", tag])

    def data(self, text):
        if self.events and self.events[-1][0] == "D":
            self.events[-1][1] += text
        else:
            self.events.append(["D", text])

    def comment(self, text):
        self.events.append(["C", text])

    def doctype(self, *args):
        self.events.append(["T"])

    def pi(self, target, data):
        self.events.append(["P", target, data])

    def close(self):
        return self.events


def events_json(html: str) -> str:
    """The event stream as `bs4.builder.LXMLTreeBuilder.feed` produces it."""
    from lxml import etree

    if html[:1] == "﻿":  # LXMLTreeBuilder.prepare_markup drops one BOM
        html = html[1:]
    parser = etree.HTMLParser(target=_Recorder(), recover=True, encoding=None)
    parser.feed(html)
    return json.dumps(parser.close(), ensure_ascii=False, separators=(",", ":"))


# --------------------------------------------------------------------- docs --

def list_docs(args) -> int:
    cache_dir = args.cache or cig.default_cache_dir()
    out = []
    for record in read_jsonl(args.source):
        raw = cig.read_cache(cache_dir, record["url"])  # verified like EdgarClient._read_cache
        out.append({**{key: record.get(key) for key in DOC_FIELDS if key in record},
                    "url_sha256": cig.url_sha256(record["url"]), "content_sha256": hashlib.sha256(raw).hexdigest(),
                    "bytes": len(raw), "in_tier_m": record.get("in_tier_m")})
    write_jsonl(args.out, out)
    print(json.dumps({"documents": len(out), "mb": round(sum(row["bytes"] for row in out) / 1e6, 1)}))
    return 0


def _doc(record: dict) -> cig.DocSource:
    return cig.DocSource(**{field: record[field] for field in DOC_FIELDS if field in record})


def _python_job(job) -> dict:
    record, cache_dir, repeat, with_events, with_label = job
    raw = cig.read_cache(Path(cache_dir), record["url"])
    html = raw.decode("utf-8", errors="replace")  # EdgarClient.document
    times, text = [], None
    for _ in range(max(1, repeat)):
        started = time.perf_counter()
        text = parse.html_to_text(html)
        times.append(time.perf_counter() - started)
    row = {"key": record["key"], "bytes": len(raw), "chars": len(text), "sha256": sha256(text),
           "seconds": statistics.median(times)}
    if with_label:
        started = time.perf_counter()
        row["fiscal_label"] = cig.doc_fiscal_label(_doc(record), html)
        row["label_seconds"] = time.perf_counter() - started
    if with_events:
        row["events_sha256"] = sha256(events_json(html))
    return row


def run_python(args) -> int:
    cache_dir = str(args.cache or cig.default_cache_dir())
    records = read_jsonl(args.docs)
    jobs = [(record, cache_dir, args.repeat, args.events, not args.no_label) for record in records]
    if args.workers > 1:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(_python_job, jobs, chunksize=2))
    else:
        rows = [_python_job(job) for job in jobs]
    write_jsonl(args.out, rows)
    total = sum(row["seconds"] for row in rows)
    mb = sum(row["bytes"] for row in rows) / 1e6
    print(json.dumps({"python": sys.version.split()[0], "documents": len(rows), "mb": round(mb, 1),
                      "html_to_text_seconds": round(total, 3), "seconds_per_mb": round(total / mb, 5) if mb else None}))
    return 0


# ------------------------------------------------------------------ compare --

def compare(args) -> int:
    python = {row["key"]: row for row in read_jsonl(args.python)}
    rust = {row["key"]: row for row in read_jsonl(args.rust)}
    docs = {row["key"]: row for row in read_jsonl(args.docs)} if args.docs else {}
    keys = [key for key in python if key in rust]
    text_diff = [key for key in keys if (python[key]["sha256"], python[key]["chars"]) != (rust[key]["sha256"], rust[key]["chars"])]
    label_keys = [key for key in keys if "fiscal_label" in python[key]]
    label_diff = [key for key in label_keys if python[key]["fiscal_label"] != rust[key].get("fiscal_label")]
    event_keys = [key for key in keys if python[key].get("events_sha256") and rust[key].get("events_sha256")]
    event_diff = [key for key in event_keys if python[key]["events_sha256"] != rust[key]["events_sha256"]]
    forms = {}
    for key in keys:
        form = docs.get(key, {}).get("form", "?")
        forms.setdefault(form, [0, 0])
        forms[form][0] += 1
        forms[form][1] += key not in text_diff
    labelled = sum(1 for key in label_keys if python[key]["fiscal_label"])
    summary = {
        "documents": len(keys), "missing_in_rust": sorted(set(python) - set(rust)),
        "html_to_text_exact": len(keys) - len(text_diff), "html_to_text_differ": text_diff,
        "by_form_total_exact": forms,
        "fiscal_label_cases": len(label_keys), "fiscal_label_exact": len(label_keys) - len(label_diff),
        "fiscal_label_differ": label_diff, "python_labels_not_none": labelled,
        "events_compared": len(event_keys), "events_differ": event_diff,
    }
    if args.manifest:
        # Tier M: the committed manifest's html_to_text digests and fiscal_label results.
        manifest = json.loads(args.manifest.read_text())
        results = {case["id"]: case["result"] for case in manifest["cases"]}
        sources = [source for source in manifest["sources"] if source["kind"] == "document"]
        tier_m = {"documents": len(sources), "html_to_text_exact": 0, "fiscal_label_exact": 0, "differ": []}
        for source in sources:
            key, row = source["key"], rust.get(source["key"])
            text = results[f"html_to_text/{key}"]
            if row and docs.get(key, {}).get("content_sha256") == source["content_sha256"] \
                    and (row["sha256"], row["chars"]) == (text["sha256"], text["chars"]):
                tier_m["html_to_text_exact"] += 1
            else:
                tier_m["differ"].append(f"html_to_text/{key}")
            if row and row.get("fiscal_label") == results[f"fiscal_label/{key}"]["result"]:
                tier_m["fiscal_label_exact"] += 1
            else:
                tier_m["differ"].append(f"fiscal_label/{key}")
        summary["tier_m"] = tier_m
        text_diff = text_diff or tier_m["differ"]
    print(json.dumps(summary, indent=1))
    return 0 if not text_diff and not label_diff and not event_diff else 1


def dump(args) -> int:
    cache_dir = args.cache or cig.default_cache_dir()
    args.dir.mkdir(parents=True, exist_ok=True)
    wanted = set(args.keys.split(","))
    for record in read_jsonl(args.docs):
        if record["key"] not in wanted:
            continue
        html = cig.read_cache(cache_dir, record["url"]).decode("utf-8", errors="replace")
        (args.dir / f"{record['key']}.py.text.txt").write_text(parse.html_to_text(html), encoding="utf-8")
        (args.dir / f"{record['key']}.py.events.json").write_text(events_json(html), encoding="utf-8")
    return 0


# --------------------------------------------------------------------- edge --

EDGE_HTML = [
    # Tree construction: libxml2's legacy rules, not HTML5's.
    "<p>one<div>two</div>three</p>four",
    "<p><span>s<div>d</div>t</span>u</p>",
    "<table>T1<tr>T2<td>c1</td>T3</tr>T4</table><tr><td>orphan</td></tr><td>o2</td>",
    "<table><tr><td>a<table><tr><td>in</td></tr></table>b</td></tr></table>",
    "</p>x</br>y</div>z",
    "<div/>after<span/>x<br/>y<a name=\"q\"/>z<td/>w</div>",
    "<p>a<table><tr><td>t</td></tr></table>b</p>c",
    "<html><body>a</body>b</html>c<div>d</div>",
    "<body><div><body>x</body>y</div></body>z",
    "<p>a<html>b<head>c<body>d</head>e</html>f",
    "<html><head><title>T</title>junk<meta name=a></head><body>x</body></html>",
    "<html><head><foo>hidden</foo></head><body>b</body></html>",
    "<html><head><foo><body>gone</body></foo></head><p>q",
    "<html><head></head>  t<p>x",
    " \n x <html>y",
    "<!--c-->\n\n</x>\n<p>y",
    "<a href=x>1<a href=y>2</a>3",
    "<ul><li>a<li>b</ul><dl><dt>t<dd>d</dl>",
    "<table><tr><td>a<td>b<tr><td>c</table><table><caption>cap<tr><td>z</table>",
    "<font><table><tr><td>a</td></tr></table></font><center><b>x<center>y",
    "<div><b>x</div>y</b>z<table><tr><td>q</div>r</td></tr></table>",
    "<b><p>x</b>y</p>",
    # Tokenizer: HTML5 rules as libxml2 2.14 applies them.
    "<script><!--<script>x</script>y</script>z",
    "<body><script/>x</script>y<textarea/>a<b>b</b></textarea>c<title/>d</title>e",
    "<p>a\x00b</p>",
    "<!-->a<!--->b<!-- c --!>d<!---->e<! foo>f</ foo>g</>h<3 i<a<b>j",
    "<div>x<!-- unterminated",
    "<div>x<div class=\"y",
    "<p>a &amp; b &nbsp; &#160; &#x2019; &#128; &copy c &notin; &notit; &#0; &#xD800; &bogus; &amp</p>",
    "&#13;|&#x80;|&#x9f;|&#xFFFE;|&#1;|&ampx|&notin|&notinx|&AMP;|&Amp;",
    "<b>x\r\ny\rz</b>\r\n",
    "﻿﻿x",
    "<pre>\n  a  \n\n\n  b</pre><textarea>\n </textarea>",
    "<xmp><b>x</b></xmp><iframe><p>y</p></iframe><noscript><p>n</p></noscript><plaintext><b>p</b></plaintext>q",
    "<template><p>hidden</p><table><tr><td>shown</td></tr></table></template><ruby>a<rt>b</rt><rp>c</rp></ruby>",
    # html_to_text's own rules.
    "<div style=\"display:none\">h</div><div style=\"DISPLAY : None\">h2</div><div style=\"display:block\">v</div>",
    "<p style=\"display&#58;none\">x</p><ix:header><ix:hidden>h</ix:hidden></ix:header><span>s</span>",
    "<table><tr><th colspan=\"3\">Three Months Ended</th><th colspan=\"9\">Year</th></tr>"
    "<tr><td>$</td><td>(1,234</td><td>)</td><td>12</td><td>%</td><td>)%</td></tr>"
    "<tr><td>x</td><td colspan=\"2\">2024</td><td colspan=\" 2_0 \">As  of</td><td colspan=\"2.0\">Change</td>"
    "<td colspan=\"-3\">1999</td><td colspan=\"٣\">May</td></tr><tr><td></td><td> </td></tr></table>",
    "<table><tr><td>a \t b</td><td><span>c</span>d<!--x-->e</td></tr></table>",
    "<p>Table of Contents</p><p>12</p><p>1234</p><p>x</p>\n\n\n\n<p>TABLE   OF CONTENTS</p>",
    "<div>  TABLE of contents  </div><div>٣</div>end",
    "<p>a b\x85c\x1cd  e</p>",
    "<h1>A</h1><h2>B</h2><h5>C</h5><li>D</li>E<br>F<tr>G</tr>",
]

EDGE_LABEL_HEAD = ('<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" '
                   'xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:dei="http://xbrl.sec.gov/dei/2024" '
                   'xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12"><body>'
                   '<div style="display:none"><ix:header><ix:resources>'
                   '<xbrli:context id="c1"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193'
                   '</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2025-09-28</xbrli:startDate>'
                   '<xbrli:endDate>2026-06-27</xbrli:endDate></xbrli:period></xbrli:context>'
                   '</ix:resources></ix:header></div>')


def _label_case(type_, focus, year, end_html):
    return (EDGE_LABEL_HEAD
            + f'<ix:nonNumeric name="dei:DocumentType" contextRef="c1">{type_}</ix:nonNumeric>'
            + f'<ix:nonNumeric name="dei:DocumentFiscalPeriodFocus" contextRef="c1">{focus}</ix:nonNumeric>'
            + f'<ix:nonNumeric name="dei:DocumentFiscalYearFocus" contextRef="c1">{year}</ix:nonNumeric>'
            + end_html + "</body></html>")


EDGE_LABELS = [
    ("10-Q", _label_case("10-Q", "Q3", "2026",
                         '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1" format="ixt:date-monthname-day-year-en">June 27, 2026</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026",
                         '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1">2026-06-27</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026",
                         '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1" format="ixt:date-monthname-day-year-en">June&nbsp;27, 2026</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026",
                         '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1" format="ixt:date-month-day-year">06/27/2026</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q4", "2026",
                         '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1">2026-06-27</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026",
                         '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1" continuedAt="x">2026-06-27</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026",
                         '<s><ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1">2026-06-27</ix:nonNumeric></s>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026",
                         '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1">2026-06-27</ix:nonNumeric>'
                         '<ix:nonNumeric name="dei:DocumentType" contextRef="c1">10-K</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026", '<!-- <ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1">x'
                         '</ix:nonNumeric> --><ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1">2026-06-27</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026", '<script>"<ix:nonNumeric name=\'dei:DocumentPeriodEndDate\'>"</script>'
                         '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1"><![CDATA[2026-06-27]]></ix:nonNumeric>')),
    ("10-K", _label_case("10-K", "FY", "2026",
                         '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1">2026-06-27</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026", '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1" '
                         'format="ixt:date-monthname-day-year-en">Jun 27, 2026</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026", '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1" '
                         'format="ixt:date-monthname-day-year-en">June 27, 2026 x</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026", '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1" '
                         'format="ixt:date-monthname-day-year-en">June <b>27</b>, 2026</ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "2026", '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1">2026-06-27'
                         '<ix:exclude>x</ix:exclude></ix:nonNumeric>')),
    ("10-Q", _label_case("10-Q", "Q3", "&#50;026", '<ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="c1">'
                         '2026-06-27</ix:nonNumeric>')),
]


def edge(args) -> int:
    texts = [{"html": html, "text": parse.html_to_text(html)} for html in EDGE_HTML]
    labels = [{"form": form, "report_date": "2026-06-27", "cik": 320193, "html": html,
               "label": ingest.fiscal_label_for(form, date(2026, 6, 27), source_html=html, cik=320193)}
              for form, html in EDGE_LABELS]
    payload = {"generated_by": "scripts/fa_ingest_html_parity.py edge", "python": sys.version.split()[0],
               "html_to_text": texts, "fiscal_label": labels}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"html_to_text": len(texts), "fiscal_label": len(labels),
                      "labels": [row["label"] for row in labels]}))
    return 0


# --------------------------------------------------------------------- fuzz --

FUZZ_TAGS = ("p div span b i u s font center table tr td th thead tbody tfoot caption colgroup col li ul ol dl dt dd "
             "h1 h2 h3 h4 h5 a br hr img meta link title head body html script style textarea pre xmp iframe "
             "noscript noembed noframes template rt rp ruby form select option optgroup strike del address blockquote "
             "fieldset legend frameset frame object embed wbr section listing ix:header ix:nonnumeric ix:exclude "
             "xbrli:context xbrli:entity xbrli:period foo svg math plaintext").split()
FUZZ_WORDS = ("Item 1A Risk Factors | Three Months Ended | Year Ended | 2024 | 12 | 1,234 | (5 | ) | % | $ | "
              "Table of Contents | table  of contents | TABLE OF CONTENTS | Change | As of | 7 | 123 | 1234 | "
              "x | Months | ended |   | \t | \r\n | \r | \n | \n\n\n |   | \x85 | \x0c | \x00 | 　 | "
              "&amp; | &nbsp; | &#160; | &#x2019; | &#128; | &copy | &notin; | &bogus; | & | &# | &#x | < | > | "
              "<3 | </> | </ x> | ٣ | ﻿ | ſtable | café | \U0001F600").split(" | ")
FUZZ_ATTRS = ['style="display:none"', "style='DISPLAY : none'", "style=display:block", 'style="color:red"',
              'colspan="3"', "colspan=2", 'colspan=" 4 "', 'colspan="x"', 'colspan="-1"', 'colspan="1_0"',
              'name="dei:DocumentType"', 'contextRef="c1"', 'id="c1"', 'class="a b"', "nowrap", 'title="a&amp;b"',
              'title="&copy=1"', "title='x>y'", 'CLASS="u"', 'style="x" style="display:none"', 'a=', 'b= "q"',
              'xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"', 'format="ixt:date-monthname-day-year-en"']


def _fuzz_doc(rng) -> str:
    parts = []
    for _ in range(rng.randint(0, 70)):
        roll = rng.random()
        if roll < 0.30:
            tag = rng.choice(FUZZ_TAGS)
            tag = tag.upper() if rng.random() < 0.1 else tag
            attrs = " ".join(rng.sample(FUZZ_ATTRS, rng.randint(0, 3)))
            close = "/" if rng.random() < 0.08 else ""
            parts.append(f"<{tag}{' ' + attrs if attrs else ''}{close}>")
        elif roll < 0.50:
            parts.append(f"</{rng.choice(FUZZ_TAGS)}>")
        elif roll < 0.90:
            parts.append(" ".join(rng.choice(FUZZ_WORDS) for _ in range(rng.randint(1, 4))))
        elif roll < 0.95:
            parts.append(rng.choice(["<!-- c -->", "<!-->", "<!--->", "<!-- a --!>", "<!DOCTYPE html>",
                                     "<?xml version='1.0'?>", "<![CDATA[x<y]]>", "<! decl>", "<!-- open"]))
        else:
            parts.append(rng.choice(["\n", "  ", "\r\n\r\n", "\xa0"]))
    return "".join(parts)


def _soup_dump(html: str) -> str:
    """BeautifulSoup(html, "html.parser")'s tree as `fa_ingest::label_tree::dump_json` writes it."""
    from bs4 import BeautifulSoup, CData, NavigableString, Tag
    from bs4.element import RubyParenthesisString, RubyTextString, Script, Stylesheet, TemplateString

    kept = {"name", "id", "contextref", "format", "continuedat", "xsi:nil", "escape", "scheme"}
    special = (Script, Stylesheet, TemplateString, RubyTextString, RubyParenthesisString)
    out = []

    def walk(node):
        for child in node.children:
            if isinstance(child, Tag):
                attrs = [[key, value if isinstance(value, str) else " ".join(value)]
                         for key, value in child.attrs.items() if key in kept or key.startswith("xmlns:")]
                out.append(["S", child.name, attrs])
                walk(child)
                out.append(["E"])
            elif type(child) in (NavigableString, CData):
                out.append(["D", str(child), True])
            elif type(child) in special:
                out.append(["D", str(child), False])

    walk(BeautifulSoup(html, "html.parser"))
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def _fuzz_job(job) -> dict:
    seed, index = job
    import random
    html = _fuzz_doc(random.Random(f"{seed}-{index}"))
    row = {"index": index, "html": html, "events_sha256": sha256(events_json(html))}
    try:
        row["text_sha256"] = sha256(parse.html_to_text(html))
    except Exception as caught:  # noqa: BLE001 - recorded; Rust must agree it is an error
        row["text_error"] = type(caught).__name__
    try:
        row["tree_sha256"] = sha256(_soup_dump(html))
    except Exception as caught:  # noqa: BLE001
        row["tree_error"] = type(caught).__name__
    return row


def fuzz(args) -> int:
    jobs = [(args.seed, index) for index in range(args.n)]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(_fuzz_job, jobs, chunksize=64))
    write_jsonl(args.out, rows)
    print(json.dumps({"python": sys.version.split()[0], "cases": len(rows),
                      "text_errors": sum("text_error" in row for row in rows),
                      "tree_errors": sum("tree_error" in row for row in rows)}))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    docs = sub.add_parser("docs")
    docs.add_argument("--from", dest="source", type=Path, required=True)
    docs.add_argument("--out", type=Path, required=True)
    docs.add_argument("--cache", type=Path)
    run = sub.add_parser("python")
    run.add_argument("--docs", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--cache", type=Path)
    run.add_argument("--repeat", type=int, default=1)
    run.add_argument("--workers", type=int, default=1)
    run.add_argument("--events", action="store_true")
    run.add_argument("--no-label", action="store_true")
    cmp = sub.add_parser("compare")
    cmp.add_argument("--python", type=Path, required=True)
    cmp.add_argument("--rust", type=Path, required=True)
    cmp.add_argument("--docs", type=Path)
    cmp.add_argument("--manifest", type=Path, help="also check tests/golden/ingest/manifest-tier-m.json")
    dmp = sub.add_parser("dump")
    dmp.add_argument("--docs", type=Path, required=True)
    dmp.add_argument("--keys", required=True)
    dmp.add_argument("--dir", type=Path, required=True)
    dmp.add_argument("--cache", type=Path)
    edg = sub.add_parser("edge")
    edg.add_argument("--out", type=Path, required=True)
    fz = sub.add_parser("fuzz")
    fz.add_argument("--n", type=int, default=10000)
    fz.add_argument("--seed", type=int, default=56)
    fz.add_argument("--workers", type=int, default=4)
    fz.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    return {"docs": list_docs, "python": run_python, "compare": compare, "dump": dump, "edge": edge, "fuzz": fuzz}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
