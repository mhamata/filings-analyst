"""Python oracle for the Rust EDGAR cache verifier (fa-ingest `cache`, fa-cache CLI).

The oracle is `fa.edgar_client.EdgarClient._read_cache` itself, unmodified.
Two harnesses run it:

* faithful: the real client with every side effect (lock files, legacy
  adoption writes, quarantine renames). Only for scratch copies; refused on
  the real cache.
* read-only: a subclass whose lock is a no-op, whose `_atomic_write` (only
  reached through `_adopt_legacy_cache`) records instead of writing, and whose
  `_quarantine_cache` records instead of renaming. `_read_cache`'s decision
  code is inherited untouched. Files are only opened for reading.

Both record the exception `_read_cache` caught (from `sys.exc_info()` inside
its except block) as a family: OSError, UnicodeDecodeError, JSONDecodeError,
ValueError:mismatch (its own "cache metadata does not match cached content")
or ValueError.

Usage (from the worktree root):
    python scripts/fa_cache_parity.py cases --out tests/golden/ingest/cache_read.json
    python scripts/fa_cache_parity.py seed --source CACHE --out-dir DIR [--n 240 --seed 58]
    python scripts/fa_cache_parity.py walk --cache DIR --out PY.jsonl [--faithful] [--jobs 8]
    python scripts/fa_cache_parity.py compare --python PY.jsonl --rust RS.jsonl [--labels DIR/labels.jsonl]
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fa.edgar_client import EdgarClient  # noqa: E402

REAL_CACHE = Path("/Users/zazu/Desktop/Projects/Stock Filing app/.cache/edgar")
SENTINEL_URL = "urn:fa-cache-parity:url-not-recoverable-from-the-entry"
MISMATCH = "cache metadata does not match cached content"
FORMAT = "fa-cache-read-cases-v1"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def exception_family(error: BaseException | None) -> str | None:
    if error is None:
        return None
    if isinstance(error, OSError):
        return "OSError"
    if isinstance(error, UnicodeDecodeError):
        return "UnicodeDecodeError"
    if isinstance(error, json.JSONDecodeError):
        return "JSONDecodeError"
    if isinstance(error, ValueError):
        return "ValueError:mismatch" if str(error) == MISMATCH else "ValueError"
    return type(error).__name__


class FaithfulClient(EdgarClient):
    """The real client; `_quarantine_cache` only notes the caught exception, then renames as usual."""

    def __init__(self, cache_dir: Path):  # noqa: D107 - no network session needed
        self.cache = Path(cache_dir)
        self.caught: BaseException | None = None
        self.quarantined = False
        self.adopted: dict | None = None

    def _quarantine_cache(self, path: Path) -> None:
        self.caught = sys.exc_info()[1]
        self.quarantined = True
        super()._quarantine_cache(path)

    def _adopt_legacy_cache(self, path: Path, url: str, content: bytes) -> dict:
        self.adopted = super()._adopt_legacy_cache(path, url, content)
        return self.adopted


class ReadOnlyClient(FaithfulClient):
    """Same decisions, no writes: no lock file, adoption and quarantine only recorded."""

    @staticmethod
    @contextlib.contextmanager
    def _cache_lock(path: Path):
        yield

    @staticmethod
    def _atomic_write(path: Path, content: bytes) -> None:
        return None

    def _quarantine_cache(self, path: Path) -> None:
        self.caught = sys.exc_info()[1]
        self.quarantined = True


def listed_url(cache: Path, name: str) -> str:
    """The URL a listed entry answers to: the sidecar's, when it hashes to the name."""
    sidecar = cache / f"{name}.meta.json"
    try:
        url = json.loads(sidecar.read_text(encoding="utf-8")).get("url")
        if isinstance(url, str) and sha256_hex(url.encode()) == name:
            return url
    except (OSError, ValueError, AttributeError, UnicodeError):
        pass
    return SENTINEL_URL


