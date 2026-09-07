"""A bounded read-only comparison; generated summaries use the answer route."""
from typing import Annotated, Literal

from fastapi import APIRouter, Path

from api.change_schemas import ChangesOut
from api.services import changes

router = APIRouter(prefix="/api/companies", tags=["workspace"])


@router.get("/{ticker}/changes", response_model=ChangesOut)
def risk_changes(ticker: Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,11}$")],
                 form: Literal["10-K"] = "10-K", item: Literal["1A"] = "1A") -> ChangesOut:
    return changes.changes_view(ticker.upper())

