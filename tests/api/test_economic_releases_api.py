"""Published release snapshots preserve vintage, period and comparison meaning."""
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.routes.economic_releases import router
from api.services import economic_releases as releases, economic_release_sources as sources

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
GDP_URL = "https://www.bea.gov/news/2026/gdp-second-estimate-2nd-quarter-2026"
PCE_URL = "https://www.bea.gov/news/2026/personal-income-and-outlays-july-2026"


@pytest.fixture(autouse=True)
def fresh_release_caches():
    for function in (releases._current_index, releases._archive_index, releases._release, releases._live): function.clear()
    yield
    for function in (releases._current_index, releases._archive_index, releases._release, releases._live): function.clear()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        yield client


def document(body, title="GDP (Second Estimate), 2nd Quarter 2026", embargo="8:30 a.m. EDT, Wednesday, August 26, 2026"):
    return sources.ReleaseDocument(f'''<html><h1>News Release</h1><article><h1>{title}</h1>
      <div class="field--name-field-release-date">EMBARGOED UNTIL RELEASE AT {embargo}</div>
      <div class="field--name-body">{body}</div></article></html>''', NOW, "Wed, 26 Aug 2026 12:30:00 GMT")


def gdp(**changes):
    body = '''<p>Real gross domestic product (GDP) increased at an annual rate of 1.5 percent in the second quarter of 2026.
      In the first quarter, real GDP increased 2.1 percent.</p><table><tr><th colspan="3">Real GDP and Related Measures [Percent Change (SAAR) from 2026:Q1 to 2026:Q2]</th></tr>
      <tr><td></td><th>Advance Estimate</th><th>Second Estimate</th></tr><tr><td>Real GDP</td><td>1.4</td><td>1.5</td></tr>
      <tr><td>PCE price index</td><td>5.1</td><td>5.3</td></tr></table>'''
    return document(body, **changes)


def personal(body_change=None, **changes):
    body = '''<table><tr><th colspan="3">Personal Income and Related Measures [Percent change from preceding month]</th></tr>
      <tr><td></td><th>June</th><th>July</th></tr>
      <tr><td>Current-dollar personal income</td><td>0.2</td><td>0.4</td></tr>
      <tr><td>Current-dollar PCE</td><td>0.3</td><td>0.2</td></tr>
      <tr><td>PCE price index</td><td>-0.1</td><td>0.2</td></tr>
      <tr><td>PCE price index excluding food and energy</td><td>0.1</td><td>0.0</td></tr></table>
      <p>From the same month one year ago, the PCE price index for July increased 3.7 percent. Excluding food and energy, the PCE price index increased 3.3 percent from one year ago.</p>'''
    if body_change: body = body_change(body)
    return document(body, title="Personal Income and Outlays, July 2026", **changes)


def parse(value, family="gdp", **changes):
    return sources.parse_release(value, GDP_URL if family == "gdp" else PCE_URL, family, latest=True, now=changes.get("now", NOW))


def test_publication_date_and_reference_quarter_are_separate():
    release = parse(gdp())
    assert (release.published_at.isoformat(), str(release.reference_period_start), str(release.reference_period_end)) == ("2026-08-26T12:30:00+00:00", "2026-04-01", "2026-06-30")


def test_gdp_prior_quarter_is_not_the_prior_estimate_of_this_quarter():
    reading = parse(gdp()).readings[0]
    assert (reading.value, reading.change_basis, reading.prior_period.value, reading.prior_period.period_label,
            reading.prior_estimate.value, reading.prior_estimate.period_label, reading.prior_estimate.estimate_stage) == (1.5, "annualized_qoq", 2.1, "Q1 2026", 1.4, "Q2 2026", "advance")


def test_gdp_declines_retain_a_negative_sign():
    source = gdp(); source = sources.ReleaseDocument(source.content.replace("increased at an annual rate of 1.5", "decreased at an annual rate of 1.5").replace("<td>1.5</td>", "<td>-1.5</td>"), NOW, None)
    assert parse(source).readings[0].value == -1.5


def test_gdp_does_not_pull_the_value_from_another_reference_quarter():
    source = gdp(); source = sources.ReleaseDocument(source.content.replace("second quarter of 2026", "first quarter of 2026"), NOW, None)
    assert parse(source).readings[0].value is None


def test_conflicting_headline_and_current_estimate_table_withhold_the_reading():
    source = gdp(); source = sources.ReleaseDocument(source.content.replace("<td>1.5</td>", "<td>2.5</td>"), NOW, None)
    reading = parse(source).readings[0]
    assert (reading.value, reading.prior_estimate) == (None, None)


