"""CPI syndication readings retain the feed's literal period and publication basis."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import runtime
from api.economic_release_schemas import EconomicRelease
from api.routes.economic_releases import router
from api.services import economic_cpi as cpi, economic_releases as service
from api.services import economic_cpi_pdf_reader as pdf_reader
from api.services.economic_release_sources import ReleaseDocument

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
PUBLISHED = "2026-08-12T07:51:16.21-04:00"
TITLE = "CPI for all items increases 0.1% in July; shelter rises"
CONTENT = ("In July, the Consumer Price Index for All Urban Consumers rose 0.1 percent, seasonally adjusted (SA), "
           "and rose 3.4 percent over the last 12 months, not seasonally adjusted (NSA). "
           "The index for all items less food and energy rose 0.2 percent in July (SA); up 2.5 percent over the year (NSA).")


def entry(*, title=TITLE, content=CONTENT, published=PUBLISHED, updated=None,
          identifier="cpi-2026_08_12__07_51_16", url="https://www.bls.gov/news.release/archives/cpi_08122026.htm"):
    return (f"<entry><title>{title}</title><link href=\"{url}\"/><id>{identifier}</id><content>{content}</content>"
            f"<published>{published}</published><updated>{updated or published}</updated><category>News Release</category></entry>")


def feed(entries=None, updated=PUBLISHED):
    return ("<feed xmlns=\"http://www.w3.org/2005/Atom\"><id>bls.gov:feed:cpi</id><title>Consumer Price Index</title>"
            f"<updated>{updated}</updated><author><name>Bureau of Labor Statistics Publications</name>"
            f"<uri>https://www.bls.gov</uri></author>{entry() if entries is None else entries}</feed>")


def parse(html=None, now=NOW):
    return cpi.parse_cpi_feed(ReleaseDocument(html or feed(), NOW, "Wed, 12 Aug 2026 12:00:00 GMT"), now=now)


@pytest.fixture(autouse=True)
def clean_cpi_cache(monkeypatch):
    # These feed fixtures exercise transport fallback, never a real PDF fetch.
    def unavailable():
        raise pdf_reader.CpiSourceUnavailable("Offline feed test")
    monkeypatch.setattr(pdf_reader, "read_cpi_pdf", unavailable)
    service._cpi_live.clear()
    yield
    service._cpi_live.clear()


def test_latest_summary_has_four_printed_changes_with_distinct_adjustment_and_basis():
    assert [(reading.value, reading.change_basis, reading.seasonal_adjustment) for reading in parse().readings] == [
        (0.1, "mom", "seasonally_adjusted"), (3.4, "yoy", "not_seasonally_adjusted"),
        (0.2, "mom", "seasonally_adjusted"), (2.5, "yoy", "not_seasonally_adjusted")]


def test_feed_clock_remains_the_actual_feed_clock_instead_of_an_assumed_embargo():
    result = parse()
    assert (result.published_at.isoformat(), result.publication_basis, result.vintage) == (
        "2026-08-12T11:51:16.210000+00:00", "feed_entry", "feed_snapshot")


def test_a_month_without_a_printed_year_has_no_inferred_period_dates():
    result = parse()
    assert (result.reference_period_label, result.reference_period_start, result.reference_period_end) == (
        "July (year not stated)", None, None)


def test_feed_evidence_and_full_release_navigation_remain_separate():
    result = parse()
    assert (result.source_url, result.release_url) == (cpi.CPI_FEED_URL, "https://www.bls.gov/news.release/archives/cpi_08122026.htm")


def test_an_explicit_reference_year_can_supply_actual_calendar_month_bounds():
    result = parse(feed(entry(title=TITLE.replace("July", "July 2026"), content=CONTENT.replace("July", "July 2026"))))
    assert (str(result.reference_period_start), str(result.reference_period_end)) == ("2026-07-01", "2026-07-31")


def test_december_does_not_acquire_the_next_year_from_january_publication():
    result = parse(feed(entry(title=TITLE.replace("July", "December"), content=CONTENT.replace("July", "December"),
        published="2026-01-13T08:30:00-05:00", identifier="cpi-2026_01_13__08_30_00", url="https://www.bls.gov/news.release/archives/cpi_01132026.htm")))
    assert (result.reference_period_label, result.reference_period_start) == ("December (year not stated)", None)


def test_a_printed_decline_and_unchanged_core_reading_preserve_negative_and_zero_values():
    result = parse(feed(entry(title=TITLE.replace("increases 0.1", "falls 0.4"),
        content=CONTENT.replace("rose 0.1 percent", "fell 0.4 percent").replace("rose 0.2 percent", "was unchanged"))))
    assert [result.readings[0].value, result.readings[2].value] == [-0.4, 0.0]


def test_an_annual_only_summary_does_not_invent_missing_monthly_values_or_priors():
    result = parse(feed(entry(title="CPI for all items rises 2.7% over 12 months ending in November; shelter up",
        content="In November, the Consumer Price Index for All Urban Consumers rose 2.7 percent over the last 12 months, not seasonally adjusted. The index for all items less food and energy increased 2.6 percent over the year (NSA).")))
    assert [(reading.id, reading.value, reading.prior_period, reading.prior_estimate) for reading in result.readings] == [
        ("cpi_all_items_yoy", 2.7, None, None), ("cpi_core_yoy", 2.6, None, None)]


def test_older_entries_are_not_silently_inserted_as_current_vintage_comparisons():
    old = entry(title=TITLE.replace("July", "June"), content=CONTENT.replace("July", "June"),
        published="2026-07-14T07:50:27.969-04:00", identifier="cpi-2026_07_14__07_50_27", url="https://www.bls.gov/news.release/archives/cpi_07142026.htm")
    result = parse(feed(old + entry()))
    assert (result.reference_period_label, [reading.prior_period for reading in result.readings]) == ("July (year not stated)", [None] * 4)


@pytest.mark.parametrize("change", [
    lambda value: value.replace("bls.gov:feed:cpi", "bls.gov:feed:ppi"),
    lambda value: value.replace("Bureau of Labor Statistics Publications", "Another publisher"),
    lambda value: value.replace("https://www.bls.gov</uri>", "https://evil.test</uri>"),
    lambda value: value.replace("<category>News Release</category>", "<category>Forecast</category>"),
    lambda value: value.replace("cpi_08122026.htm", "cpi_08132026.htm"),
    lambda value: value.replace("cpi-2026_08_12__07_51_16", "cpi-2026_08_12__08_30_00"),
    lambda value: value.replace("https://www.bls.gov/news.release", "https://www.bls.gov.evil.test/news.release"),
    lambda value: value.replace("cpi_08122026.htm", "cpi_08122026.htm?redirect=other"),
    lambda value: value.replace("cpi_08122026.htm", "cpi_08122026.htm#other"),
    lambda value: value.replace("cpi_08122026.htm", "cpi_08322026.htm"),
    lambda value: value.replace("<content>", "<content type=\"html\">"),
    lambda value: value.replace("<content>", "<content src=\"https://example.test/new-source\">"),
    lambda value: value.replace("In July,", "In July, <del>withdrawn</del>"),
    lambda value: value.replace("<title>CPI for", "<title>CPI correction for"),
    lambda value: value.replace("rose 0.1 percent", "did not rise 0.1 percent"),
    lambda value: value.replace("rose 0.1 percent", "rose less than 0.1 percent"),
    lambda value: value.replace("rose 0.1 percent", "rose 0.4 percent"),
    lambda value: value.replace("0.2 percent in July", "0.2 percent in June"),
    lambda value: value.replace("In July,", "In July 2026,").replace("0.2 percent in July", "0.2 percent in July 2025"),
    lambda value: value.replace("In July,", "In July 2027,"),
    lambda value: value.replace("over the last 12 months, not seasonally adjusted (NSA)", "over the last 12 months, seasonally adjusted (SA)"),
    lambda value: value.replace("0.2 percent in July (SA)", "0.2 percent in July (NSA)"),
    lambda value: value.replace("(NSA).</content>", "(NSA). The CPI summary was cancelled.</content>"),
    lambda value: value.replace("(NSA).</content>", "(NSA); down 3.0 percent over the year (NSA).</content>"),
    lambda value: value.replace("<published>", "<published>2026-08-12T07:51:16.21-04:00</published><published>"),
])
def test_unsupported_or_conflicting_source_identity_periods_and_values_are_withheld(change):
    with pytest.raises(ValueError):
        parse(change(feed()))


@pytest.mark.parametrize("value", ["2026-08-12T07:51:16.21", "2026-13-12T07:51:16-04:00", "2026-09-08T07:51:16-04:00", "2026-08-12T07:51:16.21-03:60"])
def test_ambiguous_invalid_or_future_timestamps_cannot_publish_readings(value):
    with pytest.raises(ValueError):
        parse(feed(entry(published=value), updated=value))


def test_future_feed_updates_cannot_mark_a_stale_entry_current():
    with pytest.raises(ValueError):
        parse(feed(updated="2026-09-08T08:00:00-04:00"))


def test_duplicate_release_entries_do_not_choose_a_winner_by_order():
    with pytest.raises(ValueError):
        parse(feed(entry() + entry(content=CONTENT.replace("3.4 percent", "9.4 percent"))))


def test_a_malformed_latest_entry_does_not_fall_back_to_an_older_valid_summary():
    old = entry(published="2026-07-14T07:50:27.969-04:00", identifier="cpi-2026_07_14__07_50_27",
                url="https://www.bls.gov/news.release/archives/cpi_07142026.htm")
    with pytest.raises(ValueError):
        parse(feed(old + entry(content="The new release is unavailable.")))


@pytest.mark.parametrize("payload", ["<!DOCTYPE feed [<!ENTITY value 'CPI'>]>" + feed(), feed() + " " * cpi.MAX_BYTES, feed(entry() * (cpi.MAX_ENTRIES + 1))])
def test_xml_declarations_response_size_and_entry_count_are_bounded(payload):
    with pytest.raises(ValueError):
        parse(payload)


def test_reader_uses_only_the_published_feed_endpoint_and_keeps_retrieval_metadata(monkeypatch):
    calls = []
    def read(url):
        calls.append(url)
        return SimpleNamespace(text=feed(), checked_at=NOW, updated_at="source header", error=None)
    monkeypatch.setattr(cpi, "fetch_schedule", read)
    result = cpi.read_cpi_feed()
    assert (calls, result.retrieved_at, result.source_updated_at) == ([cpi.CPI_FEED_URL], NOW, "source header")


def test_a_source_access_denial_remains_unavailable(monkeypatch):
    monkeypatch.setattr(cpi, "fetch_schedule", lambda *_: SimpleNamespace(text=None, error="HTTP 403"))
    with pytest.raises(ValueError):
        cpi.read_cpi_feed()


def test_pdf_outage_route_returns_a_degraded_official_feed_snapshot_without_bea_reads(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    monkeypatch.setattr(cpi, "read_cpi_feed", lambda: ReleaseDocument(feed(), NOW, None))
    monkeypatch.setattr(service, "_live", lambda *_: pytest.fail("CPI must not fetch BEA or a full release"))
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        result = client.get("/api/calendar/economic/releases?family=cpi").json()
    assert (result["family"], result["availability"], len(result["releases"]), result["releases"][0]["publication_basis"]) == (
        "cpi", "degraded", 1, "feed_entry")


def test_cpi_demo_remains_offline_without_recasting_synthetic_calendar_values(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    monkeypatch.setattr(cpi, "read_cpi_feed", lambda: pytest.fail("Demo cannot read a live feed"))
    monkeypatch.setattr(pdf_reader, "read_cpi_pdf", lambda: pytest.fail("Demo cannot read a live PDF"))
    result = service.economic_releases_view("cpi")
    assert (result.is_synthetic, result.releases, result.availability) == (True, [], runtime.Availability.UNAVAILABLE)


def test_live_source_failure_never_substitutes_a_demo_or_old_summary(monkeypatch):
    monkeypatch.setattr(cpi, "read_cpi_feed", lambda: (_ for _ in ()).throw(ValueError("access denied")))
    result = service._cpi_live()
    assert (result.is_synthetic, result.releases, result.availability) == (False, [], runtime.Availability.UNAVAILABLE)


@pytest.mark.parametrize("patch", [
    {"publication_basis": "official_release"},
    {"vintage": "release_snapshot"},
    {"reference_period_start": "2026-07-01"},
    {"reference_period_start": "2026-07-31", "reference_period_end": "2026-07-01"},
    {"publication_basis": "official_release", "vintage": "release_snapshot"},
])
def test_schema_rejects_mixed_feed_provenance_or_incomplete_and_reversed_periods(patch):
    with pytest.raises(ValueError):
        EconomicRelease.model_validate({**parse().model_dump(), **patch})


def test_empty_atom_feed_is_unavailable_instead_of_an_empty_success():
    with pytest.raises(ValueError):
        parse(feed(entries=""))


def test_identical_duplicate_entries_still_fail_the_unique_latest_identity_contract():
    with pytest.raises(ValueError):
        parse(feed(entry() * 2))


def test_source_update_header_is_not_replaced_by_atom_entry_metadata():
    assert parse().source_updated_at == "Wed, 12 Aug 2026 12:00:00 GMT"


def test_a_summary_without_core_figures_keeps_only_the_two_printed_headline_values():
    result = parse(feed(entry(content=CONTENT.split(" The index for")[0])))
    assert [(reading.id, reading.value) for reading in result.readings] == [("cpi_all_items_mom", 0.1), ("cpi_all_items_yoy", 3.4)]


def test_partial_live_summary_is_degraded_without_synthesizing_absent_readings(monkeypatch):
    monkeypatch.setattr(cpi, "read_cpi_feed", lambda: ReleaseDocument(feed(entry(content=CONTENT.split(" The index for")[0])), NOW, None))
    result = service._cpi_live()
    assert (result.availability, len(result.releases[0].readings)) == (runtime.Availability.DEGRADED, 2)


def test_repeated_live_reads_share_the_cached_official_feed_result(monkeypatch):
    calls = []
    def read():
        calls.append(True)
        return ReleaseDocument(feed(), NOW, None)
    monkeypatch.setattr(cpi, "read_cpi_feed", read)
    service._cpi_live()
    service._cpi_live()
    assert len(calls) == 1


@pytest.mark.parametrize("wrap", [
    lambda newer: newer.replace("<entry>", '<entry xmlns="">'),
    lambda newer: f"<entries>{newer}</entries>",
    lambda newer: newer.replace("<entry>", "<ENTRY>").replace("</entry>", "</ENTRY>"),
])
def test_a_newer_entry_with_changed_namespace_or_placement_cannot_hide_behind_an_older_summary(wrap):
    newer = entry(published="2026-09-04T08:30:00-04:00", identifier="cpi-2026_09_04__08_30_00",
                  url="https://www.bls.gov/news.release/archives/cpi_09042026.htm")
    with pytest.raises(ValueError):
        parse(feed(entry() + wrap(newer), updated="2026-09-04T08:30:00-04:00"))


def test_a_wrong_namespace_duplicate_publication_cannot_be_ignored():
    with pytest.raises(ValueError):
        parse(feed().replace("</published>", '</published><published xmlns="">2026-09-04T08:30:00-04:00</published>'))


def test_atom_update_is_explicit_metadata_separate_from_the_http_header():
    assert any("Feed entry updated: 2026-08-12T07:51:16.210000-04:00 (Atom metadata" in note for note in parse().notes)