def run_one(client: FaithfulClient, cache: Path, name: str, url: str) -> dict:
    path = cache / name
    had_sidecar = (cache / f"{name}.meta.json").exists()
    result = client._read_cache(path, url)
    record: dict = {"key": name, "decision": None, "python_exception": exception_family(client.caught)}
    if result is not None:
        content, metadata = result
        record["decision"] = "accept" if had_sidecar else "adopt"
        record["size"] = len(content)
        record["content_sha256"] = sha256_hex(content)
        record["fetched_at"] = metadata["fetched_at"]
    else:
        record["decision"] = "quarantine" if client.quarantined else "miss"
    if (record["decision"] == "adopt") != (client.adopted is not None):
        raise SystemExit(f"adoption bookkeeping disagrees for {name}")
    return record


def entry_names(cache: Path) -> list[str]:
    names = set()
    for name in os.listdir(cache):
        base = name[: -len(".meta.json")] if name.endswith(".meta.json") else name
        if len(base) == 64 and all(c in "0123456789abcdef" for c in base):
            names.add(base)
    return sorted(names)


# ------------------------------------------------------------------- walk --

def walk(args) -> None:
    cache = Path(args.cache)
    if args.faithful and cache.resolve() == REAL_CACHE.resolve():
        raise SystemExit("refusing a faithful (writing) run on the real cache")
    names = entry_names(cache)
    started = time.perf_counter()

    def one(name: str) -> dict:
        client = (FaithfulClient if args.faithful else ReadOnlyClient)(cache)
        return run_one(client, cache, name, listed_url(cache, name))

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        records = list(pool.map(one, names, chunksize=64))
    seconds = time.perf_counter() - started
    with open(args.out, "w", encoding="utf-8") as out:
        for record in records:
            out.write(json.dumps(record, sort_keys=True) + "\n")
    counts = Counter(record["decision"] for record in records)
    print(json.dumps({"entries": len(records), "decisions": counts, "seconds": round(seconds, 3),
                      "harness": "faithful" if args.faithful else "read-only"}, sort_keys=True))


# ---------------------------------------------------------------- compare --

def compare(args) -> None:
    def load(path: str) -> dict[str, dict]:
        with open(path, encoding="utf-8") as handle:
            return {row["key"]: row for row in map(json.loads, handle)}

    python, rust = load(args.python), load(args.rust)
    labels = load(args.labels) if args.labels else {}
    mismatches = []
    for key in sorted(set(python) | set(rust)):
        left, right = python.get(key), rust.get(key)
        if left is None or right is None:
            mismatches.append({"key": key, "missing_in": "python" if left is None else "rust"})
            continue
        fields = ["decision", "python_exception"]
        if left["decision"] in ("accept", "adopt"):
            fields += ["size", "content_sha256", "fetched_at"]
        diff = {field: [left.get(field), right.get(field)] for field in fields if left.get(field) != right.get(field)}
        label = labels.get(key)
        if label and label.get("reason") and right.get("reason") != label["reason"]:
            diff["reason_vs_label"] = [label["reason"], right.get("reason")]
        if diff:
            mismatches.append({"key": key, **diff})
    decisions = Counter(row["decision"] for row in python.values())
    reasons = Counter(row.get("reason") for row in rust.values() if row.get("reason"))
    families = Counter(row.get("python_exception") for row in python.values() if row.get("python_exception"))
    summary = {"entries": len(python), "rust_entries": len(rust), "equal": len(python) - len(mismatches),
               "mismatches": len(mismatches), "python_decisions": decisions, "rust_reasons": reasons,
               "python_exceptions": families, "labelled": len(labels)}
    print(json.dumps(summary, sort_keys=True))
    for row in mismatches[:50]:
        print(json.dumps(row, sort_keys=True))
    if mismatches:
        raise SystemExit(1)


# ------------------------------------------------------------------ cases --

URL = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/index.json"
BODY = b'{"directory":{"item":[{"name":"aapl-20240928.htm","type":"text.gif"}]}}'
FETCHED = "2026-09-01T12:34:56.123456+00:00"


def sidecar(body: bytes = BODY, **overrides) -> dict:
    meta = {"url": URL, "fetched_at": FETCHED, "sha256": sha256_hex(body), "status": 200,
            "validators": {"content_type": "application/json"}}
    for key, value in overrides.items():
        if value is DROP:
            meta.pop(key, None)
        else:
            meta[key] = value
    return meta


DROP = object()


def dumps(meta) -> bytes:
    """`_write_cache`'s spelling."""
    return json.dumps(meta, sort_keys=True, separators=(",", ":")).encode("utf-8")


