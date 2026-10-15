#!/usr/bin/env python3
"""Section split and chunking parity, timing and BPE fuzzing: Python vs rust/fa-ingest (slices 5.4, 5.5).

The Rust side is `fa-split-chunk-cli` (rust/fa-ingest-cli/src/bin/). Both
sides read the same text files, `<texts>/<key>.text.txt`, which hold Python's
`fa.parse.html_to_text` output (HTML to text is slice 5.6, so Rust is fed
text, not HTML). Python results come from the real functions through
scripts/capture_ingest_golden.py (`doc_sections`, `splitter`, `digest`,
`section_full`), so the digests are the tier M manifest's.

    python scripts/fa_ingest_chunk_parity.py docs     --out DOCS.jsonl          # cached 10-K/10-Q/ex99 bodies of the 20 tier M issuers
    python scripts/fa_ingest_chunk_parity.py text     --docs DOCS.jsonl --texts DIR --out LABELED.jsonl [--workers 4]
    python scripts/fa_ingest_chunk_parity.py run      --docs LABELED.jsonl --texts DIR --out PY.jsonl [--repeat 3]
    fa-split-chunk-cli run --docs LABELED.jsonl --texts DIR --out RS.jsonl --repeat 3
    python scripts/fa_ingest_chunk_parity.py compare  --python PY.jsonl --rust RS.jsonl
    python scripts/fa_ingest_chunk_parity.py fuzz-bpe --n N --seed S --out CASES.jsonl [--texts DIR]
    fa-split-chunk-cli fuzz-bpe --input CASES.jsonl

`docs` reads only the read-only EDGAR cache (submissions, 8-K index files and
bodies already fetched; nothing is fetched). Timings cover the split call and
the `split_filing` call with the text already in memory, one core, median of
`--repeat` runs per document.
"""
from __future__ import annotations

import argparse
import functools
import json
import random
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import capture_ingest_golden as cig  # noqa: E402  (offline client, read-only cache reader, canonical form)
from fa import ingest, parse  # noqa: E402
from fa.chunking import _encoding  # noqa: E402  (the tiktoken cl100k_base encoding the chunker uses)

PRIMARY_FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A")
DOC_FIELDS = tuple(cig.DocSource.__dataclass_fields__)


