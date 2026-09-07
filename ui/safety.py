"""Compatibility shim: URL and HTML safety helpers moved to ``fa.present.safety``."""
from fa.present.safety import (  # noqa: F401
    SEC_HOSTS, YAHOO_HOSTS, escape, external_link, is_https_deep_link, safe_https_url,
)
