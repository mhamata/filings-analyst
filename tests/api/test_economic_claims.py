"""DOL source-shaped snapshots validate dates, claims columns and revisions."""
from dataclasses import replace
from datetime import date, datetime, timezone
from io import BytesIO
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from api.economic_release_schemas import EconomicRelease
from api.routes.economic_releases import router
from api.services import economic_claims as claims, economic_releases as service

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
FIRST = """News Release
TRANSMISSION OF MATERIALS IN THIS RELEASE IS EMBARGOED UNTIL
8:30 A.M. (Eastern) Thursday, September 3, 2026
UNEMPLOYMENT INSURANCE WEEKLY CLAIMS
SEASONALLY ADJUSTED DATA
In the week ending August 29, the advance figure for seasonally adjusted initial claims was 206,000, an increase of
2,000 from the previous week's revised level. The previous week's level was revised up by 1,000 from 203,000 to
204,000. The 4-week moving average was 207,250, an increase of 1,500 from the previous week's revised average. The
previous week's average was revised up by 250 from 205,500 to 205,750.
The advance seasonally adjusted insured unemployment rate was 1.2 percent for the week ending August 22.
The advance number for seasonally adjusted insured unemployment was 1,779,000.
"""
SUMMARY = """UNEMPLOYMENT INSURANCE DATA FOR REGULAR STATE PROGRAMS
1
WEEK ENDING August 29 August 22 Change August 15 Prior Year
Initial Claims (SA) 206,000 204,000 +2,000 207,000 236,000
Initial Claims (NSA) 170,626 170,596 +30 173,017 196,712
4-Wk Moving Average (SA) 207,250 205,750 +1,500 204,250 230,500
WEEK ENDING August 22 August 15 Change August 8 Prior Year1
Insured Unemployment (SA) 1,779,000 1,771,000 +8,000 1,796,000 1,937,000
4-Wk Moving Average (SA) 1,781,750 1,786,750 -5,000 1,788,250 1,944,500
"""
HISTORY = """Seasonally Adjusted US Weekly UI Claims (in thousands)
Change Change
from from
Initial Prior 4-Week Insured Prior 4-Week
Week Ending Claims Week Average Unemployment Week Average IUR
August 1, 2026 200 2 199.00 1,781 -18 1,786.50 1.2
August 8, 2026 212 12 199.75 1,796 15 1,788.25 1.2
August 15, 2026 207 -5 204.25 1,771 -25 1,786.75 1.2
August 22, 2026 204 -3 205.75 1,779 8 1,781.75 1.2
August 29, 2026 206 2 207.25
6
"""


def document(first=FIRST, summary=SUMMARY, history=HISTORY):
    return claims.ClaimsDocument((first, summary, history), "a" * 64, NOW, "Thu, 03 Sep 2026 12:30:00 GMT")


def parse(source=None, now=NOW):
    return claims.parse_claims(source or document(), now=now)


@pytest.fixture(autouse=True)
def clear_claims_cache():
    service._claims_live.clear()
    yield
    service._claims_live.clear()


def test_reads_only_initial_claims_and_their_average_with_printed_revision_values():
    assert [(r.value, r.unit, r.change_basis, r.prior_period.value, r.prior_period_unrevised.value,
             r.change_from_prior_period, r.prior_estimate) for r in parse().readings] == [
        (206000, "claims", "weekly_level", 204000, 203000, 2000, None),
        (207250, "claims", "four_week_average", 205750, 205500, 1500, None)]


def test_retains_an_exact_week_ending_without_inventing_a_week_start():
    result = parse()
    assert (result.published_at.isoformat(), result.reference_period_basis, result.reference_period_start,
            result.reference_period_end, result.readings[0].prior_period.period_label) == (
        "2026-09-03T12:30:00+00:00", "week_ending", None, date(2026, 8, 29), "Week ending August 22, 2026")