def text_path(texts: Path, key: str) -> Path:
    return texts / f"{key}.text.txt"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows) -> None:
    with path.open("w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


# --------------------------------------------------------------------- docs --

def list_documents(args) -> int:
    """Every cached body the ingest would parse for the 20 tier M issuers."""
    cache_dir = args.cache or cig.default_cache_dir()
    manifest = json.loads(cig.MANIFEST_M.read_text())
    in_manifest = {source["key"] for source in manifest["sources"] if source["kind"] == "document"}
    client = cig.OfflineEdgarClient(functools.partial(cig.read_cache, cache_dir))

    def cached(url: str) -> bool:
        return (cache_dir / cig.url_sha256(url)).is_file()

    docs, skipped = [], {"primary_not_cached": 0, "index_not_cached": 0, "no_exhibit": 0, "exhibit_not_cached": 0}
    for company in manifest["inputs"]["companies"]:
        cik = company["cik"]
        for filing in client.iter_filings(cik, ingest.INGEST_FORMS):
            form, accession = filing["form"], filing["accession"]
            if form in PRIMARY_FORMS:
                filename, doc_type = filing["primary_doc"], "primary"
                if not cached(client.document_url(cik, accession, filename)):
                    skipped["primary_not_cached"] += 1
                    continue
            elif form == "8-K" and "2.02" in (filing["items"] or ""):
                if not cached(cig.index_url(cik, accession)):
                    skipped["index_not_cached"] += 1
                    continue
                filename, doc_type = client.find_press_release(cik, accession), "ex99"
                if filename is None:
                    skipped["no_exhibit"] += 1
                    continue
                if not cached(client.document_url(cik, accession, filename)):
                    skipped["exhibit_not_cached"] += 1
                    continue
            else:
                continue
            key = cig.doc_key(accession, filename)
            docs.append({"key": key, "url": client.document_url(cik, accession, filename), "cik": cik,
                         "ticker": company["ticker"], "company": company["company"],
                         "fiscal_year_end": company["fiscal_year_end"], "accession": accession, "filename": filename,
                         "doc_type": doc_type, "form": form, "filing_date": filing["filing_date"],
                         "report_date": filing["report_date"], "in_tier_m": key in in_manifest})
    write_jsonl(args.out, docs)
    print(json.dumps({"documents": len(docs), "in_tier_m": sum(doc["in_tier_m"] for doc in docs), **skipped}))
    return 0


# --------------------------------------------------------------------- text --

def _text_job(job: tuple[dict, str, str]) -> dict:
    record, cache_dir, texts = job
    doc = cig.DocSource(**{field: record[field] for field in DOC_FIELDS if field in record})
    raw = cig.read_cache(Path(cache_dir), doc.url)
    html = raw.decode("utf-8", errors="replace")  # EdgarClient.document
    out = {**record, "html_bytes": len(raw)}
    try:
        text = parse.html_to_text(html)
        label = cig.doc_fiscal_label(doc, html)
    except Exception as caught:  # noqa: BLE001 - recorded, the document is then left out
        return {**out, "error": f"{type(caught).__name__}: {caught}"}
    path = text_path(Path(texts), doc.key)
    encoded = text.encode("utf-8")
    if path.exists():
        if path.read_bytes() != encoded:
            return {**out, "error": "existing text file differs from html_to_text"}
    else:
        path.write_bytes(encoded)
    return {**out, "fiscal_label": label, "text_bytes": len(encoded), "text_sha256": cig.sha256_text(text)}


def make_texts(args) -> int:
    cache_dir = args.cache or cig.default_cache_dir()
    args.texts.mkdir(parents=True, exist_ok=True)
    records = read_jsonl(args.docs)
    jobs = [(record, str(cache_dir), str(args.texts)) for record in records]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(_text_job, jobs, chunksize=4))
    write_jsonl(args.out, [result for result in results if "error" not in result])
    errors = [result for result in results if "error" in result]
    for result in errors:
        print(f"skipped {result['key']}: {result['error']}", file=sys.stderr)
    print(json.dumps({"documents": len(results), "texts": len(results) - len(errors), "errors": len(errors),
                      "html_mb": round(sum(r["html_bytes"] for r in results) / 1e6, 1),
                      "text_mb": round(sum(r.get("text_bytes", 0) for r in results) / 1e6, 1)}))
    return 0


# ---------------------------------------------------------------------- run --

def split_result(doc, sections) -> dict:
    return {"fn": "split_press_release" if doc.doc_type == "ex99" else "split_items", "count": len(sections),
            "sha256": cig.digest([cig.section_full(section) for section in sections]),
            "labels": [section.label for section in sections]}


def run_python(args) -> int:
    splitter = cig.splitter()
    records = read_jsonl(args.docs)
    totals = {"documents": 0, "text_bytes": 0, "split_s": 0.0, "chunk_s": 0.0, "total_s": 0.0}
    with args.out.open("w", encoding="utf-8") as out:
        for record in records:
            doc = cig.DocSource(**{field: record[field] for field in DOC_FIELDS if field in record})
            text = text_path(args.texts, doc.key).read_bytes().decode("utf-8")
            splits, chunks_times, both, first = [], [], [], None
            for _ in range(max(1, args.repeat)):
                started = time.perf_counter()
                sections = cig.doc_sections(doc, text)
                split_seconds = time.perf_counter() - started
                started = time.perf_counter()
                try:
                    documents, error = splitter.split_filing(
                        sections, company=doc.company, form=doc.form, report_date=doc.report_date,
                        filing_date=doc.filing_date, fiscal_label=record.get("fiscal_label")), None
                except Exception as caught:  # noqa: BLE001 - the error class is the result
                    documents, error = None, type(caught).__name__
                chunk_seconds = time.perf_counter() - started
                splits.append(split_seconds)
                chunks_times.append(chunk_seconds)
                both.append(split_seconds + chunk_seconds)
                if first is None:
                    if error:
                        chunking = {"error": error}
                    else:
                        rows = [{**{field: item.metadata[field] for field in cig.CHUNK_FIELDS},
                                 "content": item.page_content} for item in documents]
                        chunking = {"count": len(rows), "sha256": cig.digest(rows),
                                    "tokens": sum(row["token_count"] for row in rows)}
                    first = (split_result(doc, sections), chunking)
            row = {"key": doc.key, "text_bytes": len(text.encode("utf-8")), "split": first[0], "chunking": first[1],
                   "split_s": statistics.median(splits), "chunk_s": statistics.median(chunks_times),
                   "total_s": statistics.median(both)}
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            totals["documents"] += 1
            totals["text_bytes"] += row["text_bytes"]
            for key in ("split_s", "chunk_s", "total_s"):
                totals[key] += row[key]
    megabytes = totals["text_bytes"] / 1e6
    print(json.dumps({**{key: round(value, 3) if isinstance(value, float) else value for key, value in totals.items()},
                      "text_mb": round(megabytes, 1), "s_per_mb": round(totals["total_s"] / max(megabytes, 1e-9), 4),
                      "repeat": args.repeat, "python": sys.version.split()[0]}), file=sys.stderr)
    return 0


