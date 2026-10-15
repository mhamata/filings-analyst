"""Generate rust/fa-core/src/catalog.rs from the Python statement catalogue.

The analytics port reads line items (`fa.statements.LINE_ITEMS`: key,
statement, label, unit, aliases, optional) and the change-bridge components
(`fa.bridge.BRIDGES`) as data, exported once from Python so the alias tuples
and labels that every `DerivedFact` carries are byte-identical.

Run from the worktree root with the project interpreter:

    ../../../.venv/bin/python rust/fa-core/tests/data/gen_catalog.py

The output is deterministic; rerun it whenever `fa/statements.py` or
`fa/bridge.py` changes the catalogue (the analytics goldens fail otherwise).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from fa import bridge, statements  # noqa: E402

OUT = ROOT / "rust" / "fa-core" / "src" / "catalog.rs"


def lit(text: str) -> str:
    """A Rust string literal for `text` (non-ASCII as \\u{...} escapes)."""
    out = []
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif 32 <= ord(ch) < 127:
            out.append(ch)
        else:
            out.append(f"\\u{{{ord(ch):x}}}")
    return '"' + "".join(out) + '"'


def main() -> None:
    lines = [
        "//! Line-item catalogue and change-bridge components, generated from",
        "//! `fa/statements.py::LINE_ITEMS` and `fa/bridge.py::BRIDGES` by",
        "//! `rust/fa-core/tests/data/gen_catalog.py`. Do not edit by hand.",
        "//!",
        "//! `label_lower` is Python's `item.label.lower()`, computed by Python.",
        "",
        "/// One `fa.statements.LineItem` (the fields analytics reads).",
        "#[derive(Debug)]",
        "pub struct LineItem {",
        "    pub key: &'static str,",
        "    pub statement: &'static str,",
        "    pub label: &'static str,",
        "    pub label_lower: &'static str,",
        "    pub unit: &'static str,",
        "    pub aliases: &'static [&'static str],",
        "    pub optional: bool,",
        "    pub bridge: &'static str,",
        "}",
        "",
        "/// `fa.statements.STATEMENTS`.",
        f"pub const STATEMENTS: [&str; {len(statements.STATEMENTS)}] = ["
        + ", ".join(lit(s) for s in statements.STATEMENTS) + "];",
        "",
        "/// `fa.statements.LINE_ITEMS`, in catalogue order.",
        f"pub static LINE_ITEMS: [LineItem; {len(statements.LINE_ITEMS)}] = [",
    ]
    for item in statements.LINE_ITEMS:
        aliases = ", ".join(lit(a) for a in item.aliases)
        lines.append(
            f"    LineItem {{ key: {lit(item.key)}, statement: {lit(item.statement)}, label: {lit(item.label)}, "
            f"label_lower: {lit(item.label.lower())}, unit: {lit(item.unit)}, aliases: &[{aliases}], "
            f"optional: {'true' if item.optional else 'false'}, bridge: {lit(item.bridge)} }},")
    lines.append("];")
    lines.append("")
    lines.append("/// `fa.bridge.BRIDGES`: line -> components as `(component key, sign)`.")
    lines.append(f"pub static BRIDGES: [(&str, &[(&str, i64)]); {len(bridge.BRIDGES)}] = [")
    for line, spec in bridge.BRIDGES.items():
        components = ", ".join(f"({lit(key)}, {int(sign)})" for key, sign in spec["components"])
        lines.append(f"    ({lit(line)}, &[{components}]),")
    lines.append("];")
    lines.append("")
    OUT.write_text("\n".join(lines))
    print(f"wrote {OUT.relative_to(ROOT)}: {len(statements.LINE_ITEMS)} line items, {len(bridge.BRIDGES)} bridges")


if __name__ == "__main__":
    main()
