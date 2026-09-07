"""Source-bound policy decisions; fixtures are official calendar/statement extracts."""
from dataclasses import replace
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from bs4 import BeautifulSoup
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import requests

from api import runtime
from api.routes.economic_releases import router
from api.services import economic_fomc as source, economic_releases as service

NOW = datetime(2026, 9, 7, 19, tzinfo=timezone.utc)
LATEST = source.ORIGIN + "/newsevents/pressreleases/monetary20260729a.htm"
PRIOR = source.ORIGIN + "/newsevents/pressreleases/monetary20260617a.htm"
FIXTURES = Path(__file__).parents[1] / "fixtures"


def document(name="latest", *, content=None, url=None, **changes):
    text = (FIXTURES / f"fomc_{name}.html").read_text() if content is None else content
    url = url or {"latest": LATEST, "prior": PRIOR, "calendar": source.CALENDAR_URL}[name]
    return replace(source.FomcDocument(url, text, NOW, sha256(text.encode()).hexdigest()), **changes)


def parse(doc=None, *, latest=True):
    doc = doc or document()
    link = source.StatementLink(doc.url, source._statement_url(doc.url)[1])
    return source.parse_statement(doc, link, now=NOW, latest=latest)


def altered(old, new, name="latest"):
    value = document(name)
    assert old in value.content
    return document(name, content=value.content.replace(old, new))


def test_calendar_selects_only_latest_two_published_statement_links_not_minutes_or_strategy():
    assert source.statement_links(document("calendar"), now=NOW) == [source.StatementLink(LATEST, date(2026, 7, 29)), source.StatementLink(PRIOR, date(2026, 6, 17))]


def test_actual_adopted_range_is_one_reading_and_dissenting_raise_is_not_the_decision():
    result = parse()
    assert [(r.id, r.value, r.upper_value, r.unit, r.change_basis) for r in result.readings] == [("federal_funds_target_range", 3.5, 3.75, "percent", "target_range")]


def test_policy_decision_preserves_publication_date_without_inventing_an_effective_day_or_measured_interval():
    result = parse()
    assert (result.published_at.isoformat(), result.decision_date, result.effective_date,
            result.reference_period_basis, result.reference_period_start, result.reference_period_end) == (
        "2026-07-29T18:00:00+00:00", date(2026, 7, 29), None, "policy_decision", None, None)


def test_maintain_wording_does_not_fabricate_a_prior_range():
    assert parse().readings[0].prior_period is None


def test_explicit_effective_date_remains_distinct_from_publication_and_decision():
    result = parse(altered("percent, in support", "percent, effective July 30, 2026, in support"))
    assert (result.decision_date, result.effective_date) == (date(2026, 7, 29), date(2026, 7, 30))


@pytest.mark.parametrize("wording,expected", [
    ("maintain the target range for the federal funds rate at 0 to 1/4 percent", (0, 0.25)),
    ("lower the target range for the federal funds rate by 1/4 percentage point to 3.25 to 3.5 percent", (3.25, 3.5)),
    ("raise the target range for the federal funds rate by 1/2 percentage point to 4 to 4-1/4 percent", (4, 4.25)),
])
def test_supported_fraction_and_decimal_ranges_preserve_explicit_endpoints(wording, expected):
    result = parse(altered("maintain the target range for the federal funds rate at 3-1/2 to 3-3/4 percent", wording))
    assert (result.readings[0].value, result.readings[0].upper_value) == expected


@pytest.mark.parametrize("old,new", [
    ("July 29, 2026", "July 28, 2026"),
    ("2:00 p.m. EDT", "2:00 p.m. EST"),
    ("2:00 p.m. EDT", "14:00 p.m. EDT"),
    ("2:00 p.m. EDT", "2:00 p.m. EDT (time subject to confirmation)"),
    ("2:00 p.m. EDT", "2:00 p.m. EDT\n(release delayed)"),
    ("Federal Reserve issues FOMC statement", "Federal Reserve publishes FOMC minutes"),
    ("3-1/2 to 3-3/4 percent", "3-3/4 to 3-1/2 percent"),
    ("3-1/2 to 3-3/4 percent", "3-3/2 to 3-3/4 percent"),
    ("3-1/2 to 3-3/4 percent", "NaN to 3-3/4 percent"),
    ("3-1/2 to 3-3/4 percent", "3-1/2 to 3-3/4 basis points"),
    ("The Committee decided to maintain", "The Committee might maintain"),
    ("The Committee decided to maintain", "If inflation falls, the Committee decided to maintain"),
    ("percent, in support", "percent, subject to later confirmation, in support"),
    ("percent, in support", "percent, effective July 28, 2026, in support"),
    ("maintain the target range", "maintain the target range" + " by 1/4 percentage point"),
])
def test_wrong_dates_qualified_clocks_or_unsupported_policy_claims_withhold_the_release(old, new):
    with pytest.raises(ValueError):
        parse(altered(old, new))