def test_keeps_mutable_source_and_hash_distinct_from_an_immutable_vintage():
    result = parse()
    assert (result.source_url, result.retrieved_at, "mutable" in " ".join(result.notes),
            document().sha256 in " ".join(result.notes), "not an immutable" in result.vintage_note) == (claims.CLAIMS_URL, NOW, True, True, True)


def test_explicit_unrevised_values_do_not_invent_earlier_vintage_comparisons():
    first = FIRST.replace("revised level.", "unrevised level of 204,000.").replace("The previous week's level was revised up by 1,000 from 203,000 to\n204,000. ", "")
    first = first.replace("revised average.", "unrevised average of 205,750.").replace("The\nprevious week's average was revised up by 250 from 205,500 to 205,750.", "")
    assert [(r.prior_period.estimate_stage, r.prior_period_unrevised) for r in parse(document(first=first)).readings] == [("unrevised", None), ("unrevised", None)]


def test_accepts_printed_downward_revisions_when_their_arithmetic_agrees():
    first = FIRST.replace("up by 1,000 from 203,000", "down by 1,000 from 205,000").replace("up by 250 from 205,500", "down by 250 from 206,000")
    assert [r.prior_period_unrevised.value for r in parse(document(first=first)).readings] == [205000, 206000]


@pytest.mark.parametrize("old,new", [
    ("Thursday", "Friday"), ("September 3, 2026", "September 3"),
    ("(Eastern)", "(Pacific)"), ("8:30", "25:30"),
    ("August 29, the", "August 28, the"),
    ("206,000", "1,779,000"), ("increase of\n2,000", "increase of\n3,000"),
    ("up by 1,000", "up by 2,000"), ("up by 250", "down by 250"),
    ("revised level", "unrevised level"), ("revised average", "unrevised average"),
    ("seasonally adjusted initial claims", "unadjusted initial claims"),
    ("The 4-week moving average", "The insured unemployment 4-week moving average"),
    ("News Release", "CORRECTED News Release"),
])
def test_withholds_conflicting_dates_measures_revision_basis_and_arithmetic(old, new):
    with pytest.raises(ValueError):
        parse(document(first=FIRST.replace(old, new)))


def test_rejects_an_unpublished_embargo_even_when_the_pdf_is_already_available():
    with pytest.raises(ValueError, match="future"):
        parse(now=datetime(2026, 9, 3, 12, 29, tzinfo=timezone.utc))


@pytest.mark.parametrize("old,new", [
    ("(in thousands)", "(in millions)"),
    ("Initial Prior", "Insured Prior"),
    ("August 29, 2026", "August 29, 2025"),
    ("August 22, 2026", "August 21, 2026"),
    ("206 2 207.25", "206 3 207.25"),
    ("206 2 207.25", "206 2 209.25"),
    ("204 -3 205.75", "204 -3 206.75"),
    ("200 2 199.00", "201 2 199.00"),
    ("206 2 207.25", "206 2 207.25 999"),
])
def test_requires_full_year_table_column_units_order_and_same_snapshot_averages(old, new):
    with pytest.raises(ValueError):
        parse(document(history=HISTORY.replace(old, new)))


def test_does_not_resolve_a_reference_year_from_the_embargo_when_history_is_absent():
    with pytest.raises(ValueError, match="full-date"):
        parse(document(history="Seasonally adjusted graph August 29, 2026"))


def test_rejects_a_second_conflicting_history_table_instead_of_selecting_one():
    source = document()
    with pytest.raises(ValueError, match="one full-date"):
        parse(replace(source, pages=source.pages + (HISTORY.replace("206 2", "208 4"),)))


