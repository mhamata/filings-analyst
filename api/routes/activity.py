"""Read-only company News, Events and Insiders tabs."""
from fastapi import APIRouter, Path

from api.activity_schemas import ActivityKind, ActivityOut
from api.services import activity

router = APIRouter(prefix="/api/companies", tags=["activity"])


@router.get("/{ticker}/activity/{kind}", response_model=ActivityOut)
def company_activity(kind: ActivityKind,
                     ticker: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,11}$")) -> ActivityOut:
    return activity.activity_view(ticker.upper(), kind)
