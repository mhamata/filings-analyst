"""The tier S ingest goldens through fa_ingest_native, in FA_INGEST=rust and FA_INGEST=shadow.

Every stage runs through fa/ingest_backend.py on the committed tier S inputs
(tests/golden/ingest/inputs) and must equal the Python stage, which
tests/test_ingest_golden.py holds to the committed goldens. The goldens
themselves are then recomputed with facts and submissions served by Rust.
Skipped when the binding is not built (rust/fa-ingest-py, maturin).
"""
from __future__ import annotations

from datetime import date, timedelta
import json

import pytest

from fa import facts, ingest, ingest_backend, parse
from tests.test_ingest_golden import GOLDEN_DIR, capture

pytest.importorskip(ingest_backend.NATIVE_MODULE)

TIER = capture.TierS.load()


@pytest.fixture(params=["rust", "shadow"])
def mode(request, monkeypatch):
    monkeypatch.setenv(ingest_backend.ENV_VAR, request.param)
    monkeypatch.delenv(ingest_backend.STAGES_VAR, raising=False)
    saved = ingest_backend.snapshot_counters()
    ingest_backend.reset_counters()
    yield request.param
    ingest_backend.restore_counters(saved)


def _clean(mode: str, stage: str, calls: int) -> None:
    """Every call reached Rust, Rust never failed, and shadow compared each call equal."""
    assert ingest_backend.counts("calls").get(stage) == calls
    assert ingest_backend.counts("skipped").get(stage) is None
    assert ingest_backend.counts("rust_failures").get(stage) is None
    if mode == "shadow":
        assert ingest_backend.counts("matched").get(stage) == calls
        assert ingest_backend.counts("mismatches").get(stage) is None


def test_companyfacts_rows_equal_python(mode):
    client = TIER.client()
    for ticker, _full in capture.TIER_S_COMPANYFACTS:
        cik = TIER.companies[ticker]["cik"]
        rows = ingest_backend.companyfacts_rows(client, cik, facts._companyfacts_rows)
        assert rows == facts._companyfacts_rows(client.companyfacts(cik), cik)
        assert [list(map(type, row)) for row in rows] == [
            list(map(type, row)) for row in facts._companyfacts_rows(client.companyfacts(cik), cik)]
    _clean(mode, "facts_flatten", len(capture.TIER_S_COMPANYFACTS))


def test_submission_filings_equal_python(mode):
    client = TIER.client()
    calls = 0
    for ticker in capture.TIER_S_SUBMISSIONS:
        cik = TIER.companies[ticker]["cik"]
        for since in capture.SUBMISSIONS_SINCE:
            filings = list(ingest_backend.iter_filings(client, cik, ingest.INGEST_FORMS, since))
            assert filings == list(client.iter_filings(cik, ingest.INGEST_FORMS, since=since))
            calls += 1
    _clean(mode, "submissions_filings", calls)


def test_press_release_pick_equals_python(mode):
    client = TIER.client()
    urls = [entry["url"] for entry in TIER.sources["blobs"] if entry["url"].endswith("/index.json")]
    for url in urls:
        cik, accession = capture.index_identity(url)
        assert (ingest_backend.find_press_release(client, cik, accession)
                == client.find_press_release(cik, accession))
    _clean(mode, "press_release_pick", len(urls))


def test_document_stages_equal_python(mode):
    client = TIER.client()
    splitter = capture.splitter()
    for doc in TIER.documents:
        source = {"accession": doc.accession, "filename": doc.filename}
        html = capture.doc_html(client, doc)
        text = ingest_backend.html_to_text(html, python=parse.html_to_text, source=source)
        assert text == parse.html_to_text(html)
        sections = ingest_backend.split_sections(text, doc.doc_type, doc.form, split_items=parse.split_items,
                                                 split_press_release=parse.split_press_release, source=source)
        assert sections == capture.doc_sections(doc, text)
        report = date.fromisoformat(doc.report_date) if doc.report_date else None
        label = ingest_backend.fiscal_label(doc.form, report, doc.fiscal_year_end, source_html=html, cik=doc.cik,
                                            python=ingest.fiscal_label_for, source=source)
        assert label == capture.doc_fiscal_label(doc, html)
        documents = ingest_backend.split_filing(splitter, sections, company=doc.company, form=doc.form,
                                                report_date=doc.report_date, filing_date=doc.filing_date,
                                                fiscal_label=label, source=source)
        python = splitter.split_filing(sections, company=doc.company, form=doc.form, report_date=doc.report_date,
                                       filing_date=doc.filing_date, fiscal_label=label)
        assert [(d.page_content, d.metadata) for d in documents] == [(d.page_content, d.metadata) for d in python]
        assert [list(d.metadata) for d in documents] == [list(d.metadata) for d in python]
    for stage in ("html_to_text", "split_sections", "fiscal_label", "chunking"):
        _clean(mode, stage, len(TIER.documents))


def test_fiscal_label_variants_equal_python(mode):
    """The golden's broken-proof variants on the AAPL 10-Q (wrong cik, date, form, str date)."""
    base = next(doc for doc in TIER.documents if doc.accession == "0000320193-26-000006")
    html = capture.doc_html(TIER.client(), base)
    report = date.fromisoformat(base.report_date)
    variants = [(base.form, report, base.cik), (base.form, report, base.cik + 1),
                (base.form, report - timedelta(days=1), base.cik), ("10-Q/A", report, base.cik),
                ("8-K", report, base.cik), (base.form, base.report_date, base.cik), (base.form, None, base.cik),
                (base.form, report, True), (base.form, report, str(base.cik))]
    for form, report_date, cik in variants:
        assert ingest_backend.fiscal_label(form, report_date, None, source_html=html, cik=cik,
                                           python=ingest.fiscal_label_for, source={}) == ingest.fiscal_label_for(
            form, report_date, None, source_html=html, cik=cik)
    _clean(mode, "fiscal_label", len(variants))


@pytest.mark.parametrize("group", ["facts_flatten", "submissions_filings"])
def test_goldens_recompute_exactly_with_rust_serving(group, mode):
    """load_companyfacts and register_filings call the dispatch, so the goldens run through Rust."""
    [computed] = capture.tier_s_groups([group], check=True)
    committed = (GOLDEN_DIR / f"{group}.json").read_text()
    assert capture.comparable(committed) == capture.comparable(capture.render(computed, capture.source_commit()))
    assert ingest_backend.counts("rust_failures") == {}
    assert ingest_backend.counts("mismatches") == {}
    assert json.loads(committed)["group"] == group