@pytest.mark.parametrize("old,new", [
    ("Initial Claims (SA) 206,000", "Initial Claims (SA) 209,000"),
    ("4-Wk Moving Average (SA) 207,250", "4-Wk Moving Average (SA) 208,250"),
    ("August 29 August 22", "August 28 August 22"),
    ("Initial Claims (SA)", "Initial Claims (NSA)"),
])
def test_requires_the_regular_program_table_to_agree_without_borrowing_nsa_or_insured_values(old, new):
    with pytest.raises(ValueError):
        parse(document(summary=SUMMARY.replace(old, new)))


@pytest.mark.parametrize("patch", [
    {"reference_period_basis": "calendar_interval"},
    {"reference_period_start": date(2026, 8, 23)},
    {"reference_period_end": None},
    {"family": "cpi"}, {"estimate_stage": "monthly_release"},
    {"publication_basis": "feed_entry", "vintage": "feed_snapshot"},
])
def test_week_ending_exception_does_not_weaken_other_period_and_feed_contracts(patch):
    with pytest.raises(ValueError):
        EconomicRelease.model_validate({**parse().model_dump(), **patch})


def test_demo_stays_offline_and_does_not_relabel_live_claims_as_synthetic(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.setattr(claims, "read_claims_pdf", lambda: pytest.fail("Demo requested a provider"))
    result = service.economic_releases_view("jobless_claims")
    assert (result.is_synthetic, result.releases, result.availability.value) == (True, [], "unavailable")


def test_the_live_route_serializes_weekly_counts_and_exact_dates(monkeypatch):
    monkeypatch.setenv("APP_MODE", "live")
    monkeypatch.setattr(claims, "read_claims_pdf", document)
    app = FastAPI(); app.include_router(router)
    data = TestClient(app).get("/api/calendar/economic/releases?family=jobless_claims").json()
    assert (data["is_synthetic"], data["releases"][0]["reference_period_start"], data["releases"][0]["readings"][0]["unit"]) == (False, None, "claims")


def test_failed_pdf_read_is_unavailable_and_does_not_leak_demo_fixtures(monkeypatch):
    monkeypatch.setenv("APP_MODE", "live")
    monkeypatch.setattr(claims, "read_claims_pdf", lambda: (_ for _ in ()).throw(ValueError("Broken source")))
    result = service.economic_releases_view("jobless_claims")
    assert (result.is_synthetic, result.releases, result.availability.value) == (False, [], "unavailable")


def test_successful_provider_read_is_cached_without_refetching_each_view(monkeypatch):
    calls = []
    monkeypatch.setattr(claims, "read_claims_pdf", lambda: calls.append(1) or document())
    service._claims_live(); service._claims_live()
    assert calls == [1]


class Response:
    status_code = 200
    headers = {"Content-Type": "application/pdf", "Last-Modified": "source timestamp"}
    body = [b"%PDF-test"]
    def __enter__(self): return self
    def __exit__(self, *args): return None
    def iter_content(self, size): return iter(self.body)


def test_downloader_uses_only_the_fixed_https_source_with_no_redirects_and_bounded_time(monkeypatch):
    import requests
    calls = []
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: calls.append((args, kwargs)) or Response())
    claims._download_pdf()
    assert (calls[0][0], calls[0][1]["allow_redirects"], calls[0][1]["timeout"], calls[0][1]["stream"]) == ((claims.CLAIMS_URL,), False, (3, 6), True)


@pytest.mark.parametrize("patch", [
    {"status_code": 302}, {"headers": {"Content-Type": "text/html"}},
    {"headers": {"Content-Type": "application/pdf", "Content-Length": str(claims.MAX_PDF_BYTES + 1)}},
    {"body": [b"a" * (claims.MAX_PDF_BYTES + 1)]},
])
def test_downloader_rejects_redirects_non_pdf_and_oversized_sources(monkeypatch, patch):
    import requests
    response = Response()
    for key, value in patch.items(): setattr(response, key, value)
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)
    with pytest.raises(ValueError): claims._download_pdf()


