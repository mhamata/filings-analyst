"""Exports reproduced from one saved record's stored bytes (D7.8).

A memo (Markdown or HTML) comes from an ``investigation_version``, a table
(CSV with a BOM) from a version, pin or answer, and a cited answer (Markdown)
from an ``answer_snapshot``. They are built from the JSON shapes the browser
writes (``web/src/features/research``: investigationModels.ts, store.ts,
answerSnapshot.ts, economicSnapshot.ts), never from current data.

A *sourced claim* is a line stating a figure, an excerpt or an answer
sentence. Every one sits in an "Evidence" or "Answer" section and carries a
marker that resolves to a source entry with its document date (filed or
published) and the date it was captured. The author's own text (working view,
assumptions, open questions, reconsideration conditions, evidence
classifications) is printed only under "Author's judgment", and personal
notes only under "Private notes"; a client export omits both unless asked.
``fa.user_work.export_lint`` checks those rules on the rendered text.
"""
from __future__ import annotations

import csv
import html
import io
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

CLAIM_SECTIONS = ("Evidence", "Answer")
JUDGMENT_SECTION = "Author's judgment"
NOTES_SECTION = "Private notes"
SOURCES_SECTION = "Sources"
SECTIONS = ("question", "evidence", "judgment", "notes", "sources")
DEFAULT_INCLUDE = {"private": frozenset(SECTIONS), "client": frozenset({"question", "evidence", "sources"})}
CSV_COLUMNS = ("label", "value", "unit", "period", "period_end", "concept", "issuer", "form", "accession",
               "filed", "evidence_id", "captured_at", "derivation", "source_note")
# A team-space CSV export appends these to every row, after CSV_COLUMNS, so a saved file keeps the
# space, the sharer, the exact version and its review status at export (S9 F10).
SPACE_PROVENANCE_COLUMNS = ("space", "shared_by", "shared_by_short_id", "item_id", "item_sha256", "review_status",
                            "reviewed_by", "reviewed_by_short_id", "reviewed_at")
STANCE = {"supports": "Supporting", "challenges": "Opposing", "context": "Context"}
_ANSWER_MARKER = re.compile(r"\[([A-Za-z0-9][A-Za-z0-9:_-]{0,79})\]")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


class ExportError(ValueError):
    """The record cannot produce the requested export."""


# ------------------------------------------------------------- the model --

@dataclass
class Source:
    key: str
    title: str
    issuer: str | None = None
    form: str | None = None
    accession: str | None = None
    publisher: str | None = None
    document_date: str | None = None
    document_date_kind: str = "filed"
    period: str | None = None
    link: str | None = None
    captured_at: str | None = None
    evidence_id: str | None = None
    origin: str | None = None
    synthetic: bool = False
    input_keys: list[str] = field(default_factory=list)
    marker: str = ""


@dataclass
class Section:
    title: str
    kind: str  # "claims" | "judgment" | "plain"
    blocks: list[tuple[str, str]] = field(default_factory=list)  # ("h3"|"line"|"literal", text)


@dataclass
class Document:
    title: str
    header: list[str]
    sections: list[Section]
    sources: list[Source]
    include_sources: bool = True


class SourceRegistry:
    """Assigns one marker per distinct source, in order of first citation."""

    def __init__(self, keep_ids: bool = False) -> None:
        self.keep_ids = keep_ids
        self._by_key: dict[str, Source] = {}

    def add(self, source: Source) -> str:
        existing = self._by_key.get(source.key)
        if existing is not None:
            return existing.marker
        source.marker = source.evidence_id if self.keep_ids and source.evidence_id else f"S{len(self._by_key) + 1}"
        self._by_key[source.key] = source
        return source.marker

    def marker(self, key: str) -> str | None:
        source = self._by_key.get(key)
        return source.marker if source else None

    def sources(self) -> list[Source]:
        return list(self._by_key.values())


# ------------------------------------------------------------ text tools --

