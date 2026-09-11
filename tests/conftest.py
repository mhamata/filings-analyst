"""Process-wide read caches are reset around every test in every folder."""
from __future__ import annotations

import pytest

from api.services import documents, financials


@pytest.fixture(autouse=True)
def _fresh_read_caches():
    financials.clear_caches()
    documents.clear_caches()
    yield
    financials.clear_caches()
    documents.clear_caches()