@pytest.mark.parametrize("extra", [
    "The Committee decided to raise the target range for the federal funds rate to 4 to 4-1/4 percent.",
    "The target range is instead 4 to 4-1/4 percent.",
    "This range remains subject to a later vote.",
    "Correction: the published decision is withdrawn.",
    "For release at 2:00 p.m. EDT",
    "The decision above has been amended to 4 to 4-1/4 percent.",
    "The decision above remains provisional pending a final vote.",
])
def test_late_source_qualifications_do_not_leave_an_earlier_matching_decision_valid(extra):
    doc = document();soup = BeautifulSoup(doc.content, "html.parser")
    body = soup.select("#article > .col-md-8")[-1]
    tag=soup.new_tag("p");tag.string=extra;body.append(tag)
    with pytest.raises(ValueError):
        parse(document(content=str(soup)))


def test_statement_cannot_be_reassigned_to_a_different_calendar_source_or_date():
    with pytest.raises(ValueError):
        source.parse_statement(document(), source.StatementLink(PRIOR, date(2026, 6, 17)), now=NOW, latest=True)


@pytest.mark.parametrize("old,new", [
    ("2026 FOMC Meetings", "2025 FOMC Meetings"),
    ("28-29</div>", "27-28</div>"),
    ("monetary20260729a.htm", "monetary20260730a.htm"),
    ("monetary20260729a1.pdf", "monetary20260728a1.pdf"),
    ("/newsevents/pressreleases/monetary20260729a.htm", "https://example.com/monetary20260729a.htm"),
    ("monetary20260729a.htm", "monetary20260729a1.htm"),
    ("monetary20260729a.htm", "monetary20260729a.htm?different=source"),
    ("monetary20260729a.htm", "monetary20260729a.htm#qualified"),
])
def test_calendar_owner_and_paired_statement_identity_must_agree(old, new):
    with pytest.raises(ValueError):
        source.statement_links(altered(old, new, "calendar"), now=NOW)


def test_duplicate_calendar_rows_cannot_win_by_order():
    doc=document("calendar");soup=BeautifulSoup(doc.content,"html.parser")
    row=soup.find("a",href="/newsevents/pressreleases/monetary20260729a.htm").find_parent(class_="fomc-meeting")
    row.parent.append(BeautifulSoup(str(row),"html.parser"))
    with pytest.raises(ValueError):
        source.statement_links(document("calendar",content=str(soup)),now=NOW)


def test_january_selection_uses_previous_year_statement_without_inventing_another_meeting():
    clock=datetime(2026,2,1,tzinfo=timezone.utc)
    doc=document("calendar",retrieved_at=clock)
    links=source.statement_links(doc,now=clock)
    assert [link.decision_date for link in links] == [date(2026,1,28),date(2025,12,10)]


