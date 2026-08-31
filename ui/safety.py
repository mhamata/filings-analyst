"""HTML and external-link safety helpers for custom Streamlit markup.

Streamlit escapes native widget content, but this app also renders a small
amount of custom HTML.  Keeping the rules here makes those trust boundaries
easy to audit and prevents upstream filing/market metadata from becoming
markup or a javascript URL.
"""
from __future__ import annotations

import html
import ipaddress
from collections.abc import Iterable
from urllib.parse import urlsplit, urlunsplit


SEC_HOSTS = frozenset({"sec.gov"})
YAHOO_HOSTS = frozenset({"yahoo.com"})


def escape(value: object) -> str:
    """Return text safe for either HTML text or a quoted attribute."""
    return html.escape(str(value), quote=True)


def _host_matches(host: str, expected_hosts: Iterable[str]) -> bool:
    normalized = host.removeprefix("www.")
    return any(
        normalized == expected.removeprefix("www.").lower()
        or normalized.endswith("." + expected.removeprefix("www.").lower())
        for expected in expected_hosts
    )


def safe_https_url(value: object, *, expected_hosts: Iterable[str] | None = None) -> str | None:
    """Allow only public HTTPS URLs, optionally restricted to host families.

    Company profile sites cannot use a fixed allowlist, so the unrestricted
    form still rejects credentials, non-default ports, IP literals, localhost,
    and malformed hostnames. Filing and market links pass an explicit family.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = urlsplit(value.strip())
        port = parsed.port
    except (TypeError, ValueError):
        return None
    host = (parsed.hostname or "").rstrip(".").lower()
    if (
        parsed.scheme.lower() != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or host == "localhost"
        or "." not in host
        or any(character.isspace() for character in host)
    ):
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return None
    if expected_hosts is not None and not _host_matches(host, expected_hosts):
        return None
    # Drop a fragment that contains control characters while preserving real
    # SEC deep links and ordinary company-site anchors.
    if any(ord(character) < 32 for character in value):
        return None
    return urlunsplit(("https", parsed.netloc, parsed.path, parsed.query, parsed.fragment))


def external_link(
    label: object,
    url: object,
    *,
    expected_hosts: Iterable[str] | None = None,
    css_class: str | None = None,
    aria_label: str | None = None,
) -> str:
    """Build a safe new-tab link, or escaped label text when URL is rejected."""
    safe_url = safe_https_url(url, expected_hosts=expected_hosts)
    safe_label = escape(label)
    if safe_url is None:
        return safe_label
    attributes = [
        f'href="{escape(safe_url)}"',
        'target="_blank"',
        'rel="noopener noreferrer"',
    ]
    if css_class:
        attributes.append(f'class="{escape(css_class)}"')
    if aria_label:
        attributes.append(f'aria-label="{escape(aria_label)}"')
    return f"<a {' '.join(attributes)}>{safe_label}</a>"


def is_https_deep_link(value: object, *, expected_hosts: Iterable[str] | None = None) -> bool:
    """Return true only for an accepted URL with a real fragment target."""
    safe_url = safe_https_url(value, expected_hosts=expected_hosts)
    return bool(safe_url and urlsplit(safe_url).fragment)
