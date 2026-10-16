"""Public market-data windows (GC, ECST, FXC, COT, NRG): free publishers, one provenance block each.

A publisher outage is not an HTTP error: the payload carries the stale or
unavailable state and the window shows its one line. Only a request outside
the allowed series or ranges is refused (422).
"""
from fastapi import APIRouter, HTTPException, Path, Query

from api.markets_schemas import (AuctionsOut, BandSeriesOut, CotOut, CurveOut, EnergyOut, FxOut, MarketRange, RatesOut,
                                 SeriesOut)
from api.services import cot, energy, fx_rates, macro_rates, treasury_curve

router = APIRouter(prefix="/api/macro", tags=["macro"])


def _checked(call, *args):
    try:
        return call(*args)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/treasury/curve", response_model=CurveOut)
def treasury_curve_view() -> CurveOut:
    return treasury_curve.curve_view()


@router.get("/treasury/auctions", response_model=AuctionsOut)
def treasury_auctions() -> AuctionsOut:
    return treasury_curve.auctions_view()


@router.get("/treasury/history/{series}", response_model=SeriesOut)
def treasury_history(series: str = Path(pattern=r"^[0-9A-Za-z.]{2,6}$"), range: MarketRange = "1Y") -> SeriesOut:
    return _checked(treasury_curve.history_view, series, range)


@router.get("/rates", response_model=RatesOut)
def rates() -> RatesOut:
    return macro_rates.rates_view()


@router.get("/rates/{tile_id}/history", response_model=SeriesOut)
def rate_history(tile_id: str = Path(pattern=r"^[a-z-]{2,16}$"), range: MarketRange = "1Y") -> SeriesOut:
    return _checked(macro_rates.rate_history, tile_id, range)


@router.get("/fx", response_model=FxOut)
def fx() -> FxOut:
    return fx_rates.fx_view()


@router.get("/fx/history", response_model=SeriesOut)
def fx_history(base: str = Query(pattern=r"^[A-Z]{3}$"), quote: str = Query(pattern=r"^[A-Z]{3}$"),
               range: MarketRange = "1Y") -> SeriesOut:
    return _checked(fx_rates.fx_history, base, quote, range)


@router.get("/cot", response_model=CotOut)
def cot_group(group: str = Query("rates", pattern=r"^[a-z]{2,8}$")) -> CotOut:
    return _checked(cot.cot_view, group)


@router.get("/cot/history", response_model=SeriesOut)
def cot_history(contract: str = Query(pattern=r"^[0-9A-Z]{6}$"), range: MarketRange = "1Y") -> SeriesOut:
    return _checked(cot.cot_history, contract, range)


@router.get("/energy", response_model=EnergyOut)
def energy_table() -> EnergyOut:
    return energy.energy_view()


@router.get("/energy/history", response_model=BandSeriesOut)
def energy_history(series: str = Query(pattern=r"^[a-z]{3,12}$"), range: MarketRange = "1Y") -> BandSeriesOut:
    return _checked(energy.energy_history, series, range)