def test_a_different_quarters_table_does_not_supply_estimate_history():
    source = gdp(); source = sources.ReleaseDocument(source.content.replace("2026:Q2", "2025:Q2"), NOW, None)
    assert parse(source).readings[0].prior_estimate is None


def test_pce_monthly_and_yearly_changes_remain_distinct():
    readings = {reading.id: reading for reading in parse(personal(), "personal_income").readings}
    assert [(readings[key].value, readings[key].change_basis) for key in ("pce_price_mom", "pce_price_yoy", "core_pce_price_yoy")] == [(.2, "mom"), (3.7, "yoy"), (3.3, "yoy")]


def test_pce_prior_month_keeps_its_period_and_this_release_vintage():
    reading = next(reading for reading in parse(personal(), "personal_income").readings if reading.id == "pce_price_mom")
    assert (reading.prior_period.value, reading.prior_period.period_label, reading.prior_estimate) == (-.1, "June 2026", None)


def test_a_printed_zero_is_not_changed_to_missing():
    assert next(reading for reading in parse(personal(), "personal_income").readings if reading.id == "core_pce_price_mom").value == 0


def test_a_qualified_or_missing_table_reading_is_not_guessed():
    source = personal(lambda body: body.replace("<td>0.0</td>", "<td>less than 0.1</td>"))
    assert next(reading for reading in parse(source, "personal_income").readings if reading.id == "core_pce_price_mom").value is None


def test_the_monthly_table_must_match_the_reference_and_preceding_month():
    source = personal(lambda body: body.replace("<th>June</th>", "<th>May</th>"))
    assert [reading.value for reading in parse(source, "personal_income").readings if reading.change_basis == "mom"] == [None] * 4


def test_source_snapshots_are_not_claimed_to_be_latest_revised_time_series():
    release = parse(personal(), "personal_income")
    assert (release.vintage, release.estimate_stage, "not the latest revised time series" in release.vintage_note) == ("release_snapshot", "monthly_release", True)


def test_a_future_scheduled_release_cannot_become_an_actual_reading():
    with pytest.raises(ValueError, match="not arrived"):
        parse(gdp(), now=datetime(2026, 8, 26, 12, tzinfo=timezone.utc))


@pytest.mark.parametrize("embargo", ["8:30 a.m. EST, Wednesday, August 26, 2026", "8:30 a.m. EDT, Thursday, August 26, 2026", "August 26, 2026"])
def test_ambiguous_or_inconsistent_publication_times_are_rejected(embargo):
    with pytest.raises(ValueError): parse(gdp(embargo=embargo))


def test_winter_publication_time_uses_eastern_standard_time():
    source = document("<p>No reading supplied.</p>", title="GDP (Advance Estimate), 4th Quarter and Year 2025", embargo="8:30 a.m. EST, Thursday, January 29, 2026")
    assert parse(source).published_at.isoformat() == "2026-01-29T13:30:00+00:00"


def test_reference_period_must_finish_before_publication():
    with pytest.raises(ValueError, match="future complete reference"):
        parse(gdp(title="GDP (Second Estimate), 4th Quarter 2026"))


def test_multi_month_releases_are_not_collapsed_to_one_observation_month():
    source = sources.ReleaseDocument(personal().content.replace("July 2026", "October and November 2025"), NOW, None)
    with pytest.raises(ValueError, match="unambiguous reference month"):
        parse(source, "personal_income")


@pytest.mark.parametrize("link", ["https://evil.test/news/2026/gdp", "https://www.bea.gov.evil.test/news/2026/gdp", "/news/2026/gdp?destination=other", "/news/2026/file.pdf", "https://user@www.bea.gov/news/2026/gdp"])
def test_discovery_follows_only_official_release_page_links(link):
    assert sources.release_links(f'<a href="{link}">GDP (Advance Estimate), 2nd Quarter 2026</a>', "gdp") == []


def test_current_and_archive_link_discovery_retains_order_and_deduplicates():
    html = f'<a href="{GDP_URL}">GDP (Second Estimate), 2nd Quarter 2026</a>' * 2
    assert sources.release_links(html, "gdp") == [{"url": GDP_URL, "title": "GDP (Second Estimate), 2nd Quarter 2026"}]


def test_demo_release_history_stays_offline_and_has_no_fabricated_actuals(client, monkeypatch):
    monkeypatch.setattr(sources, "read_bea", lambda *_: pytest.fail("Demo must stay offline"))
    body = client.get("/api/calendar/economic/releases").json()
    assert (body["is_synthetic"], body["releases"], body["source_url"]) == (True, [], None)