def md_text(text: Any) -> str:
    """One Markdown line of source or user text: HTML stays literal, brackets cannot pose as markers."""
    flat = re.sub(r"\s+", " ", str(text)).strip()
    flat = flat.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return flat.replace("[", "\\[").replace("]", "\\]")


def literal(text: str) -> str:
    """A dynamic fence keeps user text literal even when it contains its own fences."""
    length = max([3, *(len(run) + 1 for run in re.findall(r"`+", text))])
    fence = "`" * length
    return f"{fence}text\n{text}\n{fence}"


def number_text(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return str(value)
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    return repr(value) if isinstance(value, float) else str(value)


def safe_link(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    parts = urlsplit(value)
    return value if parts.scheme == "https" and parts.netloc and not parts.username and not parts.password else None


def _span(citation: dict) -> dict:
    span = citation.get("evidence_span")
    return span if isinstance(span, dict) else {}


def period_text(citation: dict) -> str | None:
    span = _span(citation)
    label = citation.get("period_label") or span.get("period_label") or citation.get("period")
    start = span.get("start_date") or citation.get("start_date")
    end = span.get("period_end") or citation.get("period_end")
    bounds = f"{start} to {end}" if start and end else f"ending {end}" if end else None
    if label and bounds:
        return f"{label} ({bounds})"
    return label or bounds


# ------------------------------------------------------- filing citations --

def _latest_input_date(citation: dict, by_id: dict[str, dict], seen: set[str]) -> str | None:
    dates = []
    for input_id in citation.get("inputs") or _span(citation).get("inputs") or []:
        key = str(input_id)
        if key in seen or key not in by_id:
            continue
        seen.add(key)
        parent = by_id[key]
        dates.append(parent.get("filed_date") or _latest_input_date(parent, by_id, seen))
    found = [date for date in dates if isinstance(date, str) and _DATE.match(date)]
    return max(found) if found else None


def citation_source(citation: dict, by_id: dict[str, dict], *, ticker: str, captured_at: str, origin: str,
                    synthetic: bool, scope: str) -> Source:
    evidence_id = str(citation.get("n"))
    filed = citation.get("filed_date")
    kind = "filed"
    if not filed:
        filed = _latest_input_date(citation, by_id, {evidence_id})
        kind = "filed (latest input filing)"
    inputs = [f"{scope}:{item}" for item in citation.get("inputs") or _span(citation).get("inputs") or [] if str(item) in by_id]
    return Source(key=f"{scope}:{evidence_id}", title=str(citation.get("header") or citation.get("metric") or "Filing evidence"),
                  issuer=citation.get("company") or citation.get("ticker") or ticker, form=citation.get("form"),
                  accession=citation.get("accession"), document_date=filed, document_date_kind=kind,
                  period=period_text(citation), link=safe_link(citation.get("source_url") or citation.get("url")),
                  captured_at=captured_at, evidence_id=evidence_id, origin=origin, synthetic=synthetic, input_keys=inputs)


def register_graph(registry: SourceRegistry, root_ids: list[str], by_id: dict[str, dict], **context: Any) -> None:
    """Register cited sources and, through their formulas, every input they rest on."""
    queue = list(root_ids)
    while queue:
        evidence_id = queue.pop(0)
        citation = by_id.get(evidence_id)
        if citation is None or registry.marker(f"{context['scope']}:{evidence_id}"):
            continue
        source = citation_source(citation, by_id, **context)
        registry.add(source)
        queue.extend(key.split(":", 1)[1] for key in source.input_keys)


def _claim_lines_for_citation(citation: dict, marker: str, input_markers: list[str]) -> list[str]:
    title = md_text(citation.get("header") or citation.get("metric") or "Filing evidence")
    period = period_text(citation)
    value = citation.get("value")
    tail = f" · {md_text(period)}" if period else ""
    if value is not None:
        unit = f" {md_text(citation.get('unit'))}" if citation.get("unit") else ""
        lines = [f"- {title}: {number_text(value)}{unit}{tail} [{marker}]"]
    else:
        lines = [f"- {title}: value unavailable in this source record{tail} [{marker}]"]
    formula = citation.get("formula") or _span(citation).get("formula")
    if formula:
        inputs = " ".join(f"[{item}]" for item in input_markers)
        lines.append(f"- Formula: {md_text(formula)}{f' · inputs {inputs}' if inputs else ''} [{marker}]")
    for excerpt in dict.fromkeys(text for text in (citation.get("snippet"), _span(citation).get("text")) if isinstance(text, str) and text):
        lines.append(f"- Excerpt: “{md_text(excerpt)}” [{marker}]")
    return lines


def pin_claims(pin: dict, registry: SourceRegistry, scope: str) -> list[str]:
    bundle = pin.get("bundle") or {}
    citations = [citation for citation in bundle.get("citations") or [] if isinstance(citation, dict)]
    by_id = {str(citation.get("n")): citation for citation in citations}
    context = {"ticker": pin.get("ticker") or "", "captured_at": pin.get("savedAt"), "synthetic": bool(bundle.get("is_synthetic")),
               "origin": f"saved source {pin.get('id')}", "scope": scope}
    register_graph(registry, list(by_id), by_id, **context)
    lines: list[str] = []
    for evidence_id, citation in by_id.items():
        source_key = f"{scope}:{evidence_id}"
        inputs = [registry.marker(f"{scope}:{item}") for item in citation.get("inputs") or _span(citation).get("inputs") or []]
        lines.extend(_claim_lines_for_citation(citation, registry.marker(source_key) or evidence_id, [item for item in inputs if item]))
    return lines


# ------------------------------------------------------------- answers --

def _answer_citations(answer: dict) -> dict[str, dict]:
    """Saved references by their own id; the first of any duplicate id is kept."""
    by_id: dict[str, dict] = {}
    for entry in answer.get("references") or []:
        citation = entry.get("citation") if isinstance(entry, dict) else None
        if isinstance(citation, dict):
            by_id.setdefault(str(citation.get("n")), citation)
    return by_id


def answer_claims(answer: dict, registry: SourceRegistry, scope: str) -> list[str]:
    """Each answer line is a sourced claim; its markers point at the saved references."""
    by_id = _answer_citations(answer)
    # Answer markers are matched without regard to case, as the browser does.
    folded = {key.upper(): key for key in reversed(list(by_id))}
    context = {"ticker": answer.get("ticker") or "", "captured_at": answer.get("savedAt"), "synthetic": bool(answer.get("isSynthetic")),
               "origin": f"saved answer {answer.get('id')}", "scope": scope}
    text = str(answer.get("text") or "")
    cited = [folded[match.upper()] for match in _ANSWER_MARKER.findall(text) if match.upper() in folded]
    register_graph(registry, list(dict.fromkeys(cited)), by_id, **context)
    return [_remap_markers(paragraph, registry, scope, folded) for paragraph in text.split("\n") if paragraph.strip()]


def _remap_markers(text: str, registry: SourceRegistry, scope: str, folded: dict[str, str]) -> str:
    """Escape the line, then restore each marker that resolves (renumbered when the registry renumbers)."""
    placeholders: list[str] = []

    def hold(match: re.Match) -> str:
        key = folded.get(match.group(1).upper())
        marker = registry.marker(f"{scope}:{key}") if key else None
        if marker is None:
            return match.group(0)
        placeholders.append(marker)
        return f"\u0000{len(placeholders) - 1}\u0000"

    escaped = md_text(_ANSWER_MARKER.sub(hold, text))
    return re.sub("\u0000(\\d+)\u0000", lambda match: f"[{placeholders[int(match.group(1))]}]", escaped)


# ------------------------------------------------------- economic releases --

def economic_claims(snapshot: dict, registry: SourceRegistry, scope: str) -> list[str]:
    release = snapshot.get("release") or {}
    provenance = snapshot.get("provenance") or {}
    published = release.get("published_date") or (release.get("published_at") or "")[:10] or None
    source = Source(key=f"{scope}:{release.get('id')}", title=str(release.get("title") or "Economic release"),
                    publisher=provenance.get("source"), document_date=published, document_date_kind="published",
                    period=release.get("reference_period_label"),
                    link=safe_link(release.get("release_url") or release.get("source_url")),
                    captured_at=snapshot.get("savedAt"), evidence_id=str(release.get("id")),
                    origin=f"saved economic release {snapshot.get('id')}", synthetic=bool(provenance.get("is_synthetic")))
    marker = registry.add(source)
    lines = []
    for reading in release.get("readings") or []:
        value = reading.get("value")
        shown = f"{number_text(value)} {md_text(reading.get('unit') or '')}".strip() if value is not None else "value unavailable"
        lines.append(f"- {md_text(release.get('title'))} · {md_text(reading.get('label'))}: {shown} · "
                     f"{md_text(release.get('reference_period_label'))} [{marker}]")
        if reading.get("source_excerpt"):
            lines.append(f"- Excerpt: “{md_text(reading['source_excerpt'])}” [{marker}]")
    return lines


# ------------------------------------------------------------------ memo --

def _attachment_kind(snapshot: dict) -> str:
    return {"pin": "Filing evidence", "answer": "Saved answer", "economic": "Economic release"}.get(snapshot.get("kind"), "Snapshot")


def _attachment_synthetic(snapshot: dict) -> bool:
    if snapshot.get("kind") == "pin":
        return bool(((snapshot.get("pin") or {}).get("bundle") or {}).get("is_synthetic"))
    if snapshot.get("kind") == "answer":
        return bool((snapshot.get("answer") or {}).get("isSynthetic"))
    return bool(((snapshot.get("economic") or {}).get("provenance") or {}).get("is_synthetic"))


def attachment_claims(attachment: dict, registry: SourceRegistry) -> list[str]:
    snapshot = attachment.get("snapshot") or {}
    scope = str(attachment.get("id"))
    if snapshot.get("kind") == "pin":
        return pin_claims(snapshot.get("pin") or {}, registry, scope)
    if snapshot.get("kind") == "answer":
        return answer_claims(snapshot.get("answer") or {}, registry, scope)
    if snapshot.get("kind") == "economic":
        return economic_claims(snapshot.get("economic") or {}, registry, scope)
    raise ExportError("This saved version holds an attachment kind the memo cannot render.")


def selected_attachments(content: dict, attachment_ids: list[str] | None) -> list[tuple[int, dict]]:
    attachments = [item for item in content.get("attachments") or [] if isinstance(item, dict)]
    numbered = list(enumerate(attachments, start=1))
    if attachment_ids is None:
        return numbered
    known = {str(item.get("id")) for item in attachments}
    missing = [item for item in attachment_ids if item not in known]
    if missing:
        raise ExportError("A selected attachment is not part of this saved version.")
    return [(index, item) for index, item in numbered if str(item.get("id")) in set(attachment_ids)]


def _judgment_section(content: dict, attachments: list[tuple[int, dict]]) -> Section:
    section = Section(JUDGMENT_SECTION, "judgment", [("line", "The author's own reasoning; not a sourced claim.")])
    for label, field_name in (("Working view", "workingView"), ("Assumptions", "assumptions"),
                              ("Open questions", "openQuestions"), ("What would make me reconsider", "reviewTriggers")):
        section.blocks += [("h3", label), ("literal", content.get(field_name) or "None recorded.")]
    section.blocks.append(("h3", "How the author classified the evidence"))
    for index, attachment in attachments:
        section.blocks.append(("line", f"Evidence {index}: {STANCE.get(attachment.get('stance'), 'Unclassified')}"))
    return section


def _notes_section(attachments: list[tuple[int, dict]]) -> Section:
    section = Section(NOTES_SECTION, "judgment", [("line", "Personal notes recorded with each attachment.")])
    for index, attachment in attachments:
        section.blocks += [("h3", f"Evidence {index}"), ("literal", attachment.get("note") or "None recorded.")]
    return section


def investigation_memo(version: dict, *, saved_at: str, audience: str, include: frozenset[str] | None = None,
                       attachment_ids: list[str] | None = None) -> Document:
    if audience not in DEFAULT_INCLUDE:
        raise ExportError("The audience must be private or client.")
    sections = include if include is not None else DEFAULT_INCLUDE[audience]
    content = version.get("content") or {}
    attachments = selected_attachments(content, attachment_ids)
    registry = SourceRegistry()
    title = content.get("title") or content.get("question") or "Untitled investigation"
    header = [f"Prepared from saved version {version.get('id')} · saved {version.get('createdAt')} · account copy recorded {saved_at}",
              f"{version.get('ticker')} · Investigation {version.get('investigationId')} · Update {version.get('generation')}"
              f" · Parent updates: {', '.join(version.get('parentVersionIds') or []) or 'None'}",
              "Audience: Private. Includes the author's judgment and private notes." if audience == "private"
              else "Audience: Client. The author's judgment and private notes are omitted unless named.",
              "Each sourced claim carries [S#] markers that resolve to the sources below, with document and capture dates."]
    built: list[Section] = []
    if "question" in sections:
        built.append(Section("Research question", "plain", [("literal", content.get("question") or "No question recorded.")]))
    if "evidence" in sections:
        evidence = Section("Evidence", "claims")
        for index, attachment in attachments:
            snapshot = attachment.get("snapshot") or {}
            synthetic = " · SYNTHETIC DEMO" if _attachment_synthetic(snapshot) else ""
            evidence.blocks.append(("h3", f"Evidence {index} · {_attachment_kind(snapshot)}{synthetic}"))
            evidence.blocks += [("line", line) for line in attachment_claims(attachment, registry)]
        built.append(evidence)
    if "judgment" in sections:
        built.append(_judgment_section(content, attachments))
    if "notes" in sections:
        built.append(_notes_section(attachments))
    if content.get("calendarPreparations"):
        built.append(Section("Not included", "plain", [("line", f"{len(content['calendarPreparations'])} calendar preparation(s) "
                                                                 "are retained in the saved version and are not rendered in this memo.")]))
    return Document(title=str(title), header=header, sections=built, sources=registry.sources(),
                    include_sources="sources" in sections)


def cited_answer(answer: dict, *, saved_at: str) -> Document:
    registry = SourceRegistry(keep_ids=True)
    claims = answer_claims(answer, registry, "answer")
    header = [f"Prepared from saved answer {answer.get('id')} · saved {answer.get('savedAt')} · account copy recorded {saved_at}",
              f"{answer.get('ticker')} · Question: {md_text(answer.get('question') or '')}",
              md_text(answer.get("trustLine") or ""),
              "SYNTHETIC DEMO ANSWER" if answer.get("isSynthetic") else "The answer keeps its citation markers; each resolves to a source below with its dates."]
    sections = [Section("Answer", "claims", [("line", line) for line in claims])]
    notes = [md_text(item) for item in answer.get("limitations") or []]
    if answer.get("sourceScope"):
        notes.append(f"Selected filing scope: {md_text(answer['sourceScope'])}")
    if notes:
        sections.append(Section("Limitations", "plain", [("line", note) for note in notes]))
    return Document(title=f"Cited answer · {answer.get('ticker')}", header=[line for line in header if line],
                    sections=sections, sources=registry.sources())


# ------------------------------------------------------------- rendering --

def _source_lines(source: Source, markers: dict[str, str]) -> list[str]:
    identity = " · ".join(md_text(part) for part in (source.issuer or source.publisher, source.form, source.accession) if part)
    lines = [f"[{source.marker}] {md_text(source.title)}{f' · {identity}' if identity else ''}"]
    lines.append(f"- Document date: {source.document_date or 'Unavailable'} ({source.document_date_kind})")
    if source.period:
        lines.append(f"- Period: {md_text(source.period)}")
    if source.publisher:
        lines.append(f"- Publisher: {md_text(source.publisher)}")
    inputs = [markers[key] for key in source.input_keys if key in markers]
    if inputs:
        lines.append("- Inputs: " + " ".join(f"[{item}]" for item in inputs))
    if source.link:
        lines.append(f"- Link: {source.link}")
    lines.append(f"- Captured: {source.captured_at or 'Unavailable'} ({md_text(source.origin or 'saved snapshot')})")
    if source.evidence_id:
        lines.append(f"- Evidence id: {md_text(source.evidence_id)}")
    if source.synthetic:
        lines.append("- SYNTHETIC DEMO SOURCE")
    return lines


def render_markdown(document: Document) -> str:
    out = [f"# {md_text(document.title)}", "", *[line for item in document.header for line in (item, "")]]
    for section in document.sections:
        out += [f"## {section.title}", ""]
        for kind, text in section.blocks:
            out += [f"### {md_text(text)}" if kind == "h3" else literal(text) if kind == "literal" else text, ""]
    if document.include_sources:
        markers = {source.key: source.marker for source in document.sources}
        out += [f"## {SOURCES_SECTION}", ""]
        for source in document.sources:
            out += [*_source_lines(source, markers), ""]
    return "\n".join(out).rstrip("\n") + "\n"


_HTML_STYLE = ("body{font:15px/1.5 system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;color:#111;background:#fff}"
               "pre{white-space:pre-wrap;background:#f4f4f4;padding:.5rem}.marker{font-weight:600}")


def _html_inline(markdown_line: str) -> str:
    """Escaped Markdown line to HTML: unescape our bracket escapes, link markers."""
    text = markdown_line.replace("\\[", "\u0001").replace("\\]", "\u0002")
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    escaped = html.escape(text, quote=False)
    linked = re.sub(r"\[([A-Za-z0-9][A-Za-z0-9:_-]{0,79})\]",
                    lambda match: f'<a class="marker" href="#src-{match.group(1)}">[{match.group(1)}]</a>', escaped)
    return linked.replace("\u0001", "&#91;").replace("\u0002", "&#93;")


def render_html(document: Document) -> str:
    out = ["<!doctype html>", '<html lang="en"><head><meta charset="utf-8">',
           f"<title>{html.escape(document.title)}</title><style>{_HTML_STYLE}</style></head><body>",
           f"<h1>{html.escape(document.title)}</h1>", *[f"<p>{_html_inline(line)}</p>" for line in document.header]]
    for section in document.sections:
        out.append(f"<section><h2>{html.escape(section.title)}</h2>")
        for kind, text in section.blocks:
            if kind == "h3":
                out.append(f"<h3>{html.escape(text)}</h3>")
            elif kind == "literal":
                out.append(f"<pre>{html.escape(text)}</pre>")
            elif text.startswith("- "):
                out.append(f"<ul><li>{_html_inline(text[2:])}</li></ul>")
            else:
                out.append(f"<p>{_html_inline(text)}</p>")
        out.append("</section>")
    if document.include_sources:
        markers = {source.key: source.marker for source in document.sources}
        out.append(f"<section><h2>{SOURCES_SECTION}</h2>")
        for source in document.sources:
            first, *fields = _source_lines(source, markers)
            out.append(f'<p id="src-{html.escape(source.marker)}">{_html_inline(first)}</p><ul>'
                       + "".join(f"<li>{_html_inline(item[2:])}</li>" for item in fields) + "</ul>")
        out.append("</section>")
    out.append("</body></html>")
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------- table --

def _csv_cell(value: Any) -> str:
    """Text a spreadsheet would run as a formula is kept literal with a leading apostrophe."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _is_derived(citation: dict) -> bool:
    return citation.get("derived") is True or citation.get("form") == "derived" or _span(citation).get("kind") == "derived_fact"


def _input_ids(citation: dict) -> list[str]:
    return [str(item) for item in citation.get("inputs") or _span(citation).get("inputs") or []]


@dataclass
class Derivation:
    """The filings a derived figure rests on, exactly as its saved snapshot records them."""
    filings: list[dict[str, Any]] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)

    @property
    def accessions(self) -> list[str]:
        return list(dict.fromkeys(str(item["accession"]) for item in self.filings if item.get("accession")))

    @property
    def latest_filed(self) -> str | None:
        dates = [str(item["filed"]) for item in self.filings if isinstance(item.get("filed"), str) and _DATE.match(item["filed"])]
        return max(dates) if dates else None


def derivation_of(citation: dict, by_id: dict[str, dict]) -> Derivation:
    """Follow the stored ``inputs`` (through derived inputs) to filed citations in the same
    snapshot, then the stored ``derivation_sources``; nothing is recomputed."""
    result, seen = Derivation(), {str(citation.get("n"))}

    def visit(current: dict) -> None:
        for input_id in _input_ids(current):
            if input_id in seen:
                continue
            seen.add(input_id)
            parent = by_id.get(input_id)
            if parent is None:
                result.missing_inputs.append(input_id)
            elif _is_derived(parent):
                visit(parent)
            else:
                result.filings.append({"accession": parent.get("accession"), "filed": parent.get("filed_date"),
                                       "form": parent.get("form")})
        for source in current.get("derivation_sources") or []:
            if isinstance(source, dict):
                result.filings.append({"accession": source.get("accession"), "filed": source.get("filed"),
                                       "form": source.get("form")})

    visit(citation)
    return result


def _derivation_text(citation: dict) -> str:
    """The rule and inputs as the saved snapshot states them."""
    span = _span(citation)
    parts = []
    formula = citation.get("formula") or span.get("formula")
    if formula:
        parts.append(f"formula: {formula}")
    elif citation.get("op") or span.get("op"):
        parts.append(f"operation: {citation.get('op') or span.get('op')}")
    if _input_ids(citation):
        parts.append("inputs: " + ", ".join(_input_ids(citation)))
    if citation.get("derived_from"):
        parts.append(f"derived from: {citation['derived_from']}")
    sources = [f"{item.get('form') or 'form unavailable'} {item.get('accession') or 'accession unavailable'} filed "
               f"{item.get('filed') or 'date unavailable'} ({item.get('start') or '?'} to {item.get('end') or '?'})"
               for item in citation.get("derivation_sources") or [] if isinstance(item, dict)]
    if sources:
        parts.append("sources: " + "; ".join(sources))
    return " | ".join(parts)


def _filing_columns(citation: dict, by_id: dict[str, dict]) -> dict[str, str]:
    """Accession, filed date, derivation and a note for anything the snapshot cannot supply."""
    if not _is_derived(citation):
        notes = [text for missing, text in ((not citation.get("accession"), "The saved source record has no accession."),
                                            (not citation.get("filed_date"), "The saved source record has no filed date."))
                 if missing]
        return {"accession": citation.get("accession") or "", "filed": citation.get("filed_date") or "",
                "derivation": "", "source_note": " ".join(notes)}
    derivation = derivation_of(citation, by_id)
    accessions = list(dict.fromkeys([*([citation["accession"]] if citation.get("accession") else []), *derivation.accessions]))
    dates = [date for date in (citation.get("filed_date"), derivation.latest_filed) if isinstance(date, str) and _DATE.match(date)]
    notes = []
    if derivation.missing_inputs:
        notes.append("Inputs not in the saved snapshot: " + ", ".join(derivation.missing_inputs) + ".")
    if not accessions:
        notes.append("Derived figure; the saved snapshot does not record the filings of its inputs.")
    elif not citation.get("filed_date"):
        notes.append("Derived figure: accessions are its inputs' filings; filed is the latest input filing date.")
    return {"accession": "; ".join(accessions), "filed": max(dates) if dates else "",
            "derivation": _derivation_text(citation), "source_note": " ".join(notes)}


def _citation_row(citation: dict, by_id: dict[str, dict], *, ticker: str, captured_at: str | None) -> dict[str, str]:
    span = _span(citation)
    filing = _filing_columns(citation, by_id)
    return {"label": _csv_cell(citation.get("header") or citation.get("metric")), "value": number_text(citation.get("value")),
            "unit": _csv_cell(citation.get("unit")), "period": _csv_cell(citation.get("period_label") or citation.get("period")),
            "period_end": _csv_cell(span.get("period_end") or citation.get("period_end")),
            "concept": _csv_cell(citation.get("concept") or span.get("concept") or citation.get("metric")),
            "issuer": _csv_cell(citation.get("company") or citation.get("ticker") or ticker),
            "form": _csv_cell(citation.get("form")), "accession": _csv_cell(filing["accession"]),
            "filed": _csv_cell(filing["filed"]), "evidence_id": _csv_cell(citation.get("n")),
            "captured_at": _csv_cell(captured_at), "derivation": _csv_cell(filing["derivation"]),
            "source_note": _csv_cell(filing["source_note"])}


def pin_rows(pin: dict) -> list[dict[str, str]]:
    citations = [citation for citation in ((pin.get("bundle") or {}).get("citations")) or [] if isinstance(citation, dict)]
    by_id = {str(citation.get("n")): citation for citation in citations}
    return [_citation_row(citation, by_id, ticker=pin.get("ticker") or "", captured_at=pin.get("savedAt"))
            for citation in citations if citation.get("value") is not None]


def answer_rows(answer: dict) -> list[dict[str, str]]:
    by_id = _answer_citations(answer)
    return [_citation_row(citation, by_id, ticker=answer.get("ticker") or "", captured_at=answer.get("savedAt"))
            for citation in by_id.values() if citation.get("value") is not None]


def economic_rows(snapshot: dict) -> list[dict[str, str]]:
    release, provenance = snapshot.get("release") or {}, snapshot.get("provenance") or {}
    published = release.get("published_date") or (release.get("published_at") or "")[:10]
    note = f"Economic release published by {provenance.get('source') or 'its publisher'}; not an SEC filing, so it has no accession."
    return [{"label": _csv_cell(f"{release.get('title')} · {reading.get('label')}"), "value": number_text(reading.get("value")),
             "unit": _csv_cell(reading.get("unit")), "period": _csv_cell(release.get("reference_period_label")),
             "period_end": _csv_cell(release.get("reference_period_end")), "concept": _csv_cell(reading.get("change_basis")),
             "issuer": _csv_cell(provenance.get("source")), "form": "", "accession": "", "filed": _csv_cell(published),
             "evidence_id": _csv_cell(reading.get("id")), "captured_at": _csv_cell(snapshot.get("savedAt")),
             "derivation": "", "source_note": _csv_cell(note)}
            for reading in release.get("readings") or [] if reading.get("value") is not None]


def version_rows(version: dict, attachment_ids: list[str] | None = None) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for _index, attachment in selected_attachments(version.get("content") or {}, attachment_ids):
        snapshot = attachment.get("snapshot") or {}
        if snapshot.get("kind") == "pin":
            rows += pin_rows(snapshot.get("pin") or {})
        elif snapshot.get("kind") == "answer":
            rows += answer_rows(snapshot.get("answer") or {})
        elif snapshot.get("kind") == "economic":
            rows += economic_rows(snapshot.get("economic") or {})
    return rows


def render_csv(rows: list[dict[str, str]], provenance: dict[str, str] | None = None) -> str:
    """UTF-8 with a byte-order mark so spreadsheet tools read the encoding.

    With ``provenance`` (a team-space export), its SPACE_PROVENANCE_COLUMNS follow CSV_COLUMNS on every row."""
    columns = CSV_COLUMNS
    if provenance is not None:
        columns = CSV_COLUMNS + SPACE_PROVENANCE_COLUMNS
        cells = {name: _csv_cell(provenance.get(name)) for name in SPACE_PROVENANCE_COLUMNS}
        rows = [{**row, **cells} for row in rows]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return "﻿" + buffer.getvalue()