def text_with(field: str, raw_json_value: str, body: bytes = BODY) -> bytes:
    """A sidecar whose `field` is spelled exactly as `raw_json_value` (escapes kept)."""
    meta = sidecar(body)
    meta[field] = "@@RAW@@"
    return dumps(meta).replace(b'"@@RAW@@"', raw_json_value.encode("utf-8"))


def build_cases() -> list[dict]:
    good = dumps(sidecar())
    cases: list[dict] = []

    def case(case_id: str, label: str, *, content=BODY, meta=good, mtime_ns=None, url=URL):
        cases.append({"id": case_id, "label": label, "url": url, "content": content, "sidecar": meta,
                      "mtime_ns": mtime_ns})

    case("good", "accept")
    case("good_crlf_whitespace", "accept", meta=b"\r\n" + good.replace(b",", b",\r\n") + b"\r\n")
    case("good_extra_keys", "accept", meta=dumps(sidecar(extra={"a": [1, 2.5, None]})))
    case("good_flagged_legacy", "accept", meta=dumps(sidecar(adopted_legacy_entry=True)))
    case("good_empty_body", "accept", content=b"", meta=dumps(sidecar(b"")))
    case("body_truncated_half", "sha256_mismatch", content=BODY[: len(BODY) // 2])
    case("body_truncated_one_byte", "sha256_mismatch", content=BODY[:-1])
    case("body_extended", "sha256_mismatch", content=BODY + b"\n")
    case("body_emptied", "sha256_mismatch", content=b"")
    case("sidecar_truncated", "metadata_not_json", meta=good[: len(good) - 7])
    case("sidecar_empty", "metadata_not_json", meta=b"")
    case("sidecar_bom", "metadata_not_json", meta=b"\xef\xbb\xbf" + good)
    case("sidecar_utf16", "metadata_not_utf8", meta=good.decode().encode("utf-16"))
    case("sidecar_latin1_byte", "metadata_not_utf8", meta=good.replace(b"application", b"applicati\xe9n"))
    case("sidecar_utf8_surrogate_bytes", "metadata_not_utf8", meta=good.replace(b"application", b"\xed\xa0\x80"))
    case("sidecar_trailing_nul", "metadata_not_json", meta=good + b"\x00")
    case("sidecar_raw_cr_in_string", "metadata_not_json", meta=good.replace(b"application", b"appli\rcation"))
    case("sidecar_trailing_garbage", "metadata_not_json", meta=good + b"x")
    case("sidecar_big_int", "metadata_not_json", meta=text_with("extra", "1" * 4301))
    case("sidecar_array", "metadata_not_object", meta=b"[" + good + b"]")
    case("sidecar_null", "metadata_not_object", meta=b"null")
    case("sidecar_string", "metadata_not_object", meta=b'"' + URL.encode() + b'"')
    case("url_other", "url_mismatch", meta=dumps(sidecar(url=URL.replace("320193", "320194"))))
    case("url_missing", "url_mismatch", meta=dumps(sidecar(url=DROP)))
    case("url_number", "url_mismatch", meta=dumps(sidecar(url=320193)))
    case("url_escaped_slashes", "accept", meta=text_with("url", json.dumps(URL).replace("/", "\\/")))
    case("url_unicode_escapes", "accept", meta=text_with("url", '"' + "".join(f"\\u{ord(c):04x}" for c in URL) + '"'))
    case("url_duplicate_last_wins", "accept",
         meta=good.replace(b'{"fetched_at"', b'{"url":"https://example.invalid/","fetched_at"', 1))
    case("url_duplicate_last_wrong", "url_mismatch",
         meta=good[:-1] + b',"url":"https://example.invalid/"}')
    case("url_lone_surrogate", "url_mismatch", meta=text_with("url", json.dumps(URL)[:-1] + '\\ud800"'))
    case("status_404", "status_not_200", meta=dumps(sidecar(status=404)))
    case("status_float_200", "accept", meta=text_with("status", "200.0"))
    case("status_exponent_2e2", "accept", meta=text_with("status", "2e2"))
    case("status_long_float_200", "accept", meta=text_with("status", "200.00000000000000001"))
    case("status_true", "status_not_200", meta=text_with("status", "true"))
    case("status_string", "status_not_200", meta=dumps(sidecar(status="200")))
    case("status_missing", "status_not_200", meta=dumps(sidecar(status=DROP)))
    case("status_null", "status_not_200", meta=dumps(sidecar(status=None)))
    case("status_nan", "status_not_200", meta=text_with("status", "NaN"))
    case("status_list", "status_not_200", meta=dumps(sidecar(status=[200])))
    case("status_duplicate_last_404", "status_not_200", meta=good[:-1] + b',"status":404}')
    case("sha_uppercase", "sha256_mismatch", meta=dumps(sidecar(sha256=sha256_hex(BODY).upper())))
    case("sha_missing", "sha256_mismatch", meta=dumps(sidecar(sha256=DROP)))
    case("sha_of_other_body", "sha256_mismatch", meta=dumps(sidecar(sha256=sha256_hex(b"other"))))
    case("fetched_at_missing", "fetched_at_not_str", meta=dumps(sidecar(fetched_at=DROP)))
    case("fetched_at_number", "fetched_at_not_str", meta=dumps(sidecar(fetched_at=1756568743)))
    case("fetched_at_null", "fetched_at_not_str", meta=dumps(sidecar(fetched_at=None)))
    for case_id, label, value in [
        ("fetched_at_garbage", "fetched_at_invalid", '"yesterday"'),
        ("fetched_at_empty", "fetched_at_invalid", '""'),
        ("fetched_at_year_only", "fetched_at_invalid", '"2026"'),
        ("fetched_at_date_only", "accept", '"2026-09-01"'),
        ("fetched_at_naive", "accept", '"2026-09-01T12:00:00"'),
        ("fetched_at_zulu", "accept", '"2026-09-01T12:00:00Z"'),
        ("fetched_at_space_separator", "accept", '"2026-09-01 12:00:00+00:00"'),
        ("fetched_at_non_ascii_separator", "accept", '"2026-09-01\\u00e912:00"'),
        ("fetched_at_surrogate_separator", "accept", '"2026-09-01\\ud80012:00"'),
        ("fetched_at_surrogate_in_time", "fetched_at_invalid", '"2026-09-01T12:0\\ud800"'),
        ("fetched_at_two_surrogates", "fetched_at_invalid", '"2026-09-01\\ud800\\ud80012:00"'),
        ("fetched_at_astral_separator", "accept", '"2026-09-01\\ud83d\\ude0012:00"'),
        ("fetched_at_hour_24", "accept", '"2026-12-31T24:00:00"'),
        ("fetched_at_hour_24_minutes", "fetched_at_invalid", '"2026-12-31T24:00:01"'),
        ("fetched_at_offset_one_day", "fetched_at_invalid", '"2026-09-01T12:00:00+24:00"'),
        ("fetched_at_week_date", "accept", '"2026-W01-1T00:00"'),
        ("fetched_at_compact", "accept", '"20260901T123456"'),
        ("fetched_at_nanoseconds", "accept", '"2026-09-01T12:34:56.123456789+00:00"'),
        ("fetched_at_trailing_space", "fetched_at_invalid", '"2026-09-01T12:00:00 "'),
        ("fetched_at_feb_30", "fetched_at_invalid", '"2026-02-30"'),
        ("fetched_at_embedded_nul", "fetched_at_invalid", '"2026-09-01\\u0000"'),
    ]:
        case(case_id, label, meta=text_with("fetched_at", value))
    case("validators_nan", "accept", meta=text_with("validators", '{"content_length": NaN}'))
    case("validators_deep_nesting", "unsupported", meta=text_with("validators", "[" * 2100 + "]" * 2100))
    case("content_absent", "miss", content=None)
    case("content_and_sidecar_absent", "miss", content=None, meta=None)
    case("content_is_directory", "content_unreadable", content="directory")
    case("sidecar_is_directory", "metadata_unreadable", meta="directory")
    for index, mtime_ns in enumerate([1_756_568_743_000_000_000, 1_756_568_743_123_456_789, 1_756_568_743_999_999_700,
                                      1_756_568_743_000_000_500, 1_756_568_743_000_001_500, 86_400_000_000_123]):
        case(f"sidecar_absent_adopt_{index}", "adopt", meta=None, mtime_ns=mtime_ns)
    return cases


def materialize(directory: Path, name: str, content, meta, mtime_ns) -> None:
    body, sidecar_path = directory / name, directory / f"{name}.meta.json"
    for target, value in ((body, content), (sidecar_path, meta)):
        if value == "directory":
            target.mkdir()
        elif value is not None:
            target.write_bytes(value)
    if mtime_ns is not None and body.is_file():
        os.utime(body, ns=(mtime_ns, mtime_ns))


def run_case(case: dict, harness: type[FaithfulClient], listed: bool) -> dict:
    name = sha256_hex(case["url"].encode())
    with tempfile.TemporaryDirectory(prefix="fa-cache-case-") as scratch:
        directory = Path(scratch)
        materialize(directory, name, case["content"], case["sidecar"], case["mtime_ns"])
        url = listed_url(directory, name) if listed else case["url"]
        record = run_one(harness(directory), directory, name, url)
        if harness is FaithfulClient:
            leftovers = sorted(path.name.replace(name, "<key>") for path in directory.iterdir())
            record["files_after"] = [entry.split("-")[0] if ".corrupt-" in entry else entry for entry in leftovers]
    return record


def encode_file(value) -> dict:
    if value is None:
        return {"state": "absent"}
    if value == "directory":
        return {"state": "unreadable", "as": "directory"}
    try:
        return {"state": "bytes", "text": value.decode("utf-8")}
    except UnicodeDecodeError:
        return {"state": "bytes", "hex": value.hex()}


def cases(args) -> None:
    out = []
    for case in build_cases():
        faithful = run_case(case, FaithfulClient, listed=False)
        for harness, listed in ((FaithfulClient, True), (ReadOnlyClient, False), (ReadOnlyClient, True)):
            other = run_case(case, harness, listed)
            other.pop("files_after", None)
            same = {k: v for k, v in faithful.items() if k != "files_after"}
            if other != same:
                raise SystemExit(f"{case['id']}: {harness.__name__} listed={listed} disagrees: {other} vs {same}")
        expected_decision = case["label"] if case["label"] in ("accept", "adopt", "miss") else "quarantine"
        if case["label"] == "unsupported":
            expected_decision = faithful["decision"]
        if faithful["decision"] != expected_decision:
            message = f"{case['id']}: label {case['label']} but Python says {faithful['decision']}"
            if not args.lenient:
                raise SystemExit(message)
            print(message)
        out.append({
            "id": case["id"],
            "url": case["url"],
            "key": faithful["key"],
            "content": encode_file(case["content"]),
            "sidecar": encode_file(case["sidecar"]),
            "mtime_ns": case["mtime_ns"],
            "rust_expected": case["label"],
            "python": {k: faithful.get(k) for k in ("decision", "python_exception", "fetched_at", "files_after")},
        })
    document = {"format": FORMAT, "python": sys.version.split()[0],
                "source": "scripts/fa_cache_parity.py cases (EdgarClient._read_cache, faithful and read-only harnesses)",
                "cases": out}
    Path(args.out).write_text(json.dumps(document, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"cases": len(out), "decisions": Counter(c["python"]["decision"] for c in out)}, sort_keys=True))


# ------------------------------------------------------------------- seed --

VARIANTS = [
    "copy", "body_truncated_half", "body_truncated_one_byte", "body_extended", "sidecar_truncated",
    "sidecar_url_other", "status_404", "sha_uppercase", "fetched_at_dropped", "fetched_at_garbage",
    "sidecar_removed", "body_removed", "sidecar_bom", "sidecar_empty", "renamed_pair",
]


def seed(args) -> None:
    """Copies of real pairs (opened read-only) plus damaged variants, in a scratch directory."""
    source, out_dir = Path(args.source), Path(args.out_dir)
    if out_dir.resolve() == source.resolve() or source.resolve() in out_dir.resolve().parents:
        raise SystemExit("the seed directory must be outside the source cache")
    out_dir.mkdir(parents=True, exist_ok=False)
    rng = random.Random(args.seed)
    names = [n for n in entry_names(source) if (source / f"{n}.meta.json").is_file() and (source / n).is_file()]
    by_kind: dict[str, list[str]] = {}
    for name in names:
        url = json.loads((source / f"{name}.meta.json").read_text(encoding="utf-8"))["url"]
        kind = ("companyfacts" if "/companyfacts/" in url else "submissions" if "/submissions/" in url
                else "index" if url.endswith("/index.json") else "search" if "efts.sec.gov" in url
                else "body" if "/Archives/" in url else "other")
        by_kind.setdefault(kind, []).append(name)
    picks = []
    for kind, members in sorted(by_kind.items()):
        quota = max(2, args.n * len(members) // len(names))
        picks += rng.sample(members, min(quota, len(members)))
    legacy = [n for n in entry_names(source) if not (source / f"{n}.meta.json").exists()]
    labels = []
    for index, name in enumerate(picks):
        variant = VARIANTS[index % len(VARIANTS)]
        body = (source / name).read_bytes()
        meta = json.loads((source / f"{name}.meta.json").read_text(encoding="utf-8"))
        url = meta["url"] if variant == "copy" else f"{meta['url']}#fa-seed-{index}-{variant}"
        meta["url"] = url
        key = sha256_hex(url.encode())
        meta["sha256"] = sha256_hex(body)
        reason, decision = None, "accept"
        if variant == "body_truncated_half":
            body, reason = body[: len(body) // 2], "sha256_mismatch"
        elif variant == "body_truncated_one_byte":
            body, reason = body[:-1], "sha256_mismatch"
        elif variant == "body_extended":
            body, reason = body + b"\n", "sha256_mismatch"
        elif variant == "sidecar_url_other":
            meta["url"], reason = url + "x", "url_mismatch"
        elif variant == "status_404":
            meta["status"], reason = 404, "status_not_200"
        elif variant == "sha_uppercase":
            meta["sha256"], reason = meta["sha256"].upper(), "sha256_mismatch"
        elif variant == "fetched_at_dropped":
            meta.pop("fetched_at")
            reason = "fetched_at_not_str"
        elif variant == "fetched_at_garbage":
            meta["fetched_at"], reason = "not a time", "fetched_at_invalid"
        elif variant == "renamed_pair":
            key, reason = sha256_hex(f"{url}#renamed".encode()), "url_mismatch"
        meta_bytes = dumps(meta)
        if variant == "sidecar_truncated":
            meta_bytes, reason = meta_bytes[: len(meta_bytes) * 2 // 3], "metadata_not_json"
        elif variant == "sidecar_bom":
            meta_bytes, reason = b"\xef\xbb\xbf" + meta_bytes, "metadata_not_json"
        elif variant == "sidecar_empty":
            meta_bytes, reason = b"", "metadata_not_json"
        if reason:
            decision = "quarantine"
        if variant != "body_removed":
            (out_dir / key).write_bytes(body)
        else:
            decision = "miss"
        if variant != "sidecar_removed":
            (out_dir / f"{key}.meta.json").write_bytes(meta_bytes)
        else:
            decision = "adopt"
        labels.append({"key": key, "source_key": name, "variant": variant, "decision": decision, "reason": reason})
    for name in legacy[: args.legacy]:
        shutil.copyfile(source / name, out_dir / name)
        shutil.copystat(source / name, out_dir / name)
        labels.append({"key": name, "source_key": name, "variant": "legacy_copy", "decision": "adopt", "reason": None})
    with open(out_dir.parent / f"{out_dir.name}-labels.jsonl", "w", encoding="utf-8") as handle:
        for label in labels:
            handle.write(json.dumps(label, sort_keys=True) + "\n")
    size = sum(path.stat().st_size for path in out_dir.iterdir())
    print(json.dumps({"entries": len(labels), "bytes": size, "variants": Counter(l["variant"] for l in labels),
                      "decisions": Counter(l["decision"] for l in labels)}, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["cases", "seed", "walk", "compare"])
    parser.add_argument("--out")
    parser.add_argument("--out-dir")
    parser.add_argument("--source", default=str(REAL_CACHE))
    parser.add_argument("--cache")
    parser.add_argument("--faithful", action="store_true")
    parser.add_argument("--lenient", action="store_true", help="cases: report label disagreements instead of stopping")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--n", type=int, default=240)
    parser.add_argument("--legacy", type=int, default=3)
    parser.add_argument("--seed", type=int, default=58)
    parser.add_argument("--python")
    parser.add_argument("--rust")
    parser.add_argument("--labels")
    args = parser.parse_args()
    {"cases": cases, "seed": seed, "walk": walk, "compare": compare}[args.command](args)


if __name__ == "__main__":
    main()
