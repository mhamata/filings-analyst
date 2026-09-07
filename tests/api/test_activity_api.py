"""Company activity identifies source records without treating context as evidence."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.routes.activity import router
from api.services import activity, activity_sources as sources

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
ACCESSION = "0000320193-26-000001"
SOURCE = f"https://www.sec.gov/Archives/edgar/data/320193/{ACCESSION.replace('-', '')}/form4.xml"


@pytest.fixture(autouse=True)
def fresh_activity():
    for function in (activity._news, activity._events, activity._insiders): function.clear()
    yield
    for function in (activity._news, activity._events, activity._insiders): function.clear()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client: yield client


def headline(**fields):
    return {"title": "AAPL business update", "publisher": "Example Press", "link": "https://example.com/news/apple", "providerPublishTime": NOW.timestamp()-60, "relatedTickers": ["AAPL"], **fields}


def ownership_xml(code="S", price="100", shares="10", direction="D", form="4", extra_owner="", derivative=False):
    table = "derivative" if derivative else "nonDerivative"
    return f'''<?xml version="1.0"?><ownershipDocument><documentType>{form}</documentType>
    <issuer><issuerCik>320193</issuerCik><issuerTradingSymbol>AAPL</issuerTradingSymbol></issuer>
    <reportingOwner><reportingOwnerId><rptOwnerCik>1234</rptOwnerCik><rptOwnerName>Example Officer</rptOwnerName></reportingOwnerId><reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CFO</officerTitle></reportingOwnerRelationship></reportingOwner>{extra_owner}
    <{table}Table><{table}Transaction><securityTitle><value>Common shares</value></securityTitle>
    <transactionDate><value>2026-09-03</value></transactionDate><transactionCoding><transactionCode>{code}</transactionCode></transactionCoding>
    <transactionAmounts><transactionShares><value>{shares}</value></transactionShares><transactionPricePerShare><value>{price}</value><footnoteId id="F1"/></transactionPricePerShare><transactionAcquiredDisposedCode><value>{direction}</value></transactionAcquiredDisposedCode></transactionAmounts>
    <postTransactionAmounts><sharesOwnedFollowingTransaction><value>500</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
    <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature>
    </{table}Transaction></{table}Table><footnotes><footnote id="F1">Weighted average price; individual trades ranged from 99 to 101.</footnote></footnotes></ownershipDocument>'''.encode()


def parse(content):
    return sources.parse_form4(content, issuer_cik=320193, accession=ACCESSION, filing_date=date(2026, 9, 4), source_url=SOURCE, fetched_at=NOW)


@pytest.mark.parametrize("kind", ["news", "events", "insiders"])
def test_demo_activity_is_explicitly_synthetic_and_has_no_external_source_links(client, kind):
    body = client.get(f"/api/companies/AAPL/activity/{kind}").json()
    assert (body["kind"], body["is_synthetic"], body["source_url"], body["checked_at"]) == (kind, True, None, "2026-09-06T12:00:00Z")


def test_demo_event_identity_is_the_exact_reader_fixture(client):
    event = client.get("/api/companies/AAPL/activity/events").json()["events"][0]
    assert (event["accession"], event["filing_date"], event["can_read"]) == ("demo-AAPL-8-K-2026-Q2", "2026-07-27", True)


def test_activity_route_rejects_unknown_feed_names(client):
    assert client.get("/api/companies/AAPL/activity/anything").status_code == 422


@pytest.mark.parametrize("kind,reader", [("news", "news_read"), ("insiders", "sec_read")])
def test_live_source_failure_returns_no_synthetic_replacement(live, monkeypatch, kind, reader):
    monkeypatch.setattr(sources, reader, lambda *_, **__: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(activity, "_company", lambda _: {"cik": 320193})
    result = activity.activity_view("AAPL", kind)
    assert (result.availability, result.is_synthetic, result.news, result.transactions) == (runtime.Availability.UNAVAILABLE, False, [], [])


def test_headlines_preserve_publisher_publication_time_and_safe_link():
    item = sources.parse_news({"news": [headline()]}, "AAPL", NOW)[0][0]
    assert (item.publisher, item.published_at, item.url, item.category) == ("Example Press", NOW-timedelta(seconds=60), "https://example.com/news/apple", "company")


@pytest.mark.parametrize("change", [{"link": "javascript:alert(1)"}, {"relatedTickers": ["MSFT"]}, {"providerPublishTime": None}, {"publisher": None}, {"providerPublishTime": NOW.timestamp()+3600}])
def test_incomplete_or_unrelated_headline_metadata_is_not_presented_as_company_news(change):
    assert sources.parse_news({"news": [headline(**change)]}, "AAPL", NOW) == ([], 1)


def test_regulatory_filters_are_explicit_keyword_classification():
    item = sources.parse_news({"news": [headline(title="Court hears industry dispute")]}, "AAPL", NOW)[0][0]
    assert (item.category, "headline keywords" in item.classification_note) == ("regulatory", True)


def test_form4_retains_owner_identity_role_filed_code_and_footnotes():
    transaction = parse(ownership_xml())[0]
    assert (transaction.owners[0].name, transaction.owners[0].officer_title, transaction.code, transaction.footnotes) == (
        "Example Officer", "CFO", "S", ["F1: Weighted average price; individual trades ranged from 99 to 101."])


@pytest.mark.parametrize("code,label", [("P", "Purchase"), ("S", "Sale"), ("A", "Grant or award"), ("M", "Exercise or conversion"), ("F", "Exercise-price or tax withholding")])
def test_awards_exercises_and_withholding_are_not_relabelled_as_buys_or_sales(code, label):
    assert parse(ownership_xml(code=code))[0].transaction_type == label


@pytest.mark.parametrize("value", ["", "NaN", "Infinity", "-1"])
def test_unknown_or_invalid_transaction_prices_remain_null(value):
    transaction = parse(ownership_xml(price=value))[0]
    assert (transaction.price, transaction.value) == (None, None)


def test_a_filed_zero_transaction_price_is_preserved():
    transaction = parse(ownership_xml(price="0", code="A", direction="A"))[0]
    assert (transaction.price, transaction.value) == (0, 0)


def test_currency_is_not_invented_from_an_issuer_country():
    assert parse(ownership_xml())[0].price_currency is None


def test_derivative_transactions_are_separate_from_common_share_transactions():
    assert parse(ownership_xml(derivative=True))[0].security_type == "derivative"


def test_joint_reporting_owners_do_not_duplicate_transaction_amounts():
    owner = "<reportingOwner><reportingOwnerId><rptOwnerName>Second Owner</rptOwnerName></reportingOwnerId></reportingOwner>"
    result = parse(ownership_xml(extra_owner=owner))
    assert (len(result), len(result[0].owners), result[0].shares) == (1, 2, 10)


def test_amendments_explain_that_they_may_revise_a_prior_transaction():
    assert "must not be added" in parse(ownership_xml(form="4/A"))[0].data_note


def test_form4_issuer_mismatch_is_rejected():
    with pytest.raises(ValueError, match="does not match"):
        parse(ownership_xml().replace(b"320193", b"789019"))


def test_form4_xml_cannot_resolve_external_entities():
    content = ownership_xml().replace(b"<ownershipDocument>", b'<!DOCTYPE ownershipDocument [<!ENTITY external SYSTEM "file:///etc/passwd">]><ownershipDocument>')
    with pytest.raises(ValueError, match="document type"):
        parse(content)


def test_form4_discovery_strips_only_the_known_stylesheet_prefix():
    payload = {"cik": "320193", "filings": {"recent": {"form": ["4"], "filingDate": ["2026-09-04"], "accessionNumber": [ACCESSION], "primaryDocument": ["xslF345X06/form4.xml"]}}}
    assert activity.form4_candidates(payload, 320193)[0]["xml_url"] == SOURCE


@pytest.mark.parametrize("primary", ["../secret.xml", "https://evil.test/form4.xml", "form4.xml?target=evil", "folder/../../../form4.xml"])
def test_form4_discovery_rejects_paths_that_could_escape_the_known_filing(primary):
    payload = {"cik": "320193", "filings": {"recent": {"form": ["4"], "filingDate": ["2026-09-04"], "accessionNumber": [ACCESSION], "primaryDocument": [primary]}}}
    assert activity.form4_candidates(payload, 320193) == []


def test_partial_form4_failures_preserve_successful_records_without_claiming_complete_coverage(live, monkeypatch):
    monkeypatch.setattr(activity, "_company", lambda _: {"cik": 320193})
    monkeypatch.setattr(sources, "sec_read", lambda *_, **__: (json.dumps({"cik": 320193}).encode(), NOW))
    monkeypatch.setattr(activity, "form4_candidates", lambda *_: [{"id": 1}, {"id": 2}])
    monkeypatch.setattr(activity, "_ownership_file", lambda _, filing: parse(ownership_xml()) if filing["id"] == 1 else None)
    result = activity._insiders("AAPL")
    assert (result.availability, len(result.transactions), result.filings_read, "not a complete 90-day history" in result.coverage_note) == (runtime.Availability.DEGRADED, 1, 1, True)


def test_events_preserve_actual_items_and_do_not_infer_an_earnings_date(live, monkeypatch):
    @contextmanager
    def connection(): yield object()
    monkeypatch.setattr(activity.documents, "_connection", connection)
    monkeypatch.setattr(activity.documents, "_query", lambda *_: [{"accession": ACCESSION, "form": "8-K", "filing_date": date(2026, 9, 4), "primary_doc": "aapl.htm", "cik": 320193, "items": "5.02,9.01", "can_read": True}])
    result = activity._events("AAPL").events[0]
    assert (result.filing_date, [item.code for item in result.items], result.accession) == (date(2026, 9, 4), ["5.02", "9.01"], ACCESSION)