def compare(args) -> int:
    python = {row["key"]: row for row in read_jsonl(args.python)}
    rust = {row["key"]: row for row in read_jsonl(args.rust)}
    meta = {row["key"]: row for row in read_jsonl(args.docs)} if args.docs else {}
    if python.keys() != rust.keys():
        print(f"key sets differ: python only {len(python.keys() - rust.keys())}, rust only {len(rust.keys() - python.keys())}")
    keys = sorted(python.keys() & rust.keys())
    counts = {"documents": len(keys), "split_equal": 0, "chunking_equal": 0, "python_errors": 0}
    mismatches = []
    for key in keys:
        for group, field in (("split", "split_equal"), ("chunking", "chunking_equal")):
            if python[key][group] == rust[key][group]:
                counts[field] += 1
            else:
                mismatches.append(f"{group}/{key}: python {python[key][group]} rust {rust[key][group]}")
        counts["python_errors"] += "error" in python[key]["chunking"]
    print(json.dumps(counts))
    for line in mismatches[:40]:
        print("MISMATCH", line)

    def side(rows: dict, name: str) -> dict:
        text_mb = sum(rows[key]["text_bytes"] for key in keys) / 1e6
        html_mb = sum(meta[key]["html_bytes"] for key in keys) / 1e6 if meta else None
        total = sum(rows[key]["total_s"] for key in keys)
        per_doc = sorted(rows[key]["total_s"] for key in keys)
        return {"side": name, "split_s": round(sum(rows[key]["split_s"] for key in keys), 3),
                "chunk_s": round(sum(rows[key]["chunk_s"] for key in keys), 3), "total_s": round(total, 3),
                "text_mb": round(text_mb, 1), "s_per_text_mb": round(total / max(text_mb, 1e-9), 4),
                "html_mb": round(html_mb, 1) if html_mb else None,
                "s_per_html_mb": round(total / html_mb, 4) if html_mb else None,
                "median_doc_s": round(statistics.median(per_doc), 5) if per_doc else None}

    py, rs = side(python, "python"), side(rust, "rust")
    print(json.dumps(py))
    print(json.dumps(rs))
    if rs["total_s"]:
        ratios = sorted(python[key]["total_s"] / max(rust[key]["total_s"], 1e-9) for key in keys)
        print(json.dumps({"speedup_total": round(py["total_s"] / rs["total_s"], 1),
                          "speedup_split": round(py["split_s"] / max(rs["split_s"], 1e-9), 1),
                          "speedup_chunk": round(py["chunk_s"] / max(rs["chunk_s"], 1e-9), 1),
                          "per_document_speedup_median": round(statistics.median(ratios), 1),
                          "per_document_speedup_min": round(ratios[0], 1)}))
    return 1 if mismatches else 0


# ----------------------------------------------------------------- fuzz-bpe --

