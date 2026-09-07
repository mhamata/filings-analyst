"""A bounded read-only comparison; generated summaries use the answer route."""
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query

from api.change_schemas import ChangesOut
from api.services import changes

router = APIRouter(prefix="/api/companies", tags=["workspace"])


@router.get("/{ticker}/changes", response_model=ChangesOut)
def risk_changes(ticker: Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,11}$")],
                 form: Literal["10-K"] = "10-K", item: Literal["1A"] = "1A",
                 accession: Annotated[str | None, Query(max_length=64, pattern=r"^(\d{10}-\d{2}-\d{6}|demo-[A-Za-z0-9-]+)$")] = None) -> ChangesOut:
    return changes.changes_view(ticker.upper(), accession=accession)
