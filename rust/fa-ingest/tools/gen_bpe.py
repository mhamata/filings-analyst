#!/usr/bin/env python3
"""Vendor tiktoken's cl100k_base ranks and the pre-tokenizer character classes for rust/fa-ingest.

Writes two files:

- rust/fa-ingest/data/cl100k_base.bpe.gz: the 100,256 mergeable tokens in rank
  order, each as one length byte then the token bytes, gzip-compressed
  (mtime 0, so the output is reproducible). The source is the file tiktoken
  itself loads (the local tiktoken cache, or --ranks), checked against the
  sha256 tiktoken pins for it. Its lines are in rank order, so the vendored
  form is lossless: rust/fa-ingest/src/bpe.rs rebuilds the original file
  from it in a unit test and checks that sha256 again.
- rust/fa-ingest/src/bpe_tables.rs: the `\\p{L}`, `\\p{N}` and `\\s` classes
  of the cl100k pre-tokenizer pattern. tiktoken 0.14.0 compiles that pattern
  with fancy-regex 0.19.0 over regex-syntax 0.8.11, whose tables are
  Unicode 16.0.0 (the version strings are in the shipped extension). The
  classes are taken from this interpreter's unicodedata (Unicode 16.0.0) and,
  when --regex-syntax points at that crate's source, checked to be identical
  to the crate's own tables.

Run with the golden interpreter (CPython 3.14.6, tiktoken 0.14.0):

    .venv/bin/python rust/fa-ingest/tools/gen_bpe.py \\
        --regex-syntax ~/.cargo/registry/src/index.crates.io-*/regex-syntax-0.8.11
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

CRATE = Path(__file__).resolve().parents[1]
RANKS_URL = "https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken"
# tiktoken_ext/openai_public.py cl100k_base(expected_hash=...)
RANKS_SHA256 = "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"
PATTERN = (r"""'(?i:[sdmt]|ll|ve|re)|[^\r\n\p{L}\p{N}]?+\p{L}++|\p{N}{1,3}+| ?[^\s\p{L}\p{N}]++[\r\n]*+"""
           r"""|\s++$|\s*[\r\n]|\s+(?!\S)|\s""")
WHITE_SPACE = [(0x09, 0x0D), (0x20, 0x20), (0x85, 0x85), (0xA0, 0xA0), (0x1680, 0x1680), (0x2000, 0x200A),
               (0x2028, 0x2029), (0x202F, 0x202F), (0x205F, 0x205F), (0x3000, 0x3000)]
MAX = sys.maxunicode + 1


def tiktoken_cache_path() -> Path:
    """Where tiktoken.load.read_file_cached keeps the ranks file."""
    cache_dir = os.environ.get("TIKTOKEN_CACHE_DIR") or os.environ.get("DATA_GYM_CACHE_DIR") or \
        os.path.join(tempfile.gettempdir(), "data-gym-cache")
    return Path(cache_dir) / hashlib.sha1(RANKS_URL.encode()).hexdigest()


def ranges(pred) -> list[tuple[int, int]]:
    out, start = [], None
    for code in range(MAX):
        hit = not 0xD800 <= code <= 0xDFFF and pred(code)
        if hit and start is None:
            start = code
        elif not hit and start is not None:
            out.append((start, code - 1))
            start = None
    if start is not None:
        out.append((start, MAX - 1))
    return out


