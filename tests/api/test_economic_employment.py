"""Employment feed figures retain exact snapshot identity and stated precision."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from api.services import economic_employment as employment
from api.services.economic_release_sources import ReleaseDocument

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
PUBLISHED = "2026-09-04T07:51:08.695-04:00"
TITLE = "Payroll employment increases by 162,000 in August; unemployment rate unchanged at 4.1%"
CONTENT = ("Total nonfarm payroll employment increased by 162,000 in August, and the unemployment rate was "
           "unchanged at 4.1 percent. Employment increased in food services and drinking places and in local "
           "government education. The information industry lost jobs.")


def entry(*, title=TITLE, content=CONTENT, published=PUBLISHED, updated=None,
          identifier="empsit-2026_09_04__07_51_08",
          url="https://www.bls.gov/news.release/archives/empsit_09042026.htm"):
    return (f"<entry><title>{title}</title><link href=\"{url}\"/><id>{identifier}</id><content>{content}</content>"
            f"<published>{published}</published><updated>{updated or published}</updated><category>News Release</category></entry>")


def feed(entries=None, updated=PUBLISHED):
    return ("<feed xmlns=\"http://www.w3.org/2005/Atom\"><id>bls.gov:feed:empsit</id><title>Employment Situation</title>"
            f"<updated>{updated}</updated><author><name>Bureau of Labor Statistics Publications</name>"
            f"<uri>https://www.bls.gov</uri></author>{entry() if entries is None else entries}</feed>")


def parse(text=None, now=NOW):
    return employment.parse_employment_feed(ReleaseDocument(text or feed(), NOW, "HTTP source timestamp"), now=now)


def test_current_payroll_and_unemployment_figures_have_distinct_units_and_bases():
    assert [(r.id, r.value, r.unit, r.change_basis) for r in parse().readings] == [
        ("nonfarm_payroll_change", 162000, "jobs", "mom"),
        ("unemployment_rate", 4.1, "percent", "monthly_level")]


def test_feed_publication_preserves_the_actual_clock_instead_of_an_assumed_embargo():
    result = parse()
    assert (result.published_at.isoformat(), result.publication_basis, result.vintage) == (
        "2026-09-04T11:51:08.695000+00:00", "feed_entry", "feed_snapshot")


def test_missing_measured_year_and_adjustment_are_not_inferred_from_the_archive():
    result = parse()
    assert (result.reference_period_label, result.reference_period_start, result.reference_period_end,
            [r.seasonal_adjustment for r in result.readings]) == (
                "August (year not stated)", None, None, ["unspecified", "unspecified"])


def test_a_printed_reference_year_does_not_invent_an_exact_survey_measurement_interval():
    result = parse(feed(entry(title=TITLE.replace("August", "August 2026"),
                              content=CONTENT.replace("August", "August 2026"))))
    assert (result.reference_period_label, result.reference_period_basis,
            result.reference_period_start, result.reference_period_end) == ("August 2026", "reference_month", None, None)


def test_feed_evidence_and_full_archive_navigation_remain_separate():
    result = parse()
    assert (result.source_url, result.release_url, result.retrieved_at, result.source_updated_at) == (
        employment.EMPLOYMENT_FEED_URL, "https://www.bls.gov/news.release/archives/empsit_09042026.htm", NOW, "HTTP source timestamp")


def test_a_december_reference_does_not_borrow_the_january_publication_year():
    result = parse(feed(entry(title=TITLE.replace("August", "December"), content=CONTENT.replace("August", "December"),
        published="2026-01-09T08:30:00-05:00", identifier="empsit-2026_01_09__08_30_00",
        url="https://www.bls.gov/news.release/archives/empsit_01092026.htm")))
    assert result.reference_period_label == "December (year not stated)" and result.reference_period_start is None


@pytest.mark.parametrize("printed,expected", [("-23,000", -23000), ("+57,000", 57000), ("0", 0)])
def test_changed_little_keeps_the_printed_signed_job_count_instead_of_becoming_zero(printed, expected):
    result = parse(feed(entry(
        title=f"Both payroll employment ({printed}) and unemployment rate (4.1%) change little in August",
        content=f"Both total nonfarm payroll employment ({printed}) and the unemployment rate (4.1 percent) changed little in August.")))
    assert result.readings[0].value == expected


def test_a_printed_decline_retains_its_negative_direction():
    result = parse(feed(entry(title=TITLE.replace("increases by 162,000", "edges down 92,000"),
                              content=CONTENT.replace("increased by 162,000", "edged down by 92,000"))))
    assert result.readings[0].value == -92000


def test_a_negative_parenthetical_decline_is_not_negated_twice():
    result = parse(feed(entry(title=TITLE.replace("increases by 162,000", "edges down 92,000"),
        content="Total nonfarm payroll employment edged down in August (-92,000), and the unemployment rate changed little at 4.1 percent.")))
    assert result.readings[0].value == -92000


def test_old_feed_entries_never_supply_revision_consistent_prior_readings():
    old = entry(title=TITLE.replace("August", "July"), content=CONTENT.replace("August", "July"),
                published="2026-08-07T07:50:34.021-04:00", identifier="empsit-2026_08_07__07_50_34",
                url="https://www.bls.gov/news.release/archives/empsit_08072026.htm")
    result = parse(feed(old + entry()))
    assert result.reference_period_label == "August (year not stated)" and all(
        r.prior_period is None and r.prior_estimate is None and r.prior_period_unrevised is None
        and r.change_from_prior_period is None for r in result.readings)


@pytest.mark.parametrize("change", [
    lambda value: value.replace("bls.gov:feed:empsit", "bls.gov:feed:cpi"),
    lambda value: value.replace("<title>Employment Situation</title>", "<title>Regional Employment</title>"),
    lambda value: value.replace("Bureau of Labor Statistics Publications", "Another publisher"),
    lambda value: value.replace("https://www.bls.gov</uri>", "https://bls.gov.evil.test</uri>"),
    lambda value: value.replace("<category>News Release</category>", "<category>Forecast</category>"),
    lambda value: value.replace("empsit_09042026.htm", "empsit_09052026.htm"),
    lambda value: value.replace("empsit_09042026.htm", "cpi_09042026.htm"),
    lambda value: value.replace("empsit_09042026.htm", "empsit_09322026.htm"),
    lambda value: value.replace("empsit_09042026.htm", "empsit_09042026.htm?source=other"),
    lambda value: value.replace("empsit_09042026.htm", "empsit_09042026.htm#other"),
    lambda value: value.replace("empsit-2026_09_04__07_51_08", "empsit-2026_09_04__08_30_00"),
    lambda value: value.replace("https://www.bls.gov/news.release", "https://www.bls.gov.evil.test/news.release"),
    lambda value: value.replace("<content>", "<content type=\"html\">"),
    lambda value: value.replace("<content>", "<content src=\"https://example.test/source\">"),
    lambda value: value.replace("increased by 162,000", "increased by &lt;strong&gt;162,000&lt;/strong&gt;"),
    lambda value: value.replace("increased by 162,000", "increased by <strong>162,000</strong>"),
    lambda value: value.replace("increased by 162,000", "increased by 161,000"),
    lambda value: value.replace("unchanged at 4.1 percent", "unchanged at 4.2 percent"),
    lambda value: value.replace("increased by 162,000 in August", "increased by 162,000 in July"),
    lambda value: value.replace("increases by 162,000 in August", "increases by 162,000 in August 2025").replace("increased by 162,000 in August", "increased by 162,000 in August 2026"),
    lambda value: value.replace("August", "August 2027"),
    lambda value: value.replace("August", "September 2026"),
    lambda value: value.replace("increased by 162,000", "did not increase by 162,000"),
    lambda value: value.replace("increased by 162,000", "increased by approximately 162,000"),
    lambda value: value.replace("nonfarm payroll", "private payroll"),
    lambda value: value.replace("lost jobs.</content>", "lost jobs. Total nonfarm payroll employment increased by 192,000.</content>"),
    lambda value: value.replace("lost jobs.</content>", "lost jobs. The unemployment rate was 9.1 percent.</content>"),
    lambda value: value.replace("lost jobs.</content>", "lost jobs. This release has been revised.</content>"),
    lambda value: value.replace("lost jobs.</content>", "lost jobs. Correction pending.</content>"),
    lambda value: value.replace("lost jobs.</content>", "lost jobs. Withdrawn.</content>"),
    lambda value: value.replace("162,000", "162,00"),
    lambda value: value.replace("162,000", "1e1000"),
    lambda value: value.replace("162,000", "1,000,000,001"),
    lambda value: value.replace("4.1", "101.0"),
    lambda value: value.replace("<published>", f"<published>{PUBLISHED}</published><published>"),
    lambda value: value.replace("<entry>", "<entry><link href=\"https://www.bls.gov/news.release/archives/empsit_09042026.htm\"/>"),
])
def test_conflicting_or_unsupported_source_fields_do_not_publish_attractive_numbers(change):
    with pytest.raises(ValueError):
        parse(change(feed()))


def test_a_downward_verb_with_a_positive_parenthetical_count_is_withheld():
    with pytest.raises(ValueError):
        parse(feed(entry(title=TITLE.replace("increases by 162,000", "edges down 92,000"),
            content="Total nonfarm payroll employment edged down in August (+92,000), and the unemployment rate changed little at 4.1 percent.")))


@pytest.mark.parametrize("clock", ["2026-09-04T07:51:08.695", "2026-09-08T07:51:08.695-04:00",
                                    "2026-13-04T07:51:08-04:00", "2026-09-04T07:51:08-03:60"])
def test_ambiguous_invalid_and_future_source_clocks_are_withheld(clock):
    with pytest.raises(ValueError):
        parse(feed(entry(published=clock), updated=clock))


def test_entry_update_cannot_precede_publication():
    with pytest.raises(ValueError):
        parse(feed(entry(updated="2026-09-03T07:51:08.695-04:00")))


def test_feed_update_cannot_precede_its_latest_entry():
    with pytest.raises(ValueError):
        parse(feed(updated="2026-09-03T07:51:08.695-04:00"))


def test_duplicate_release_identities_do_not_choose_a_winner_by_order():
    with pytest.raises(ValueError):
        parse(feed(entry() + entry()))


def test_malformed_latest_content_does_not_fall_back_to_an_older_valid_entry():
    old = entry(published="2026-08-07T07:50:34.021-04:00", identifier="empsit-2026_08_07__07_50_34",
                url="https://www.bls.gov/news.release/archives/empsit_08072026.htm")
    with pytest.raises(ValueError):
        parse(feed(old + entry(content="The release summary is unavailable.")))


@pytest.mark.parametrize("xml", [
    "<!DOCTYPE feed [<!ENTITY value 'Employment'>]>" + feed(),
    feed() + " " * employment.MAX_BYTES,
    feed(entry() * (employment.MAX_ENTRIES + 1)),
    feed("<wrapper>" + entry() + "</wrapper>"),
    feed().replace("<entry>", "<entry xmlns=\"https://other.test\">"),
    feed().replace("<content>", "<content xmlns=\"https://other.test\">"),
    feed().replace("</entry>", "</wrong>"),
])
def test_xml_size_declarations_entry_count_and_namespace_ambiguity_are_bounded(xml):
    with pytest.raises(ValueError):
        parse(xml)


def test_reader_uses_only_the_fixed_feed_and_preserves_retrieval_metadata(monkeypatch):
    calls = []
    def read(url):
        calls.append(url)
        return SimpleNamespace(text=feed(), checked_at=NOW, updated_at="HTTP timestamp", error=None)
    monkeypatch.setattr(employment, "fetch_schedule", read)
    result = employment.read_employment_feed()
    assert (calls, result.retrieved_at, result.source_updated_at) == ([employment.EMPLOYMENT_FEED_URL], NOW, "HTTP timestamp")


def test_reader_access_failure_remains_unavailable(monkeypatch):
    monkeypatch.setattr(employment, "fetch_schedule", lambda *_: SimpleNamespace(text=None, error="HTTP 403"))
    with pytest.raises(ValueError):
        employment.read_employment_feed()