def test_same_day_future_publication_cannot_be_treated_as_already_released():
    clock=datetime(2026,7,29,17,tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        source.parse_statement(document(retrieved_at=clock),source.StatementLink(LATEST,date(2026,7,29)),now=clock,latest=True)


@pytest.fixture
def reads(monkeypatch):
    source.fomc_releases.clear()
    documents={source.CALENDAR_URL:document("calendar"),LATEST:document(),PRIOR:document("prior")}
    calls=[]
    def read(url):
        calls.append(url)
        value=documents[url]
        if isinstance(value,Exception):raise value
        return value
    monkeypatch.setattr(source,"read_fomc",read)
    monkeypatch.setattr(runtime,"runtime_status",lambda:SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    # Source fixtures have a fixed retrieval clock; the service's current clock
    # is real and later than these source publications, without future fixtures.
    for url,doc in list(documents.items()):documents[url]=replace(doc,retrieved_at=datetime(2026,9,7,12,tzinfo=timezone.utc))
    yield SimpleNamespace(documents=documents,calls=calls)
    source.fomc_releases.clear()


def test_service_reads_only_calendar_and_two_statement_pages_and_keeps_prior_source_identity(reads):
    result=service.economic_releases_view("fomc");prior=result.releases[0].readings[0].prior_period
    assert (set(reads.calls),result.availability,prior.value,prior.upper_value,prior.source_url,prior.published_at.isoformat()) == (
        {source.CALENDAR_URL,LATEST,PRIOR},runtime.Availability.HEALTHY,3.5,3.75,PRIOR,"2026-06-17T18:00:00+00:00")


def test_missing_prior_leaves_latest_readable_without_fabrication_from_maintain(reads):
    reads.documents[PRIOR]=ValueError("Private unavailable source")
    result=service.economic_releases_view("fomc")
    assert (result.availability,len(result.releases),result.releases[0].readings[0].prior_period) == (runtime.Availability.DEGRADED,1,None)


def test_failed_latest_is_not_replaced_by_the_older_statement(reads):
    reads.documents[LATEST]=ValueError("Private unavailable source")
    result=service.economic_releases_view("fomc")
    assert (result.availability,result.releases,"Private" in " ".join(result.notes)) == (runtime.Availability.UNAVAILABLE,[],False)


def test_calendar_failure_never_reads_unverified_statement_urls(reads):
    reads.documents[source.CALENDAR_URL]=ValueError()
    result=service.economic_releases_view("fomc")
    assert (result.releases,reads.calls) == ([],[source.CALENDAR_URL])


def test_repeated_requests_reuse_one_bounded_family_snapshot(reads):
    first=service.economic_releases_view("fomc");second=service.economic_releases_view("fomc")
    assert (first,len(reads.calls)) == (second,3)


def test_demo_is_offline_even_when_a_real_fomc_snapshot_is_cached(reads,monkeypatch):
    service.economic_releases_view("fomc")
    monkeypatch.setattr(runtime,"runtime_status",lambda:SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    result=service.economic_releases_view("fomc")
    assert (result.is_synthetic,result.releases,len(reads.calls)) == (True,[],3)


def test_api_serializes_one_range_with_its_prior_decision_and_no_inferred_effective_date(reads):
    app=FastAPI();app.include_router(router)
    with TestClient(app) as client:response=client.get("/api/calendar/economic/releases?family=fomc")
    release=response.json()["releases"][0]
    assert (response.status_code,release["decision_date"],release["effective_date"],release["readings"][0]["upper_value"],release["readings"][0]["prior_period"]["source_url"]) == (200,"2026-07-29",None,3.75,PRIOR)


@pytest.mark.parametrize("url", ["http://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", "https://example.com",LATEST+"?a=1",LATEST+"#x",LATEST.replace("a.htm","a1.htm"),"/newsevents/pressreleases/monetary20260729a.htm"])
def test_reader_rejects_nonallowlisted_url_before_network(monkeypatch,url):
    monkeypatch.setattr(requests,"get",lambda *args,**kwargs:pytest.fail("Unsupported URL reached network"))
    with pytest.raises(ValueError):source.read_fomc(url)


def test_source_comment_does_not_become_visible_policy_qualification():
    doc=altered("<p>The Committee decided", "<!-- Source formatting comment --> <p>The Committee decided")
    assert parse(doc).readings[0].value == 3.5


def test_conflicting_claim_in_a_separate_source_column_is_not_ignored():
    doc=document();soup=BeautifulSoup(doc.content,"html.parser")
    column=soup.select("#article > .col-md-4")[-1]
    paragraph=soup.new_tag("p");paragraph.string="The target range is instead 4 to 4.25 percent.";column.append(paragraph)
    with pytest.raises(ValueError):parse(document(content=str(soup)))


@pytest.mark.parametrize("extra", ["The target range for the federal funds rate is instead 4 to 4-1/4 percent.",
                                   "The release time above is provisional."])
def test_statement_qualifications_directly_under_article_are_not_ignored(extra):
    soup=BeautifulSoup(document().content,"html.parser")
    paragraph=soup.new_tag("p");paragraph.string=extra;soup.select_one("#article").append(paragraph)
    with pytest.raises(ValueError):parse(document(content=str(soup)))


@pytest.mark.parametrize("location", ["raw_article", "heading"])
def test_policy_qualification_cannot_hide_in_raw_article_text_or_extra_heading_content(location):
    soup=BeautifulSoup(document().content,"html.parser")
    text="The target range for the federal funds rate is instead 4 to 4-1/4 percent."
    if location=="raw_article":soup.select_one("#article").append(text)
    else:
        paragraph=soup.new_tag("p");paragraph.string=text;soup.select_one("#article > .heading").append(paragraph)
    with pytest.raises(ValueError):parse(document(content=str(soup)))


def test_negative_approval_cannot_establish_an_adopted_policy_statement():
    with pytest.raises(ValueError):
        parse(altered("approved the following statement for release", "did not approve the following statement for release"))


@pytest.mark.parametrize("mutation", ["lowercase_label", "wrapped_row", "wrapped_label"])
def test_unrecognised_latest_statement_geometry_cannot_silently_select_older_meetings(mutation):
    soup=BeautifulSoup(document("calendar").content,"html.parser")
    row=soup.find("a",href="/newsevents/pressreleases/monetary20260729a.htm").find_parent(class_="fomc-meeting")
    label=row.find("strong",string="Statement:")
    if mutation=="lowercase_label":label.string="statement:"
    elif mutation=="wrapped_row":row.wrap(soup.new_tag("div"))
    else:label.wrap(soup.new_tag("p"))
    with pytest.raises(ValueError):source.statement_links(document("calendar",content=str(soup)),now=NOW)


@pytest.mark.parametrize("action,prior_range", [
    ("maintain", "3-1/4 to 3-1/2"),
    ("raise", "4 to 4-1/4"),
    ("lower", "3 to 3-1/4"),
    ("raise", "3-1/2 to 3-3/4"),
    ("raise", "3-1/2 to 3-1/2"),
    ("raise", "3-1/4 to 3-3/4"),
])
def test_conflicting_adjacent_adopted_actions_withhold_prior_comparison_but_keep_latest(reads,action,prior_range):
    prior=altered("3-1/2 to 3-3/4",prior_range,"prior")
    latest=altered("maintain the target range for the federal funds rate at",action+" the target range for the federal funds rate at")
    reads.documents[PRIOR]=replace(prior,retrieved_at=reads.documents[PRIOR].retrieved_at)
    reads.documents[LATEST]=replace(latest,retrieved_at=reads.documents[LATEST].retrieved_at)
    result=service.economic_releases_view("fomc")
    assert (result.availability,len(result.releases),result.releases[0].readings[0].prior_period,"intervening decision" in " ".join(result.notes)) == (runtime.Availability.DEGRADED,1,None,True)


@pytest.mark.parametrize("prior_range,availability", [
    ("3-1/4 to 3-1/2",runtime.Availability.HEALTHY),
    ("3 to 3-1/4",runtime.Availability.DEGRADED),
    ("3-1/4 to 3-1/4",runtime.Availability.DEGRADED),
])
def test_printed_change_must_reconcile_each_endpoint_of_the_separate_prior_source(reads,prior_range,availability):
    prior=altered("3-1/2 to 3-3/4",prior_range,"prior")
    latest=altered("maintain the target range for the federal funds rate at", "raise the target range for the federal funds rate by 1/4 percentage point to")
    reads.documents[PRIOR]=replace(prior,retrieved_at=reads.documents[PRIOR].retrieved_at)
    reads.documents[LATEST]=replace(latest,retrieved_at=reads.documents[LATEST].retrieved_at)
    result=service.economic_releases_view("fomc")
    assert result.availability == availability


class Response:
    status_code=200
    headers={"Content-Type":"text/html"}
    chunks=[b"<html>official source</html>"]
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def iter_content(self,size):yield from self.chunks


def test_reader_preserves_fixed_url_timeout_no_redirects_hash_and_source_update(monkeypatch):
    response=Response();response.headers={"Content-Type":"text/html; charset=utf-8","Last-Modified":"July29 update"}
    calls=[];monkeypatch.setattr(requests,"get",lambda *args,**kwargs:calls.append((args,kwargs)) or response)
    result=source.read_fomc(LATEST)
    assert (result.url,result.sha256,result.source_updated_at,calls[0][1]["timeout"],calls[0][1]["allow_redirects"]) == (
        LATEST,sha256(b"<html>official source</html>").hexdigest(),"July29 update",(3,6),False)


@pytest.mark.parametrize("status,headers,chunks",[(403,{"Content-Type":"text/html"},[b"blocked"]),
    (302,{"Content-Type":"text/html","Location":"https://example.com"},[b"redirect"]),
    (200,{"Content-Type":"application/json"},[b"{}"]),
    (200,{"Content-Type":"text/html","Content-Length":"250001"},[b"small"]),
    (200,{"Content-Type":"text/html"},[b"x"*250001])])
def test_http_blocks_redirects_types_and_size_limits_do_not_produce_a_document(monkeypatch,status,headers,chunks):
    response=Response();response.status_code=status;response.headers=headers;response.chunks=chunks
    monkeypatch.setattr(requests,"get",lambda *args,**kwargs:response)
    with pytest.raises(ValueError):source.read_fomc(LATEST)


def test_source_read_slot_is_released_after_transport_failure(monkeypatch):
    monkeypatch.setattr(requests,"get",lambda *args,**kwargs:(_ for _ in ()).throw(requests.Timeout()))
    with pytest.raises(requests.Timeout):source.read_fomc(LATEST)
    acquired=[source._READ_SLOTS.acquire(blocking=False),source._READ_SLOTS.acquire(blocking=False)]
    for held in acquired:
        if held:source._READ_SLOTS.release()
    assert acquired==[True,True]


def test_busy_source_reader_does_not_start_another_request(monkeypatch):
    assert source._READ_SLOTS.acquire(blocking=False)
    assert source._READ_SLOTS.acquire(blocking=False)
    monkeypatch.setattr(requests,"get",lambda *args,**kwargs:pytest.fail("Busy source reached network"))
    try:
        with pytest.raises(RuntimeError,match="busy"):source.read_fomc(LATEST)
    finally:
        source._READ_SLOTS.release();source._READ_SLOTS.release()
