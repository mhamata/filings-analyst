"""External links and deep links: only the expected HTTPS host family, no
lookalikes, credentials or non-HTTPS schemes, and upstream text escaped.
Ported from the Streamlit shell's safety tests; the rules are unchanged."""
from fa.present import safety


def test_external_link_accepts_only_expected_https_host_family():
    link = safety.external_link(
        "Open filing", "https://www.sec.gov/Archives/example.htm",
        expected_hosts=safety.SEC_HOSTS)

    assert 'href="https://www.sec.gov/Archives/example.htm"' in link
    assert 'rel="noopener noreferrer"' in link
    assert 'target="_blank"' in link


def test_external_link_rejects_lookalike_credentials_and_non_https_urls():
    rejected = [
        "http://www.sec.gov/Archives/example.htm",
        "https://sec.gov.evil.example/Archives/example.htm",
        "https://sec.gov@evil.example/Archives/example.htm",
        "javascript:alert(1)",
    ]

    for url in rejected:
        assert safety.external_link(
            "Open filing", url, expected_hosts=safety.SEC_HOSTS) == "Open filing"


def test_external_link_escapes_upstream_label_and_attribute_text():
    link = safety.external_link(
        '<img src=x onerror="alert(1)">',
        "https://www.sec.gov/Archives/example.htm", expected_hosts=safety.SEC_HOSTS)

    assert "<img" not in link
    assert "&lt;img" in link


def test_only_valid_fragment_urls_are_treated_as_deep_links():
    assert safety.is_https_deep_link(
        "https://www.sec.gov/Archives/example.htm#item-1a",
        expected_hosts=safety.SEC_HOSTS)
    assert not safety.is_https_deep_link(
        "https://www.sec.gov/Archives/example.htm", expected_hosts=safety.SEC_HOSTS)
    assert not safety.is_https_deep_link(
        "https://sec.gov.evil.example/#item-1a", expected_hosts=safety.SEC_HOSTS)
