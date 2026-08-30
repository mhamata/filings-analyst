"""EdgarClient behavior that must hold without ever touching the network."""
import time

from fa.edgar_client import EdgarClient, TokenBucket


def test_token_bucket_lets_a_burst_through_instantly():
    bucket = TokenBucket(rate=8.0, capacity=8)
    start = time.monotonic()
    for _ in range(8):
        bucket.take()
    assert time.monotonic() - start < 0.05


def test_token_bucket_delays_the_request_after_the_burst():
    bucket = TokenBucket(rate=8.0, capacity=8)
    for _ in range(8):
        bucket.take()
    start = time.monotonic()
    bucket.take()  # ninth immediate request must wait for a token
    assert time.monotonic() - start > 0.08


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
