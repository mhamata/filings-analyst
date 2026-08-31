"""EdgarClient behavior that must hold without ever touching the network."""
import hashlib
import json

import pytest

from fa.edgar_client import EdgarClient, EdgarRequestError, TokenBucket


class _Limiter:
    def take(self):
        pass


class _Response:
    status_code = 200
    content = b"filing bytes"
    headers = {
        "ETag": '"version-1"',
        "Last-Modified": "Sat, 29 Aug 2026 12:00:00 GMT",
        "Content-Type": "text/html",
        "Content-Length": "12",
    }


class _Session:
    def __init__(self, response=None):
        self.headers = {}
        self.response = response or _Response()
        self.calls = 0

    def get(self, _url, timeout):
        assert timeout == 60
        self.calls += 1
        return self.response


def test_token_bucket_lets_a_burst_through_instantly():
    current = 0.0
    sleeps = []

    def sleep(seconds):
        nonlocal current
        sleeps.append(seconds)
        current += seconds

    bucket = TokenBucket(
        rate=8.0, capacity=8, clock=lambda: current, sleep=sleep
    )
    for _ in range(8):
        bucket.take()
    assert sleeps == []


def test_token_bucket_delays_the_request_after_the_burst():
    current = 0.0
    sleeps = []

    def sleep(seconds):
        nonlocal current
        sleeps.append(seconds)
        current += seconds

    bucket = TokenBucket(
        rate=8.0, capacity=8, clock=lambda: current, sleep=sleep
    )
    for _ in range(8):
        bucket.take()
    bucket.take()  # ninth immediate request must wait for a token
    assert sleeps == [pytest.approx(0.125)]


def test_cache_path_is_deterministic_per_url(tmp_path):
    client = EdgarClient(cache_dir=str(tmp_path))
    url = "https://www.sec.gov/files/company_tickers.json"
    assert client._cache_path(url) == client._cache_path(url)
    assert client._cache_path(url) != client._cache_path(url + "?x=1")


def test_cik_formats_to_ten_digits():
    assert EdgarClient.cik10(320193) == "0000320193"
    assert EdgarClient.cik10("320193") == "0000320193"


def test_document_urls_strip_accession_dashes():
    url = EdgarClient.document_url(320193, "0000320193-26-000020", "aapl-20260627.htm")
    assert "000032019326000020" in url
    assert "-" not in url.rsplit("/", 2)[1]


def test_cache_write_is_atomic_and_records_auditable_metadata(tmp_path):
    session = _Session()
    client = EdgarClient(
        cache_dir=str(tmp_path), session=session, limiter=_Limiter(), wall_clock=lambda: 10
    )
    url = "https://www.sec.gov/Archives/example.htm"

    assert client.get(url) == b"filing bytes"

    path = client._cache_path(url)
    metadata = json.loads(client._cache_metadata_path(path).read_text())
    assert metadata == {
        "fetched_at": "1970-01-01T00:00:10+00:00",
        "sha256": hashlib.sha256(b"filing bytes").hexdigest(),
        "status": 200,
        "url": url,
        "validators": {
            "content_length": "12",
            "content_type": "text/html",
            "etag": '"version-1"',
            "last_modified": "Sat, 29 Aug 2026 12:00:00 GMT",
        },
    }
    assert not list(tmp_path.glob(".*.tmp-*"))


def test_valid_cache_is_served_without_an_http_request(tmp_path):
    url = "https://www.sec.gov/Archives/example.htm"
    writer = EdgarClient(
        cache_dir=str(tmp_path), session=_Session(), limiter=_Limiter(), wall_clock=lambda: 10
    )
    writer.get(url)
    reader_session = _Session()
    reader = EdgarClient(
        cache_dir=str(tmp_path), session=reader_session, limiter=_Limiter(),
        wall_clock=lambda: 20,
    )

    assert reader.get(url) == b"filing bytes"
    assert reader_session.calls == 0


def test_corrupt_cache_is_quarantined_and_refetched(tmp_path):
    url = "https://www.sec.gov/Archives/example.htm"
    writer = EdgarClient(
        cache_dir=str(tmp_path), session=_Session(), limiter=_Limiter(), wall_clock=lambda: 10
    )
    writer.get(url)
    path = writer._cache_path(url)
    path.write_bytes(b"tampered")

    replacement = _Response()
    replacement.content = b"recovered"
    session = _Session(replacement)
    reader = EdgarClient(
        cache_dir=str(tmp_path), session=session, limiter=_Limiter(), wall_clock=lambda: 20
    )

    assert reader.get(url) == b"recovered"
    assert session.calls == 1
    assert list(tmp_path.glob(f"{path.name}.corrupt-*"))
    assert list(tmp_path.glob(f"{path.name}.meta.json.corrupt-*"))


