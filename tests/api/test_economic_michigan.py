"""Official Michigan snapshots preserve table ownership and unknown clocks."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from bs4 import BeautifulSoup

from api.runtime import Availability
from api.services import economic_michigan as source

FIXTURE = Path(__file__).parents[1] / "fixtures/economic_michigan/august_2026_final.html"
NOW = datetime(2026, 9, 7, 23, tzinfo=timezone.utc)
RETRIEVED = datetime(2026, 9, 7, 21, 53, 55, tzinfo=timezone.utc)


def document(text=None, **changes):
    text = FIXTURE.read_text() if text is None else text
    return replace(source.MichiganDocument(text, sha256(text.encode()).hexdigest(), RETRIEVED,
                                          "Mon, 07 Sep 2026 13:58:02 GMT"), **changes)


def parse(text=None, **changes):
    return source.parse_michigan_page(document(text, **changes), now=NOW)


def changed(mutator):
    soup = BeautifulSoup(FIXTURE.read_text(), "html.parser")
    mutator(soup)
    return str(soup)


def cell_change(row, column, text):
    return changed(lambda soup: setattr(soup.select("#front_table tr")[row].find_all("td", recursive=False)[column], "string", text))


def test_actual_page_preserves_all_three_indices_and_both_printed_comparisons():
    readings = parse().readings
    assert [(row.id, row.value, row.prior_period.value, row.prior_year.value,
             row.percent_change_from_prior_period, row.percent_change_from_prior_year) for row in readings] == [
        ("consumer_sentiment", 51.7, 55.2, 58.2, -6.3, -11.2),
        ("current_conditions", 51.9, 54.8, 61.7, -5.3, -15.9),
        ("consumer_expectations", 51.5, 55.4, 55.9, -7.0, -7.9)]


def test_the_upcoming_release_clock_interview_dates_and_http_header_never_supply_publication_metadata():
    result = parse()
    assert (result.published_at, result.published_date, result.publication_precision,
            result.publication_basis, result.reference_period_start, result.reference_period_end,
            result.reference_period_label, result.estimate_stage, result.retrieved_at, result.source_updated_at) == (
        None, None, "unknown", "official_page_snapshot", None, None, "August 2026", "final", RETRIEVED,
        "Mon, 07 Sep 2026 13:58:02 GMT")


def test_prior_month_and_year_are_same_snapshot_values_not_a_preliminary_vintage():
    row = parse().readings[0]
    assert (row.prior_period.period_label, row.prior_year.period_label, row.prior_period.estimate_stage,
            row.prior_period.source_url, row.prior_estimate, row.prior_period_unrevised,
            row.change_from_prior_period, row.seasonal_adjustment) == (
        "July 2026", "August 2025", None, None, None, None, None, "unspecified")


def test_exact_source_bytes_have_a_stable_hash_and_source_excerpt_preserves_printed_precision():
    result = parse()
    assert (result.source_sha256, "51.7" in result.readings[0].source_excerpt,
            "-7.0%" in result.readings[2].source_excerpt) == (
        sha256(FIXTURE.read_bytes()).hexdigest(), True, True)


def test_preliminary_heading_remains_preliminary_without_inventing_a_final_revision():
    result = parse(FIXTURE.read_text().replace("Final Results for", "Preliminary Results for"))
    assert (result.estimate_stage, result.readings[0].prior_estimate) == ("preliminary", None)


def test_explicit_january_header_geometry_preserves_the_previous_months_older_year():
    # Synthetic rollover geometry of the observed table, not a fetched January
    # release or a claim that its August sample values occurred in January.
    def rollover(soup):
        soup.h1.string = "Preliminary Results for January 2026"
        rows = soup.select("#front_table tr")
        for index, value in enumerate(["", "Jan", "Dec", "Jan", "M-M", "Y-Y"]):
            rows[0].find_all("td")[index].string = value
        for index, value in enumerate(["", "2026", "2025", "2025", "Change", "Change"]):
            rows[1].find_all("td")[index].string = value
    row = parse(changed(rollover)).readings[0]
    assert (row.prior_period.period_label, row.prior_year.period_label) == ("December 2025", "January 2025")


@pytest.mark.parametrize("row,column,value", [
    (0, 1, "Sep"), (0, 2, "Jun"), (0, 3, "Jul"), (0, 4, "Points"), (0, 5, "M-M"),
    (1, 1, "2025"), (1, 2, "2025"), (1, 3, "2024"), (1, 4, "Revised"),
    (2, 0, "Expected Consumer Sentiment"), (2, 1, "51.7*"), (2, 1, "51.70"),
    (2, 1, "-51.7"), (2, 2, "0.0"), (2, 4, "6.3%"), (2, 5, "-0.1%"), (3, 4, "-5.3 points"),
])
def test_wrong_period_ownership_units_and_unreconciled_changes_withhold_the_snapshot(row, column, value):
    with pytest.raises(ValueError):
        parse(cell_change(row, column, value))


@pytest.mark.parametrize("fault", ["extra_row", "missing_row", "extra_cell", "swapped_series", "duplicate_table",
                                    "duplicate_heading", "detached_heading", "new_caption", "rowspan", "colspan",
                                    "hidden", "inert", "aria_hidden", "style", "hidden_class", "nested_value", "comment", "script", "withdrawn", "struck"])
def test_ambiguous_hidden_or_unsupported_result_markup_cannot_select_an_arbitrary_table(fault):
    def mutate(soup):
        table = soup.select_one("#front_table"); rows = table.find_all("tr"); cell = rows[2].find_all("td")[1]
        if fault == "extra_row": table.append(BeautifulSoup(str(rows[2]), "html.parser").tr)
        elif fault == "missing_row": rows[-1].decompose()
        elif fault == "extra_cell": rows[2].append(soup.new_tag("td"))
        elif fault == "swapped_series": rows[3].insert_before(rows[4].extract())
        elif fault == "duplicate_table": soup.body.append(BeautifulSoup(str(table), "html.parser").table)
        elif fault == "duplicate_heading": soup.body.append(BeautifulSoup(str(soup.h1), "html.parser").h1)
        elif fault == "detached_heading": soup.body.append(soup.h1.extract())
        elif fault == "new_caption": table.append(soup.new_tag("caption"))
        elif fault in {"rowspan", "colspan", "hidden", "inert"}: cell[fault] = "1"
        elif fault == "aria_hidden": table["aria-hidden"] = "true"
        elif fault == "style": cell["style"] = "display: none"
        elif fault == "hidden_class": table.parent["class"] = ["grid_10", "hidden"]
        elif fault == "nested_value": cell.string = ""; cell.append(BeautifulSoup("<span>51.7</span>", "html.parser").span)
        elif fault == "comment": cell.append(BeautifulSoup("<!-- old 99.9 -->", "html.parser"))
        elif fault in {"withdrawn", "struck"}: soup.select_one("#content").wrap(soup.new_tag("del" if fault == "withdrawn" else "s"))
        else: soup.body.append(soup.new_tag("script"))
    with pytest.raises(ValueError):
        parse(changed(mutate))


@pytest.mark.parametrize("qualification", [
    "Correction: The consumer sentiment index is 60.0.",
    "The table figures are provisional.",
    "These results are hypothetical.",
    "The table above excludes lower-income households.",
    "The values above are in thousands.",
    "The index is seasonally adjusted.",
    "Current Economic Conditions is instead 99.9.",
    "These results are for Republicans only.",
    "The figures above have been updated to 60.0.",
    "The August headline index reading is 60.0.",
    "The August readings reflect only high-income households.",
])
@pytest.mark.parametrize("location", ["inside", "outside", "main", "commentary"])
def test_unknown_scope_corrections_and_alternative_values_withhold_the_current_snapshot(qualification, location):
    def append(soup):
        if location == "commentary":
            soup.select_one("#richnote > div").append(" " + qualification)
            return
        note = soup.new_tag("p"); note.string = qualification
        owner = soup.select_one("#front_table").parent if location == "inside" else soup.select_one("#home") if location == "outside" else soup.select_one("#content")
        owner.append(note)
    with pytest.raises(ValueError):
        parse(changed(append))


@pytest.mark.parametrize("changes", [{"sha256": "a" * 64}, {"sha256": "A" * 64},
                                    {"retrieved_at": NOW + timedelta(seconds=1)},
                                    {"retrieved_at": NOW.replace(tzinfo=None)}])
def test_changed_bytes_or_invalid_retrieval_clocks_cannot_be_accepted(changes):
    with pytest.raises(ValueError):
        parse(**changes)


def test_a_future_results_month_is_not_made_published_by_an_upcoming_notice():
    with pytest.raises(ValueError):
        parse(FIXTURE.read_text().replace("Final Results for August 2026", "Final Results for October 2026"))


def test_rounding_intervals_accept_a_possible_printed_change_without_inventing_extra_precision():
    assert source._reconciles(Decimal("51.7"), Decimal("55.2"), Decimal("-6.2"))


def test_rounding_intervals_reject_a_change_outside_all_possible_printed_values():
    assert not source._reconciles(Decimal("51.7"), Decimal("55.2"), Decimal("-6.0"))


class Response:
    def __init__(self, content=None, status=200, content_type="text/html; charset=utf-8"):
        self.content = FIXTURE.read_bytes() if content is None else content
        self.status_code = status
        self.headers = {"Content-Type": content_type, "Last-Modified": "Mon, 07 Sep 2026 13:58:02 GMT"}
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def iter_content(self, size):
        for start in range(0, len(self.content), size):
            yield self.content[start:start + size]


def test_reader_uses_one_fixed_url_without_redirects_and_hashes_the_exact_received_bytes(monkeypatch):
    get = Mock(return_value=Response()); monkeypatch.setattr(source.requests, "get", get)
    result = source.read_michigan_page()
    assert (get.call_args.args, get.call_args.kwargs["allow_redirects"], get.call_args.kwargs["timeout"],
            result.sha256, result.retrieved_at.tzinfo is not None) == (
        (source.MICHIGAN_URL,), False, (3, 8), sha256(FIXTURE.read_bytes()).hexdigest(), True)


@pytest.mark.parametrize("response", [Response(status=403), Response(status=302), Response(content_type="application/json"),
                                      Response(content=b"x" * (source.MAX_RESPONSE_BYTES + 1)), Response(content=b"\xff")])
def test_blocked_wrong_or_oversized_sources_do_not_fall_back_to_another_location(monkeypatch, response):
    get = Mock(return_value=response); monkeypatch.setattr(source.requests, "get", get)
    with pytest.raises((ValueError, UnicodeError)):
        source.read_michigan_page()
    assert get.call_count == 1


def test_a_slow_stream_exceeds_the_same_bounded_download_deadline(monkeypatch):
    monkeypatch.setattr(source.requests, "get", lambda *a, **k: Response())
    monkeypatch.setattr(source.time, "monotonic", Mock(side_effect=[0, 9]))
    with pytest.raises(ValueError):
        source.read_michigan_page()


@pytest.fixture
def service(monkeypatch):
    source.michigan_releases.clear()
    read = Mock(return_value=document()); monkeypatch.setattr(source, "read_michigan_page", read)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None): return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)
    monkeypatch.setattr(source, "datetime", Clock)
    yield read
    source.michigan_releases.clear()


def test_service_returns_the_verified_current_snapshot_and_reuses_its_bounded_cache(service):
    first, second = source.michigan_releases(), source.michigan_releases()
    assert (first.availability, len(first.releases), first.is_synthetic, first == second, service.call_count) == (
        Availability.HEALTHY, 1, False, True, 1)


@pytest.mark.parametrize("error", [requests.Timeout("private details"), ValueError("private details")])
def test_service_withholds_transport_and_content_failures_without_substitution_or_private_errors(service, error):
    service.side_effect = error
    result = source.michigan_releases()
    assert (result.availability, result.releases, "private details" in " ".join(result.notes)) == (Availability.UNAVAILABLE, [], False)


@pytest.mark.parametrize("fault", ["wrong_family", "wrong_source", "wrong_hash", "wrong_time", "published_clock", "missing",
                                    "duplicate", "wrong_unit", "nan", "missing_prior", "wrong_change_basis", "point_difference"])
def test_service_revalidates_copied_models_and_requires_the_exact_complete_source_contract(service, monkeypatch, fault):
    result = parse()
    if fault == "wrong_family": result = result.model_copy(update={"family": "cpi"})
    elif fault == "wrong_source": result = result.model_copy(update={"source_url": "https://example.com/"})
    elif fault == "wrong_hash": result = result.model_copy(update={"source_sha256": "a" * 64})
    elif fault == "wrong_time": result = result.model_copy(update={"retrieved_at": NOW})
    elif fault == "published_clock": result = result.model_copy(update={"published_at": NOW})
    elif fault == "missing": result = result.model_copy(update={"readings": result.readings[:2]})
    elif fault == "duplicate": result = result.model_copy(update={"readings": [*result.readings, result.readings[0]]})
    else:
        changes = {"wrong_unit": {"unit": "percent"}, "nan": {"value": float("nan")},
                   "missing_prior": {"prior_year": None}, "wrong_change_basis": {"change_basis": "mom"},
                   "point_difference": {"change_from_prior_period": -3.5}}[fault]
        result = result.model_copy(update={"readings": [result.readings[0].model_copy(update=changes), *result.readings[1:]]})
    monkeypatch.setattr(source, "parse_michigan_page", lambda *a, **k: result)
    actual = source.michigan_releases()
    assert (actual.availability, actual.releases) == (Availability.UNAVAILABLE, [])


def test_zero_index_rounding_cannot_imply_a_negative_underlying_index():
    assert not source._reconciles(Decimal("0.0"), Decimal("55.2"), Decimal("-100.1"))


def test_future_month_guard_uses_the_publishers_eastern_calendar_not_utc_midnight():
    text = FIXTURE.read_text().replace("Final Results for August 2026", "Preliminary Results for September 2026")
    with pytest.raises(ValueError, match="future results month"):
        parse(text, retrieved_at=datetime(2026, 9, 1, 0, 30, tzinfo=timezone.utc))