def merge(table: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Coalesce adjacent ranges (regex-syntax splits ranges around surrogates differently)."""
    out: list[tuple[int, int]] = []
    for lo, hi in sorted(table):
        if out and lo <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


_CHAR = r"'((?:\\u\{[0-9a-fA-F]+\}|\\.|[^\\']))'"
_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "0": "\0", "'": "'", '"': '"', "\\": "\\"}


def _rust_char(text: str) -> int:
    if text.startswith("\\u{"):
        return int(text[3:-1], 16)
    if text.startswith("\\"):
        return ord(_ESCAPES[text[1]])
    return ord(text)


def regex_syntax_table(source: Path, file: str, name: str) -> list[tuple[int, int]]:
    text = (source / "src" / "unicode_tables" / file).read_text(encoding="utf-8")
    body = re.search(rf"pub const {name}: &'static \[\(char, char\)\] = &\[(.*?)\];", text, re.S)
    if body is None:
        raise SystemExit(f"{name} not found in {file}")
    pairs = re.findall(rf"\({_CHAR}, {_CHAR}\)", body.group(1))
    return merge([(_rust_char(lo), _rust_char(hi)) for lo, hi in pairs])


def emit(out: list[str], name: str, table: list[tuple[int, int]]) -> None:
    out.append(f"pub(crate) static {name}: &[(u32, u32)] = &[")
    out.extend(f"    (0x{lo:04X}, 0x{hi:04X})," for lo, hi in table)
    out.append("];")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ranks", type=Path, default=None, help="cl100k_base.tiktoken (default: tiktoken's cache)")
    parser.add_argument("--regex-syntax", type=Path, default=None, help="regex-syntax 0.8.11 source to cross-check")
    options = parser.parse_args()

    ranks_path = options.ranks or tiktoken_cache_path()
    raw = ranks_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RANKS_SHA256:
        raise SystemExit(f"{ranks_path} is not tiktoken's cl100k_base file (sha256 differs)")
    packed = bytearray()
    for expected_rank, line in enumerate(raw.splitlines()):
        token_b64, rank = line.split()
        if int(rank) != expected_rank:
            raise SystemExit(f"rank {rank} out of order at line {expected_rank}")
        token = base64.b64decode(token_b64)
        if not 0 < len(token) < 256:
            raise SystemExit(f"token of length {len(token)} at rank {rank}")
        packed.append(len(token))
        packed += token
    tokens = expected_rank + 1
    compressed = gzip.compress(bytes(packed), compresslevel=9, mtime=0)
    data_path = CRATE / "data" / "cl100k_base.bpe.gz"
    data_path.parent.mkdir(exist_ok=True)
    data_path.write_bytes(compressed)

    letter = ranges(lambda c: unicodedata.category(chr(c)).startswith("L"))
    number = ranges(lambda c: unicodedata.category(chr(c)).startswith("N"))
    if options.regex_syntax:
        checks = (("general_category.rs", "LETTER", letter), ("general_category.rs", "NUMBER", number),
                  ("perl_space.rs", "WHITE_SPACE", WHITE_SPACE))
        for file, name, ours in checks:
            if regex_syntax_table(options.regex_syntax, file, name) != merge(ours):
                raise SystemExit(f"{name} differs from {options.regex_syntax.name}")

    out = [
        "// @generated by rust/fa-ingest/tools/gen_bpe.py; do not edit.",
        f"// CPython {sys.version.split()[0]}, Unicode {unicodedata.unidata_version}"
        + (f"; identical to {options.regex_syntax.name}" if options.regex_syntax else "") + ".",
        "// Ranges are inclusive and sorted.",
        f"// Pattern (tiktoken 0.14.0 cl100k_base): {PATTERN}",
        "",
        "/// sha256 of tiktoken's `cl100k_base.tiktoken` (the hash tiktoken pins).",
        f'pub const TIKTOKEN_FILE_SHA256: &str = "{RANKS_SHA256}";',
        "/// sha256 of the decompressed `data/cl100k_base.bpe.gz` (length byte + token bytes, rank order).",
        f'pub const PACKED_SHA256: &str = "{hashlib.sha256(packed).hexdigest()}";',
        "/// Mergeable tokens (ranks 0 .. TOKENS - 1).",
        f"pub(crate) const TOKENS: usize = {tokens};",
        "/// Bytes of the decompressed packed ranks.",
        f"pub(crate) const PACKED_LEN: usize = {len(packed)};",
        "/// `\\p{L}`.",
    ]
    emit(out, "LETTER", letter)
    out.append("/// `\\p{N}`.")
    emit(out, "NUMBER", number)
    out.append("/// `\\s` (`\\p{White_Space}`).")
    emit(out, "WHITE_SPACE", WHITE_SPACE)
    (CRATE / "src" / "bpe_tables.rs").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"wrote {data_path.relative_to(CRATE)} ({len(compressed):,} bytes, {tokens:,} tokens, "
          f"{len(packed):,} bytes packed) and src/bpe_tables.rs", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
