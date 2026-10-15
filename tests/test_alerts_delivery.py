"""Delivery latency summaries: accepted -> discovered -> created -> shown."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fa.alerts import slo

T0 = datetime(2026, 10, 15, 17, 0, tzinfo=timezone.utc)


def event(accession="0000000001-26-000001", form="8-K", discovered=1, created=2, shown=3, channel="web"):
    return {"accession": accession, "form": form, "kind": "8k_items", "accepted_at": T0,
            "discovered_at": T0 + timedelta(minutes=discovered), "created_at": T0 + timedelta(minutes=created),
            "shown_at": None if shown is None else T0 + timedelta(minutes=shown),
            "shown_channel": None if shown is None else channel}


def test_stages_are_measured_in_minutes():
    stages = slo.delivery_summary([event()])["8-K"]["stages"]
    assert (stages["accepted_to_discovered"]["p50_minutes"], stages["created_to_shown"]["p50_minutes"],
            stages["accepted_to_shown"]["p50_minutes"]) == (1.0, 1.0, 3.0)


def test_discovery_counts_each_filing_once():
    summary = slo.delivery_summary([event(), event()])["8-K"]
    assert (summary["events"], summary["stages"]["accepted_to_discovered"]["considered"]) == (2, 1)


def test_an_event_not_yet_shown_is_unmeasured_and_counted():
    summary = slo.delivery_summary([event(shown=None)])["8-K"]
    assert (summary["not_shown"], summary["stages"]["created_to_shown"]["unmeasured"]) == (1, 1)


def test_forms_are_grouped_with_their_amendments():
    assert set(slo.delivery_summary([event(form="10-K/A"), event(form="10-KT")])) == {"10-K", "all"}


def test_channels_are_counted():
    summary = slo.delivery_summary([event(channel="os"), event(accession="x", channel="web")])["all"]
    assert summary["shown_by_channel"] == {"os": 1, "web": 1}


def test_p95_uses_the_nearest_rank():
    assert slo.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 100], 0.95) == 19
