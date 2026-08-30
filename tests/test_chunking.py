"""Chunking behavior: budgets, overlap, tables, parents, headers."""
from fa.chunking import (SectionAwareSplitter, baseline_splitter, count_tokens,
                         embedding_input, make_header)
from fa.parse import Section

PARAGRAPH = ("The company designs, manufactures, and markets consumer devices "
             "and related services across global markets. ")
TABLE = "\n".join(f"Metric {i} | {i * 1000} | {i * 900}" for i in range(12))
LONG_TEXT = "\n\n".join([PARAGRAPH * 6] * 14 + [TABLE] + [PARAGRAPH * 6] * 4)


def make_splitter() -> SectionAwareSplitter:
    return SectionAwareSplitter(child_tokens=120, overlap_tokens=20, parent_tokens=400)


def test_children_stay_within_the_token_budget():
    for chunk in make_splitter().split_text(LONG_TEXT):
        assert count_tokens(chunk) <= 120


def test_consecutive_children_share_overlapping_text():
    chunks = make_splitter().split_text("\n\n".join([PARAGRAPH * 6] * 10))
    assert len(chunks) > 2
    tail = chunks[0][-40:]
    assert tail.strip()[:20] in chunks[1]


def test_table_rows_stay_together_in_one_chunk():
    chunks = make_splitter().split_text(LONG_TEXT)
    holding = [c for c in chunks if "Metric 3 |" in c]
    assert len(holding) == 1
    assert "Metric 8 |" in holding[0]


def test_parent_windows_cover_every_child_and_respect_the_budget():
    splitter = make_splitter()
    documents = splitter.split_filing(
        [Section("1A", "Risk Factors", LONG_TEXT, 0)],
        company="Test Corp", form="10-K", report_date="2026-06-30",
        filing_date="2026-08-01")
    for doc in documents:
        start, end = doc.metadata["parent_start"], doc.metadata["parent_end"]
        assert start <= doc.metadata["ordinal"] <= end
    window_totals = {}
    for doc in documents:
        key = (doc.metadata["parent_start"], doc.metadata["parent_end"])
        window_totals[key] = window_totals.get(key, 0) + doc.metadata["token_count"]
    multi_child = {k: v for k, v in window_totals.items() if k[0] != k[1]}
    assert all(total <= 400 for total in multi_child.values())


def test_parent_windows_never_cross_section_boundaries():
    splitter = make_splitter()
    documents = splitter.split_filing(
        [Section("1A", "Risk Factors", PARAGRAPH * 40, 0),
         Section("7", "MD&A", PARAGRAPH * 40, 1)],
        company="Test Corp", form="10-K", report_date=None, filing_date="2026-08-01")
    by_section = {}
    for doc in documents:
        by_section.setdefault(doc.metadata["section_label"], []).append(doc)
    ordinals_1a = {d.metadata["parent_end"] for d in by_section["1A"]}
    first_ordinal_7 = min(d.metadata["ordinal"] for d in by_section["7"])
    assert all(end < first_ordinal_7 for end in ordinals_1a)


def test_headers_carry_company_form_period_and_section():
    header = make_header("Apple Inc.", "10-Q", "2026-06-27", "2026-07-31", "Item 2: MD&A")
    assert header == "Apple Inc. | 10-Q (period ended 2026-06-27) | Item 2: MD&A"
    header_no_period = make_header("Apple Inc.", "8-K", None, "2026-07-30", "Press release")
    assert "filed 2026-07-30" in header_no_period


def test_embedding_input_prepends_the_header_to_the_content():
    documents = make_splitter().split_filing(
        [Section("1A", "Risk Factors", PARAGRAPH * 30, 0)],
        company="Test Corp", form="10-K", report_date="2026-06-30",
        filing_date="2026-08-01")
    text = embedding_input(documents[0])
    assert text.startswith("Test Corp | 10-K (period ended 2026-06-30) | 1A: Risk Factors")
    assert documents[0].page_content in text


def test_baseline_splitter_honors_its_token_budget_too():
    for chunk in baseline_splitter(chunk_tokens=128, overlap_tokens=16).split_text(LONG_TEXT):
        assert count_tokens(chunk) <= 128