_POOLS = [
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "0123456789",
    " ", "  ", "\t", "\n", "\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x1f", "\x85", "\xa0", " ", "　", " ",
    ".,;:!?()[]{}$%&*+-/=<>@#^_`|~\"\\",
    "'s", "'t", "'re", "'ve", "'m", "'ll", "'d", "'S", "'LL", "'Ve", "'ſ", "'", "’s",
    "éüñçøåß", "ΑΒΓαβγ", "абвгд", "אבג", "عربى", "١٢٣٤", "日本語の文章", "收益项目", "한국어", "ไทย", "हिन्दी",
    "🧾📈🏦👍🏽", "́̈", "ǅǈ", "ⅠⅡⅢ½¾", "\U00010D4A\U00010D50", "\U0001E030", "‍​", "﻿",
    "<|endoftext|>", "<|fim_prefix|>", "<|fim_middle|>", "<|fim_suffix|>", "<|endofprompt|>", "<|", "|>",
]


def _random_text(rng: random.Random) -> str:
    parts = []
    for _ in range(rng.randint(1, 24)):
        pool = rng.choice(_POOLS)
        if len(pool) > 3 and rng.random() < 0.7:
            parts.append("".join(rng.choice(pool) for _ in range(rng.randint(1, 8))))
        elif rng.random() < 0.05:
            parts.append(chr(rng.choice([rng.randint(0x20, 0xD7FF), rng.randint(0xE000, 0x10FFFF)])))
        else:
            parts.append(pool * rng.randint(1, 3))
    return "".join(parts)


def fuzz_bpe(args) -> int:
    rng = random.Random(args.seed)
    windows: list[str] = []
    if args.texts:
        files = sorted(args.texts.glob("*.text.txt"))
        for path in rng.sample(files, min(len(files), 60)):
            text = path.read_text(encoding="utf-8")
            for _ in range(40):
                start = rng.randrange(max(1, len(text)))
                windows.append(text[start:start + rng.randint(1, 3000)])
    with args.out.open("w", encoding="utf-8") as out:
        for index in range(args.n):
            text = rng.choice(windows) if windows and index % 3 == 0 else _random_text(rng)
            try:
                ids = _encoding.encode(text)
            except ValueError:
                out.write(json.dumps({"text": text, "error": "ValueError"}, ensure_ascii=False) + "\n")
                continue
            out.write(json.dumps({"text": text, "ids": ids}, ensure_ascii=False) + "\n")
            if ids and index % 2 == 0:
                start = rng.randrange(len(ids))
                piece = ids[start:start + rng.randint(1, 60)]
                out.write(json.dumps({"decode": piece, "text": _encoding.decode(piece)}, ensure_ascii=False) + "\n")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    docs = sub.add_parser("docs")
    docs.add_argument("--out", type=Path, required=True)
    docs.add_argument("--cache", type=Path, default=None)
    text = sub.add_parser("text")
    text.add_argument("--docs", type=Path, required=True)
    text.add_argument("--texts", type=Path, required=True)
    text.add_argument("--out", type=Path, required=True)
    text.add_argument("--cache", type=Path, default=None)
    text.add_argument("--workers", type=int, default=4)
    run = sub.add_parser("run")
    run.add_argument("--docs", type=Path, required=True)
    run.add_argument("--texts", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--repeat", type=int, default=3)
    cmp = sub.add_parser("compare")
    cmp.add_argument("--python", type=Path, required=True)
    cmp.add_argument("--rust", type=Path, required=True)
    cmp.add_argument("--docs", type=Path, default=None, help="labelled docs (adds HTML MB to the timing summary)")
    fuzz = sub.add_parser("fuzz-bpe")
    fuzz.add_argument("--n", type=int, default=100000)
    fuzz.add_argument("--seed", type=int, default=1)
    fuzz.add_argument("--out", type=Path, required=True)
    fuzz.add_argument("--texts", type=Path, default=None, help="also sample windows of real filing text")
    args = parser.parse_args()
    return {"docs": list_documents, "text": make_texts, "run": run_python, "compare": compare,
            "fuzz-bpe": fuzz_bpe}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