def test_route_does_not_accept_arbitrary_series_or_source_urls(client):
    assert client.get("/api/calendar/economic/releases?family=https://evil.test").status_code == 422


def test_auto_runtime_follows_its_effective_mode(monkeypatch):
    monkeypatch.setenv("APP_MODE", "auto")
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    monkeypatch.setattr(releases, "_live", lambda _: pytest.fail("Effective demo must not read live releases"))
    assert releases.economic_releases_view("gdp").is_synthetic is True


def test_all_source_failures_return_unavailable_without_demo_replacement(live, monkeypatch):
    monkeypatch.setattr(sources, "read_bea", lambda *_, **__: (_ for _ in ()).throw(RuntimeError("offline")))
    result = releases.economic_releases_view("gdp")
    assert (result.is_synthetic, result.availability, result.releases) == (False, runtime.Availability.UNAVAILABLE, [])


def test_archive_failure_retains_the_verified_current_release(live, monkeypatch):
    monkeypatch.setattr(releases, "_current_index", lambda: ({"gdp": [{"url": GDP_URL, "title": "GDP (Second Estimate), 2nd Quarter 2026"}]}, None))
    monkeypatch.setattr(releases, "_archive_index", lambda _: ([], "Archive unavailable; historical coverage is partial."))
    monkeypatch.setattr(releases, "_release", lambda *_: (parse(gdp()), None))
    result = releases.economic_releases_view("gdp")
    assert (result.availability, len(result.releases), result.releases[0].is_latest_release) == (runtime.Availability.DEGRADED, 1, True)


def test_an_archive_snapshot_is_not_called_latest_when_current_index_fails(live, monkeypatch):
    monkeypatch.setattr(releases, "_current_index", lambda: ({}, "Current index unavailable."))
    monkeypatch.setattr(releases, "_archive_index", lambda _: ([{"url": GDP_URL, "title": "GDP (Second Estimate), 2nd Quarter 2026"}], None))
    monkeypatch.setattr(releases, "_release", lambda *_: (parse(gdp()), None))
    assert releases.economic_releases_view("gdp").releases[0].is_latest_release is False


def test_a_family_read_downloads_at_most_three_release_pages(live, monkeypatch):
    monkeypatch.setattr(releases, "_current_index", lambda: ({"gdp": [{"url": GDP_URL, "title": "GDP (Second Estimate), 2nd Quarter 2026"}]}, None))
    monkeypatch.setattr(releases, "_archive_index", lambda _: ([{"url": f"{GDP_URL}-{index}", "title": "GDP (Second Estimate), 2nd Quarter 2026"} for index in range(20)], None))
    calls = []
    def read(url, _family, _title):
        calls.append(url)
        return parse(gdp()).model_copy(update={"source_url": url}), None
    monkeypatch.setattr(releases, "_release", read)
    result = releases.economic_releases_view("gdp")
    assert (len(calls), len(result.releases), result.more_available) == (3, 3, True)


class Response:
    status_code = 200
    headers = {}
    def __enter__(self): return self
    def __exit__(self, *_): pass
    def iter_content(self, _size): yield b"a" * (sources.MAX_BYTES+1)


def test_release_reads_enforce_a_response_size_limit(monkeypatch):
    monkeypatch.setattr(sources.requests, "get", lambda *_, **__: Response())
    with pytest.raises(ValueError, match="read limits"):
        sources.read_bea(GDP_URL)


def test_release_reads_do_not_follow_redirects(monkeypatch):
    response = Response(); response.status_code = 302
    monkeypatch.setattr(sources.requests, "get", lambda *_, **__: response)
    with pytest.raises(ValueError, match="HTTP 302"):
        sources.read_bea(GDP_URL)


def test_release_reads_are_bounded_across_concurrent_requests():
    for _ in range(4): sources._READ_SLOTS.acquire()
    try:
        with pytest.raises(RuntimeError, match="busy"):
            sources.read_bea(GDP_URL)
    finally:
        for _ in range(4): sources._READ_SLOTS.release()


def test_core_pce_yoy_requires_the_same_verified_reference_month_as_headline_pce():
    release = parse(personal(lambda body: body.replace("for July increased", "for June increased")), "personal_income")
    assert [reading.value for reading in release.readings[-2:]] == [None, None]


@pytest.mark.parametrize("replacement", ["<td>0.2</td><td>9.4</td>", "<td>9.2</td><td>0.4</td>"])
def test_conflicting_matching_monthly_values_or_priors_are_withheld(replacement):
    def duplicate(body):
        table = body[:body.index("</table>")+8]
        return body + table.replace("<td>0.2</td><td>0.4</td>", replacement)
    reading = parse(personal(duplicate), "personal_income").readings[0]
    assert (reading.value, reading.prior_period) == (None, None)


