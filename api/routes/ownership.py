"""Source-bearing company ownership and capital-return reads."""
from fastapi import APIRouter, Path

from api.ownership_schemas import OwnershipOut
from api.services.ownership import ownership_view

router = APIRouter(prefix="/api/companies", tags=["ownership"])


@router.get("/{ticker}/ownership", response_model=OwnershipOut)
def company_ownership(ticker: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,11}$")) -> OwnershipOut:
    return ownership_view(ticker.upper())