def test_invalid_json_response_is_never_left_as_a_valid_cache_entry(tmp_path):
    response = _Response()
    response.content = b"not-json"
    session = _Session(response)
    client = EdgarClient(
        cache_dir=str(tmp_path), session=session, limiter=_Limiter(), wall_clock=lambda: 20
    )
    url = "https://data.sec.gov/submissions/example.json"

    with pytest.raises(EdgarRequestError):
        client.get_json(url)

    assert session.calls == 2
    assert client._cache_path(url).exists() is False


def test_empty_success_response_is_retried_without_being_cached(tmp_path):
    response = _Response()
    response.content = b""
    session = _Session(response)
    client = EdgarClient(
        cache_dir=str(tmp_path), session=session, limiter=_Limiter(),
        sleep=lambda _seconds: None,
    )
    url = "https://www.sec.gov/Archives/empty.htm"

    with pytest.raises(EdgarRequestError):
        client.get(url, retries=2)

    assert session.calls == 2
    assert client._cache_path(url).exists() is False


def test_legacy_cache_is_adopted_without_network_access(tmp_path):
    url = "https://www.sec.gov/Archives/legacy.htm"
    client = EdgarClient(
        cache_dir=str(tmp_path), session=_Session(), limiter=_Limiter(),
        wall_clock=lambda: 20,
    )
    path = client._cache_path(url)
    path.write_bytes(b"legacy")

    assert client.get(url) == b"legacy"
    metadata = json.loads(client._cache_metadata_path(path).read_text())
    assert metadata["adopted_legacy_entry"] is True
    assert metadata["sha256"] == hashlib.sha256(b"legacy").hexdigest()


def test_press_release_prefers_declared_exhibit_type_over_filename_heuristics(
    tmp_path, monkeypatch
):
    client = EdgarClient(cache_dir=str(tmp_path))
    monkeypatch.setattr(client, "filing_index", lambda *_args: [
        {"name": "a-ex99-1.htm", "type": "text/html"},
        {"name": "release.html", "type": "text/html", "document_type": "EX-99.1"},
    ])

    assert client.find_press_release(42, "0000000042-26-000001") == "release.html"


def test_press_release_falls_back_to_a_filename_heuristic(tmp_path, monkeypatch):
    client = EdgarClient(cache_dir=str(tmp_path))
    monkeypatch.setattr(client, "filing_index", lambda *_args: [
        {"name": "primary.htm", "type": "text/html"},
        {"name": "acme_ex-99.1.html", "type": "text/html"},
    ])

    assert client.find_press_release(42, "0000000042-26-000001") == "acme_ex-99.1.html"


@pytest.mark.parametrize(
    "filename",
    [
        "exhibit991.htm",
        "exhibit99111111.htm",
        "googexhibit991q22026.htm",
        "q1fy27pr.htm",
        "q2fy27pr.htm",
    ],
)
def test_press_release_recognizes_real_sec_index_filenames(
    tmp_path, monkeypatch, filename
):
    client = EdgarClient(cache_dir=str(tmp_path))
    monkeypatch.setattr(client, "filing_index", lambda *_args: [
        {
            "last-modified": "2026-07-22 16:35:52",
            "name": "issuer-20260630.htm",
            "type": "text.gif",
            "size": "12345",
        },
        {
            "last-modified": "2026-07-22 16:35:52",
            "name": filename,
            "type": "text.gif",
            "size": "52312",
        },
    ])

    assert client.find_press_release(42, "0000000042-26-000001") == filename


def test_press_release_ignores_primary_images_and_xbrl_files(tmp_path, monkeypatch):
    client = EdgarClient(cache_dir=str(tmp_path))
    monkeypatch.setattr(client, "filing_index", lambda *_args: [
        {
            "last-modified": "2026-07-22 16:35:52",
            "name": "issuer-20260630.htm",
            "type": "text.gif",
            "size": "12345",
        },
        {
            "last-modified": "2026-07-22 16:35:52",
            "name": "exhibit991001.jpg",
            "type": "image2.gif",
            "size": "22506",
        },
        {
            "last-modified": "2026-07-22 16:35:52",
            "name": "exhibit991_htm.xml",
            "type": "text.xml",
            "size": "6789",
        },
    ])

    assert client.find_press_release(42, "0000000042-26-000001") is None
