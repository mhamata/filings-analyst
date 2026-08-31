from datetime import date

from fa import facts


def _fact(concept: str, *, frame: str | None, filed: date, value: float) -> dict:
    return {
        "concept": concept,
        "val": value,
        "start_date": date(2026, 1, 1),
        "end_date": date(2026, 3, 31),
        "frame": frame,
        "filed": filed,
        "form": "10-Q",
        "accession": f"accession-{concept}-{filed.isoformat()}",
    }


def test_preferred_alias_wins_even_when_secondary_alias_is_framed_and_newer():
    preferred = _fact(
        "NetIncomeLoss", frame=None, filed=date(2026, 4, 20), value=10)
    secondary = _fact(
        "ProfitLoss", frame="CY2026Q1", filed=date(2026, 4, 30), value=11)

    selected = facts.pick_canonical(
        [secondary, preferred], facts.METRICS["net_income"])

    assert selected[0]["concept"] == "NetIncomeLoss"


def test_alias_ties_are_broken_by_frame_then_filed_date():
    older_framed = _fact(
        "Revenues", frame="CY2026Q1", filed=date(2026, 4, 20), value=10)
    newer_unframed = _fact(
        "Revenues", frame=None, filed=date(2026, 5, 20), value=11)

    selected = facts.pick_canonical(
        [newer_unframed, older_framed], facts.METRICS["revenue"])

    assert selected[0]["frame"] == "CY2026Q1"