def test_identical_duplicate_monthly_tables_do_not_hide_a_valid_reading():
    release = parse(personal(lambda body: body + body[:body.index("</table>")+8]), "personal_income")
    assert release.readings[0].value == 0.4


def test_conflicting_matching_yoy_paragraphs_are_withheld():
    release = parse(personal(lambda body: body + body[body.index("<p>"):].replace("3.3 percent", "9.3 percent")), "personal_income")
    assert release.readings[-1].value is None


@pytest.mark.parametrize("source_change", [
    ("2026:Q1 to 2026:Q2", "2026:Q2 to 2026:Q3"),
    ("Percent Change (SAAR)", "Percent Change (not annualized)"),
])
def test_gdp_estimate_table_requires_the_exact_destination_quarter_and_annualized_basis(source_change):
    source = gdp()
    source = sources.ReleaseDocument(source.content.replace(*source_change), NOW, None)
    assert parse(source).readings[0].prior_estimate is None


def test_conflicting_gdp_earlier_estimates_do_not_choose_the_last_table():
    source = gdp()
    table = source.content[source.content.index("<table>"):source.content.index("</table>")+8]
    source = sources.ReleaseDocument(source.content.replace("</table>", "</table>" + table.replace("<td>1.4</td>", "<td>1.3</td>")), NOW, None)
    reading = parse(source).readings[0]
    assert (reading.value, reading.prior_estimate, bool(reading.reason)) == (1.5, None, True)


def test_conflicting_gdp_prior_quarter_comparisons_are_withheld():
    source = gdp()
    source = sources.ReleaseDocument(source.content.replace("</table>", "</table><p>In the first quarter, real GDP increased 9.1 percent.</p>"), NOW, None)
    assert parse(source).readings[0].prior_period is None


def test_conflicting_gdp_headlines_do_not_choose_the_first_paragraph():
    source = gdp()
    source = sources.ReleaseDocument(source.content.replace("</table>", "</table><p>Real gross domestic product (GDP) increased at an annual rate of 9.5 percent in the second quarter of 2026.</p>"), NOW, None)
    assert parse(source).readings[0].value is None


@pytest.mark.parametrize("expected_title", ["GDP (Second Estimate), 1st Quarter 2026", "GDP (Advance Estimate), 2nd Quarter 2026"])
def test_a_release_body_must_match_the_index_reference_period_and_estimate_stage(expected_title):
    with pytest.raises(ValueError, match="does not match"):
        sources.parse_release(gdp(), GDP_URL, "gdp", latest=True, now=NOW, expected_title=expected_title)


def test_release_cache_identity_includes_the_expected_index_period(monkeypatch):
    monkeypatch.setattr(sources, "read_bea", lambda *_: gdp())
    correct = releases._release(GDP_URL, "gdp", "GDP (Second Estimate), 2nd Quarter 2026")
    wrong = releases._release(GDP_URL, "gdp", "GDP (Second Estimate), 1st Quarter 2026")
    assert (correct[0] is not None, wrong[0]) == (True, None)


def test_current_and_archive_identity_disagreements_withhold_the_conflicting_release(live, monkeypatch):
    monkeypatch.setattr(releases, "_current_index", lambda: ({"gdp": [{"url": GDP_URL, "title": "GDP (Second Estimate), 2nd Quarter 2026"}]}, None))
    monkeypatch.setattr(releases, "_archive_index", lambda _: ([{"url": GDP_URL, "title": "GDP (Second Estimate), 1st Quarter 2026"}], None))
    monkeypatch.setattr(releases, "_release", lambda *_: pytest.fail("A conflicting identity must not be fetched"))
    result = releases.economic_releases_view("gdp")
    assert (result.availability, result.releases, any("disagree" in note for note in result.notes)) == (runtime.Availability.UNAVAILABLE, [], True)


def test_an_index_period_mismatch_cannot_be_called_the_latest_verified_release(live, monkeypatch):
    monkeypatch.setattr(releases, "_current_index", lambda: ({"gdp": [{"url": GDP_URL, "title": "GDP (Second Estimate), 1st Quarter 2026"}]}, None))
    monkeypatch.setattr(releases, "_archive_index", lambda _: ([], None))
    monkeypatch.setattr(sources, "read_bea", lambda *_: gdp())
    assert releases.economic_releases_view("gdp").releases == []
