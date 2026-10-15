"""Discovery parsing: the EDGAR current-filings Atom feed and submissions JSON.

FEED_SAMPLE is the first four entries of the live 8-K feed fetched on
2026-10-15 at 13:32:20 EDT (docs/monitoring/S8-SERVER-REPORT.md).
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from fa.alerts import discovery

FEED_SAMPLE = """<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>Latest Filings - Thu, 15 Oct 2026 13:32:20 EDT</title>
<link rel="alternate" href="/cgi-bin/browse-edgar?action=getcurrent"/>
<link rel="self" href="/cgi-bin/browse-edgar?action=getcurrent"/>
<id>https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent</id>
<author><name>Webmaster</name><email>webmaster@sec.gov</email></author>
<updated>2026-10-15T13:32:20-04:00</updated>
<entry>
<title>8-K - WESTAMERICA BANCORPORATION (0000311094) (Filer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/311094/000117184326006660/0001171843-26-006660-index.htm"/>
<summary type="html">
 &lt;b&gt;Filed:&lt;/b&gt; 2026-10-15 &lt;b&gt;AccNo:&lt;/b&gt; 0001171843-26-006660 &lt;b&gt;Size:&lt;/b&gt; 713 KB
&lt;br&gt;Item 2.02: Results of Operations and Financial Condition
&lt;br&gt;Item 9.01: Financial Statements and Exhibits
</summary>
<updated>2026-10-15T13:27:28-04:00</updated>
<category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
<id>urn:tag:sec.gov,2008:accession-number=0001171843-26-006660</id>
</entry>
<entry>
<title>8-K - Federal Home Loan Bank of Atlanta (0001331465) (Filer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1331465/000133146526000185/0001331465-26-000185-index.htm"/>
<summary type="html">
 &lt;b&gt;Filed:&lt;/b&gt; 2026-10-15 &lt;b&gt;AccNo:&lt;/b&gt; 0001331465-26-000185 &lt;b&gt;Size:&lt;/b&gt; 161 KB
&lt;br&gt;Item 2.03: Creation of a Direct Financial Obligation or an Obligation under an Off-Balance Sheet Arrangement of a Registrant
</summary>
<updated>2026-10-15T13:22:41-04:00</updated>
<category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
<id>urn:tag:sec.gov,2008:accession-number=0001331465-26-000185</id>
</entry>
<entry>
<title>8-K - GM Financial Consumer Automobile Receivables Trust 2026-4 (0002147611) (Filer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/2147611/000119312526422595/0001193125-26-422595-index.htm"/>
<summary type="html">
 &lt;b&gt;Filed:&lt;/b&gt; 2026-10-15 &lt;b&gt;AccNo:&lt;/b&gt; 0001193125-26-422595 &lt;b&gt;Size:&lt;/b&gt; 13 MB
&lt;br&gt;Item 1.01: Entry into a Material Definitive Agreement
&lt;br&gt;Item 8.01: Other Events
&lt;br&gt;Item 9.01: Financial Statements and Exhibits
</summary>
<updated>2026-10-15T13:00:02-04:00</updated>
<category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
<id>urn:tag:sec.gov,2008:accession-number=0001193125-26-422595</id>
</entry>
<entry>
<title>8-K - AFS SENSUB CORP. (0001347185) (Filer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1347185/000119312526422595/0001193125-26-422595-index.htm"/>
<summary type="html">
 &lt;b&gt;Filed:&lt;/b&gt; 2026-10-15 &lt;b&gt;AccNo:&lt;/b&gt; 0001193125-26-422595 &lt;b&gt;Size:&lt;/b&gt; 13 MB
&lt;br&gt;Item 1.01: Entry into a Material Definitive Agreement
&lt;br&gt;Item 8.01: Other Events
&lt;br&gt;Item 9.01: Financial Statements and Exhibits
</summary>
<updated>2026-10-15T13:00:02-04:00</updated>
<category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
<id>urn:tag:sec.gov,2008:accession-number=0001193125-26-422595</id>
</entry>
</feed>""".encode("iso-8859-1")


class FakeClient:
    def __init__(self, responses: dict[str, object]):
        self.responses = responses
        self.urls: list[str] = []

    def get(self, url, ttl_seconds=None, retries=4):
        self.urls.append(url)
        value = self.responses[url]
        if isinstance(value, Exception):
            raise value
        return value

    def get_json(self, url, ttl_seconds=None):
        self.urls.append(url)
        return self.responses[url]


def test_feed_entries_become_one_record_per_accession():
    records = discovery.parse_current_feed(FEED_SAMPLE)
    assert [r.accession for r in records] == [
        "0001171843-26-006660", "0001331465-26-000185", "0001193125-26-422595"]


def test_feed_acceptance_time_is_the_entry_update_in_utc():
    first = discovery.parse_current_feed(FEED_SAMPLE)[0]
    assert first.accepted_at == datetime(2026, 10, 15, 17, 27, 28, tzinfo=timezone.utc)


def test_feed_items_come_from_the_entry_summary():
    first = discovery.parse_current_feed(FEED_SAMPLE)[0]
    assert first.items == ("2.02", "9.01")


def test_feed_size_text_is_never_read_as_an_item():
    records = {r.accession: r for r in discovery.parse_current_feed(FEED_SAMPLE)}
    assert records["0001331465-26-000185"].items == ("2.03",)


def test_co_registrant_entries_merge_their_ciks():
    records = {r.accession: r for r in discovery.parse_current_feed(FEED_SAMPLE)}
    assert records["0001193125-26-422595"].all_ciks() == (2147611, 1347185)


def test_feed_record_keeps_form_cik_link_and_filing_date():
    first = discovery.parse_current_feed(FEED_SAMPLE)[0]
    assert (first.form, first.cik, first.filing_date, first.company_name, first.primary_url) == (
        "8-K", 311094, date(2026, 10, 15), "WESTAMERICA BANCORPORATION",
        "https://www.sec.gov/Archives/edgar/data/311094/000117184326006660/0001171843-26-006660-index.htm")


def test_a_response_with_a_dtd_is_refused():
    hostile = b'<?xml version="1.0"?><!DOCTYPE feed [<!ENTITY a "x">]><feed xmlns="http://www.w3.org/2005/Atom"/>'
    with pytest.raises(discovery.FeedFormatError):
        discovery.parse_current_feed(hostile)


def test_a_non_atom_response_is_refused():
    with pytest.raises(discovery.FeedFormatError):
        discovery.parse_current_feed(b"<html><body>Rate limited</body></html>")


def test_an_entry_without_an_offset_leaves_acceptance_unmeasured():
    raw = FEED_SAMPLE.replace(b"2026-10-15T13:27:28-04:00", b"2026-10-15T13:27:28")
    assert discovery.parse_current_feed(raw)[0].accepted_at is None


SUBMISSIONS = {
    "name": "WESTAMERICA BANCORPORATION",
    "filings": {"recent": {
        "accessionNumber": ["0001171843-26-006660", "0001171843-26-006001", "0000311094-26-000050",
                            "0000311094-26-000010"],
        "form": ["8-K", "4", "10-Q", "8-K/A"],
        "filingDate": ["2026-10-15", "2026-10-14", "2026-10-13", "2026-09-01"],
        "acceptanceDateTime": ["2026-10-15T17:27:28.000Z", "2026-10-14T20:00:00.000Z",
                               "2026-10-13T20:00:00.000Z", "2026-09-01T20:00:00.000Z"],
        "items": ["2.02,9.01", "", "", "5.02"],
        "primaryDocument": ["f8k_101526.htm", "form4.xml", "q.htm", "a.htm"],
    }},
}


def test_submissions_keep_recent_filings_of_the_watched_forms():
    found = discovery.parse_submissions(SUBMISSIONS, 311094, ("8-K", "10-Q", "10-K"), since=date(2026, 10, 12))
    assert [(f.accession, f.form) for f in found] == [("0001171843-26-006660", "8-K"),
                                                      ("0000311094-26-000050", "10-Q")]


def test_submissions_items_parse_into_a_list():
    found = discovery.parse_submissions(SUBMISSIONS, 311094, ("8-K",), since=date(2026, 10, 12))
    assert found[0].items == ("2.02", "9.01")


def test_submissions_acceptance_is_utc():
    found = discovery.parse_submissions(SUBMISSIONS, 311094, ("8-K",), since=date(2026, 10, 12))
    assert found[0].accepted_at == datetime(2026, 10, 15, 17, 27, 28, tzinfo=timezone.utc)


def test_submissions_link_the_primary_document():
    found = discovery.parse_submissions(SUBMISSIONS, 311094, ("8-K",), since=date(2026, 10, 12))
    assert found[0].primary_url == ("https://www.sec.gov/Archives/edgar/data/311094/000117184326006660/"
                                    "f8k_101526.htm")


class RecordingConnection:
    """Captures the ledger upserts; reports every row as new."""

    def __init__(self):
        self.rows: list[dict] = []

    def cursor(self):
        connection = self

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params):
                connection.rows.append(params)

            def fetchone(self):
                return (True,)
        return Cursor()


def test_one_feed_request_per_form_prefix():
    client = FakeClient({discovery.current_feed_url(form): FEED_SAMPLE for form in ("8-K", "10-Q", "10-K")})
    result = discovery.poll_current_feed(client, RecordingConnection(), ("8-K", "10-Q", "10-K"))
    assert result.sec_requests == 3


def test_a_failing_feed_form_is_recorded_and_the_others_still_run():
    client = FakeClient({discovery.current_feed_url("8-K"): RuntimeError("503"),
                         discovery.current_feed_url("10-Q"): FEED_SAMPLE})
    connection = RecordingConnection()
    result = discovery.poll_current_feed(client, connection, ("8-K", "10-Q"))
    assert (len(result.errors), result.inserted) == (1, 3)


def test_the_sweep_reads_one_submissions_document_per_cik():
    client = FakeClient({discovery.submissions_url(311094): SUBMISSIONS})
    result = discovery.sweep_submissions(client, RecordingConnection(), [311094, 311094], ("8-K",),
                                         today=date(2026, 10, 15))
    assert (result.sec_requests, result.inserted) == (1, 1)


def test_an_unknown_source_is_rejected():
    with pytest.raises(ValueError):
        discovery.record_discovered(RecordingConnection(), [], "rss")