def test_worker_timeout_releases_admission_and_preserves_the_kill_deadline(monkeypatch):
    def timeout(*args, **kwargs):
        assert (kwargs["timeout"], kwargs["stderr"], kwargs["check"]) == (18, subprocess.DEVNULL, True)
        raise subprocess.TimeoutExpired(args[0], 18)
    monkeypatch.setattr(claims.subprocess, "run", timeout)
    with pytest.raises(subprocess.TimeoutExpired): claims.read_claims_pdf(b"%PDF-")
    acquired = claims._PDF_SLOTS.acquire(blocking=False)
    if acquired: claims._PDF_SLOTS.release()
    assert acquired


def test_worker_rejects_parallel_pdf_jobs_without_expanding_process_count():
    claims._PDF_SLOTS.acquire()
    try:
        with pytest.raises(RuntimeError, match="busy"): claims.read_claims_pdf(b"%PDF-")
    finally: claims._PDF_SLOTS.release()


def pdf_bytes(*, page_count=1, inflated=False):
    writer = PdfWriter()
    for _ in range(page_count):
        page = writer.add_blank_page(width=200, height=200)
        if inflated:
            stream = DecodedStreamObject(); stream.set_data(b" " * (claims.MAX_PAGE_STREAM_BYTES + 1))
            page[NameObject("/Contents")] = writer._add_object(stream.flate_encode())
    output = BytesIO(); writer.write(output)
    return output.getvalue()


def test_real_isolated_worker_rejects_a_compressed_stream_over_the_decoded_limit():
    with pytest.raises(subprocess.CalledProcessError): claims.read_claims_pdf(pdf_bytes(inflated=True))


def test_real_isolated_worker_rejects_excess_pages():
    with pytest.raises(subprocess.CalledProcessError): claims.read_claims_pdf(pdf_bytes(page_count=claims.MAX_PAGES + 1))


def test_real_isolated_worker_extracts_a_valid_small_pdf_without_network():
    result = claims.read_claims_pdf(pdf_bytes())
    assert (len(result.pages), result.pages[0], len(result.sha256)) == (1, "", 64)


def test_rejects_a_conflicting_initial_claims_statement_after_the_insured_paragraph():
    with pytest.raises(ValueError, match="duplicate"):
        parse(document(first=FIRST + "The advance figure for seasonally adjusted initial claims was 208,000."))


def test_rejects_a_second_embargo_on_another_page():
    source = document()
    extra = "TRANSMISSION OF MATERIALS IN THIS RELEASE IS EMBARGOED UNTIL 8:30 A.M. (Eastern) Friday, September 4, 2026"
    with pytest.raises(ValueError, match="duplicate"):
        parse(replace(source, pages=source.pages + (extra,)))


def test_rejects_a_qualified_publication_time_instead_of_publishing_its_prefix():
    with pytest.raises(ValueError, match="qualifier"):
        parse(document(first=FIRST.replace("Thursday, September 3, 2026", "Thursday, September 3, 2026 (publication time to be confirmed)")))


def test_rejects_an_additional_moving_average_statement_on_another_page():
    source = document()
    with pytest.raises(ValueError, match="additional moving-average"):
        parse(replace(source, pages=source.pages + ("The 4-week moving average was 209,000.",)))


def test_rejects_a_publication_qualifier_wrapped_onto_its_own_pdf_line():
    with pytest.raises(ValueError, match="qualifier"):
        parse(document(first=FIRST.replace("Thursday, September 3, 2026", "Thursday, September 3, 2026\n(publication time to be confirmed)")))


def test_worker_audit_guard_prevents_an_optional_decoder_from_starting_a_descendant():
    import sys
    script = """import subprocess,sys
from api.services.economic_claims import _forbid_nested_processes
sys.addaudithook(_forbid_nested_processes)
try:
 subprocess.run([sys.executable, '-c', 'print(\"nested child ran\")'], check=True)
except ValueError:
 print('external decoder blocked')
"""
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=5, check=True)
    assert result.stdout.strip() == "external decoder blocked"
