"""PPI service returns only the revalidated current source in the active mode."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from api import runtime
from api.services import economic_ppi as service, economic_releases as routing
from api.services.economic_ppi_pdf_reader import PpiSourceUnavailable
from tests.api.test_economic_ppi_pdf import document, parse, NOW


@pytest.fixture
def sources(monkeypatch):
    service.ppi_releases.clear()
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    reads = SimpleNamespace(read=Mock(return_value=document()), parser=Mock(side_effect=service.parse_ppi_pdf))
    monkeypatch.setattr(service, "read_ppi_pdf", reads.read)
    monkeypatch.setattr(service, "parse_ppi_pdf", reads.parser)
    monkeypatch.setattr(routing.sources, "read_bea", lambda *_args, **_kwargs: pytest.fail("PPI must not load other families."))
    yield reads
    service.ppi_releases.clear()


def test_live_routing_returns_the_actual_source_four_readings_without_other_providers(sources):
    result = routing.economic_releases_view("ppi")
    assert (result.availability, result.is_synthetic, result.releases[0].source_sha256,
            [reading.value for reading in result.releases[0].readings], sources.read.call_count) == (
        runtime.Availability.HEALTHY, False, document().sha256, [0.0, 4.7, 0.4, 4.7], 1)


def test_successful_current_snapshot_is_cached_without_additional_source_reads(sources):
    first, second = service.ppi_releases(), service.ppi_releases()
    assert (first.model_dump(), sources.read.call_count, sources.parser.call_count) == (second.model_dump(), 1, 1)


def test_demo_stays_offline_even_after_a_real_snapshot_is_cached(sources, monkeypatch):
    service.ppi_releases()
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    result = routing.economic_releases_view("ppi")
    assert (result.availability, result.is_synthetic, result.releases, sources.read.call_count) == (
        runtime.Availability.UNAVAILABLE, True, [], 1)


@pytest.mark.parametrize("failure", [PpiSourceUnavailable("HTTP403"), ValueError("malformed PDF"), RuntimeError("busy"), TimeoutError("worker")])
def test_transport_and_invalid_sources_remain_unavailable_without_fallback(sources, failure):
    sources.read.side_effect = failure
    result = service.ppi_releases()
    assert (result.availability, result.releases, sources.parser.call_count, "No older release" in result.notes[0]) == (
        runtime.Availability.UNAVAILABLE, [], 0, True)


def test_unavailable_snapshot_is_cached_and_can_retry_after_cache_expiration(sources):
    sources.read.side_effect = PpiSourceUnavailable("HTTP403")
    first, second = service.ppi_releases(), service.ppi_releases()
    assert (first.availability, second.availability, sources.read.call_count) == (
        runtime.Availability.UNAVAILABLE, runtime.Availability.UNAVAILABLE, 1)
    # Explicit expiry avoids a sleeping test; the next request really re-reads.
    service.ppi_releases.cache.expire(float("inf"))
    sources.read.side_effect = None
    assert service.ppi_releases().availability == runtime.Availability.HEALTHY


@pytest.mark.parametrize("failure", [ValueError("source conflict"), PpiSourceUnavailable("parser named as transport")])
def test_even_transport_named_parser_errors_cannot_substitute_an_older_release(sources, failure):
    sources.parser.side_effect = failure
    assert service.ppi_releases().releases == []


@pytest.mark.parametrize("updates", [{"family": "cpi"}, {"source_url": "https://www.bls.gov/other.pdf"},
    {"source_sha256": "a" * 64}, {"source_sha256": None}, {"retrieved_at": NOW},
    {"source_updated_at": "another source"}, {"release_url": "https://www.bls.gov/old.htm"},
    {"is_latest_release": False}, {"publication_basis": "feed_entry"}, {"vintage": "feed_snapshot"},
    {"reference_period_basis": "calendar_interval"}, {"reference_period_start": date(2026, 7, 1)},
    {"estimate_stage": "advance"}, {"published_at": datetime(2099, 1, 1, tzinfo=timezone.utc)},
    {"published_at": datetime(2026, 8, 13, 12, 30)}, {"readings": []}])
def test_service_revalidates_bypassed_snapshot_identity_before_marking_it_healthy(sources, updates):
    sources.parser.side_effect = None
    sources.parser.return_value = parse().model_copy(update=updates)
    assert service.ppi_releases().availability == runtime.Availability.UNAVAILABLE


@pytest.mark.parametrize("updates", [{"value": float("nan")}, {"unit": "index_points"}, {"value": None},
    {"id": "other_basket"}, {"label": "Core PPI"}, {"prior_period": None},
    {"seasonal_adjustment": "not_seasonally_adjusted"}, {"change_basis": "yoy"},
    {"source_excerpt": ""}, {"change_from_prior_period": 0.1}])
def test_nested_reading_tampering_is_revalidated_inside_the_unavailable_boundary(sources, updates):
    result = parse()
    result.readings[0] = result.readings[0].model_copy(update=updates)
    sources.parser.side_effect = None
    sources.parser.return_value = result
    assert service.ppi_releases().availability == runtime.Availability.UNAVAILABLE


def test_duplicate_reading_ids_cannot_hide_an_extra_wrong_series(sources):
    result = parse()
    result.readings.append(result.readings[0].model_copy())
    sources.parser.side_effect = None
    sources.parser.return_value = result
    assert service.ppi_releases().releases == []


def test_service_captures_validation_time_after_the_reader_finishes(sources, monkeypatch):
    start = datetime(2026, 9, 7, 22, tzinfo=timezone.utc)
    after = start + timedelta(seconds=3)
    clock = {"now": start}
    class Clock:
        @staticmethod
        def now(_zone):
            return clock["now"]
    def read():
        clock["now"] = after
        return replace(document(), retrieved_at=after)
    monkeypatch.setattr(service, "datetime", Clock)
    sources.read.side_effect = read
    result = service.ppi_releases()
    assert (result.availability, sources.parser.call_args.kwargs["now"], result.releases[0].retrieved_at) == (
        runtime.Availability.HEALTHY, after, after)
