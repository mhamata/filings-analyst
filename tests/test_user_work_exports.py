"""Exports from one saved version, checked claim by claim (W5).

Fixtures are real browser-written records: a Gold.com investigation with two
filing pins and a saved Ford / Gold.com peer answer (tests/fixtures/user_work).
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from fa.user_work import export_lint, exports

FIXTURES = Path(__file__).parent / "fixtures" / "user_work"
VERSION = json.loads((FIXTURES / "investigation-v2.json").read_text(encoding="utf-8"))
ANSWER = json.loads((FIXTURES / "answer-snapshot.json").read_text(encoding="utf-8"))
PIN = json.loads((FIXTURES / "pin-snapshot.json").read_text(encoding="utf-8"))
SAVED_AT = "2026-10-15T15:30:01+00:00"
AUTHOR_TEXT = (VERSION["content"]["workingView"], VERSION["content"]["assumptions"], VERSION["content"]["openQuestions"],
               VERSION["content"]["reviewTriggers"])
NOTES = tuple(item["note"] for item in VERSION["content"]["attachments"])


def memo(audience: str = "private", **options) -> exports.Document:
    return exports.investigation_memo(VERSION, saved_at=SAVED_AT, audience=audience, **options)


@pytest.mark.parametrize("audience", ["private", "client"])
def test_the_markdown_memo_passes_the_claim_lint_completely(audience):
    report = export_lint.lint_markdown(exports.render_markdown(memo(audience)))
    assert (report.errors, report.coverage, report.claim_lines > 0, report.sources > 0) == ([], 1.0, True, True)


@pytest.mark.parametrize("audience", ["private", "client"])
def test_the_html_memo_passes_the_claim_lint_completely(audience):
    report = export_lint.lint_html(exports.render_html(memo(audience)))
    assert (report.errors, report.coverage, report.claim_lines > 0) == ([], 1.0, True)


def test_the_html_memo_has_the_same_claims_and_sources_as_the_markdown_memo():
    markdown = export_lint.lint_markdown(exports.render_markdown(memo()))
    html = export_lint.lint_html(exports.render_html(memo()))
    assert (html.claim_lines, html.sources, html.markers) == (markdown.claim_lines, markdown.sources, markdown.markers)


def test_the_header_names_the_saved_version_it_was_prepared_from():
    text = exports.render_markdown(memo())
    assert f"Prepared from saved version {VERSION['id']} · saved {VERSION['createdAt']}" in text


def test_the_private_memo_prints_the_authors_judgment_and_notes_under_their_own_headings():
    text = exports.render_markdown(memo("private"))
    judgment = text.split("## Author's judgment", 1)[1].split("## Sources", 1)[0]
    assert all(item in judgment for item in AUTHOR_TEXT + NOTES)


def test_the_authors_judgment_never_appears_as_a_sourced_claim():
    text = exports.render_markdown(memo("private"))
    evidence = text.split("## Evidence", 1)[1].split("## Author's judgment", 1)[0]
    assert not any(item in evidence for item in AUTHOR_TEXT + NOTES + ("Supporting", "Opposing"))


def test_the_client_memo_omits_the_authors_judgment_and_private_notes():
    text = exports.render_markdown(memo("client"))
    assert ("## Author's judgment" in text, "## Private notes" in text, any(item in text for item in AUTHOR_TEXT + NOTES)) == (
        False, False, False)


def test_the_client_memo_includes_the_judgment_only_when_named():
    text = exports.render_markdown(memo("client", include=frozenset({"question", "evidence", "sources", "judgment"})))
    assert ("## Author's judgment" in text, "## Private notes" in text) == (True, False)


def test_the_client_memo_keeps_only_the_selected_attachments():
    text = exports.render_markdown(memo("client", attachment_ids=["attachment-margin"]))
    assert ("Evidence 2 · Filing evidence" in text, "Evidence 1 ·" in text, "Saved answer" in text) == (True, False, False)


def test_an_unknown_attachment_is_refused_rather_than_silently_dropped():
    with pytest.raises(exports.ExportError):
        memo("client", attachment_ids=["attachment-missing"])


def test_every_source_carries_its_filing_date_and_capture_date():
    sources = memo().sources
    assert all(source.document_date and source.captured_at for source in sources)
    assert {source.document_date for source in sources if source.evidence_id == "D606"} == {"2026-05-11"}


def test_a_derived_source_without_its_own_date_uses_its_latest_input_filing():
    sources = {source.evidence_id: source for source in memo().sources}
    assert (sources["F945"].document_date, sources["F945"].document_date_kind) == ("2026-05-11", "filed (latest input filing)")


def test_user_text_cannot_inject_html_into_the_html_memo():
    hostile = json.loads(json.dumps(VERSION))
    hostile["content"]["title"] = "<script>alert(1)</script>"
    hostile["content"]["question"] = "</pre><img src=x onerror=alert(1)>"
    text = exports.render_html(exports.investigation_memo(hostile, saved_at=SAVED_AT, audience="private"))
    assert "<script>" not in text and "<img" not in text


def test_the_cited_answer_keeps_its_markers_and_passes_the_lint():
    text = exports.render_markdown(exports.cited_answer(ANSWER, saved_at=SAVED_AT))
    report = export_lint.lint_markdown(text)
    assert (report.errors, "[D4]" in text.split("## Answer", 1)[1], "\n[D4] " in text) == ([], True, True)


def test_the_cited_answer_lists_each_cited_filing_with_its_date():
    text = exports.render_markdown(exports.cited_answer(ANSWER, saved_at=SAVED_AT))
    entry = text.split("\n[D4] ", 1)[1].split("\n\n", 1)[0]
    assert "- Document date: 2026-04-30 (filed)" in entry and "0000037996-26-000086" in entry


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text.removeprefix("﻿"))))


def test_the_table_is_utf8_csv_with_a_byte_order_mark_and_the_specified_columns():
    text = exports.render_csv(exports.version_rows(VERSION))
    assert (text.startswith("﻿"), text.removeprefix("﻿").split("\r\n", 1)[0].split(",")) == (True, list(exports.CSV_COLUMNS))


def test_the_table_has_one_row_per_saved_figure_with_its_evidence_and_capture_date():
    rows = _rows(exports.render_csv(exports.version_rows(VERSION)))
    revenue = next(row for row in rows if row["evidence_id"] == "F597")
    assert (revenue["value"], revenue["filed"], revenue["accession"], revenue["captured_at"]) == (
        "10350729000", "2026-05-11", "0001193125-26-215252", "2026-10-15T14:00:00.000Z")
    assert all(row["evidence_id"] and row["captured_at"] for row in rows)


def test_the_table_keeps_formula_like_text_literal_for_spreadsheets():
    pin = json.loads(json.dumps(PIN))
    pin["bundle"]["citations"][0]["header"] = "=HYPERLINK(\"https://example.com\")"
    rows = _rows(exports.render_csv(exports.pin_rows(pin)))
    assert rows[0]["label"].startswith("'=")


def test_lint_flags_a_claim_without_a_marker():
    text = "# T\n\n## Evidence\n\n- Revenue was 10 USD\n\n## Sources\n"
    assert export_lint.lint_markdown(text).errors == ["Claim without a citation marker: - Revenue was 10 USD"]


def test_lint_flags_an_unresolved_marker_and_an_orphan_source():
    text = ("# T\n\n## Evidence\n\n- Revenue was 10 USD [S2]\n\n## Sources\n\n[S1] A filing\n"
            "- Document date: 2026-05-11 (filed)\n- Captured: 2026-10-15T14:00:00Z (pin)\n")
    assert export_lint.lint_markdown(text).errors == ["Marker [S2] does not resolve to a source.",
                                                      "Source [S1] is not cited by any claim."]


def test_lint_flags_a_source_without_dates():
    text = "# T\n\n## Evidence\n\n- Revenue was 10 USD [S1]\n\n## Sources\n\n[S1] A filing\n- Document date: Unavailable (filed)\n"
    assert export_lint.lint_markdown(text).errors == ["Source [S1] has no document date.", "Source [S1] has no captured date."]


def test_lint_ignores_marker_like_text_inside_literal_blocks():
    text = "# T\n\n## Evidence\n\n```text\nno marker here\n```\n\n## Sources\n"
    assert export_lint.lint_markdown(text).ok


# ------------------------------------------- derived rows in the table (W6) --

DERIVED = json.loads((FIXTURES / "gold-derived-citations.json").read_text(encoding="utf-8"))
W6_DERIVED_IDS = ("F945", "F1041", "F698")


def derived_pin(citations: list[dict]) -> dict:
    return {"id": "pin-w6-derived", "ticker": "GOLD", "savedAt": DERIVED["captured_at"], "rootId": "D773",
            "bundle": {"id": "pin-w6-derived", "ticker": "GOLD", "title": "GOLD saved source", "is_synthetic": False,
                       "citations": citations}}


def derived_rows(citations: list[dict] | None = None) -> dict[str, dict[str, str]]:
    rows = _rows(exports.render_csv(exports.pin_rows(derived_pin(citations or DERIVED["citations"]))))
    return {row["evidence_id"]: row for row in rows}


def test_the_lint_catches_the_w6_table_with_blank_derived_filings():
    old = list(csv.DictReader(io.StringIO((FIXTURES / "w6-table-before-fix.csv").read_text(encoding="utf-8").removeprefix("﻿"))))
    widened = exports.render_csv([{**row, "derivation": "", "source_note": ""} for row in old])
    errors = export_lint.lint_csv(widened).errors
    assert errors and all(any(f"[{evidence}]" in error for evidence in W6_DERIVED_IDS) for error in errors)
    assert {evidence for evidence in W6_DERIVED_IDS if any(f"[{evidence}]" in error for error in errors)} == set(W6_DERIVED_IDS)


@pytest.mark.parametrize("evidence_id", W6_DERIVED_IDS)
def test_a_derived_row_carries_every_input_filing_and_the_latest_filed_date(evidence_id):
    row = derived_rows()[evidence_id]
    by_id = {citation["n"]: citation for citation in DERIVED["citations"]}
    inputs = [by_id[item] for item in by_id[evidence_id]["inputs"]]
    assert row["accession"].split("; ") == list(dict.fromkeys(item["accession"] for item in inputs))
    assert row["filed"] == max(item["filed_date"] for item in inputs)


def test_a_derived_row_names_its_rule_and_inputs_as_stored():
    row, stored = derived_rows()["F945"], next(item for item in DERIVED["citations"] if item["n"] == "F945")
    assert (f"formula: {stored['formula']}" in row["derivation"], "inputs: " + ", ".join(stored["inputs"]) in row["derivation"],
            "derived from: year_to_date" in row["derivation"], "latest input filing date" in row["source_note"]) == (True, True, True, True)


def test_the_ford_and_gold_tables_pass_the_row_lint():
    assert export_lint.lint_csv(exports.render_csv(exports.answer_rows(ANSWER))).errors == []
    assert export_lint.lint_csv(exports.render_csv(exports.version_rows(VERSION))).errors == []


def test_a_derived_row_without_its_inputs_says_so_instead_of_leaving_blanks():
    stripped = [{key: value for key, value in citation.items() if key not in ("derivation_sources",)}
                for citation in DERIVED["citations"] if not citation["n"].startswith("SF-")]
    row = derived_rows(stripped)["F945"]
    assert (row["accession"], row["filed"]) == ("", "")
    assert "Inputs not in the saved snapshot: SF-1591588-01aea1ba6d173a7d09eacb09, SF-1591588-193e9f8cf0550d65853a81ba." in row["source_note"]


def test_the_lint_still_requires_a_filed_date_when_a_note_explains_the_missing_accession():
    stripped = [{key: value for key, value in citation.items() if key != "derivation_sources"}
                for citation in DERIVED["citations"] if not citation["n"].startswith("SF-")]
    errors = export_lint.lint_csv(exports.render_csv(exports.pin_rows(derived_pin(stripped)))).errors
    assert any("[F945] has no filed date." in error for error in errors)
    assert not any("[F945] has no accession" in error for error in errors)


def test_the_row_lint_rejects_a_table_without_the_export_columns():
    assert export_lint.lint_csv("﻿label,value\r\nRevenue,1\r\n").errors[0].startswith("The table does not have the export columns")
