"""Read-only filing documents and local indexed passage search."""
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query

from api.services import documents
from api.workspace_schemas import DocumentFindOut, DocumentOut, FilingSearchOut

router = APIRouter(prefix="/api", tags=["workspace"])
Ticker = Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,11}$")]
Item = Annotated[str | None, Query(max_length=30, pattern=r"^[A-Za-z0-9.-]+$")]
Form = Annotated[str | None, Query(pattern=r"^(10-K|10-Q|8-K)(/A)?$")]


@router.get("/documents/{ticker}/latest", response_model=DocumentOut)
def latest_document(ticker: Ticker, form: Form = "10-K", item: Item = None,
                    document_id: Annotated[int | None, Query(gt=0)] = None,
                    chunk_id: Annotated[int | None, Query(gt=0)] = None,
                    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
                    limit: Annotated[int, Query(ge=1, le=200)] = 100) -> DocumentOut:
    return documents.document_view(ticker.upper(), None, form=form, item=item,
                                   document_id=document_id, chunk_id=chunk_id,
                                   offset=offset, limit=limit)


@router.get("/documents/{ticker}/{accession}", response_model=DocumentOut)
def exact_document(ticker: Ticker,
                   accession: Annotated[str, Path(pattern=r"^(\d{10}-\d{2}-\d{6}|demo-[A-Za-z0-9-]+)$", max_length=64)],
                   item: Item = None,
                   document_id: Annotated[int | None, Query(gt=0)] = None,
                   chunk_id: Annotated[int | None, Query(gt=0)] = None,
                   offset: Annotated[int, Query(ge=0, le=100000)] = 0,
                   limit: Annotated[int, Query(ge=1, le=200)] = 100) -> DocumentOut:
    return documents.document_view(ticker.upper(), accession, item=item,
                                   document_id=document_id, chunk_id=chunk_id,
                                   offset=offset, limit=limit)


@router.get("/documents/{ticker}/{accession}/find", response_model=DocumentFindOut)
def find_in_document(ticker: Ticker,
                     accession: Annotated[str, Path(pattern=r"^(\d{10}-\d{2}-\d{6}|demo-[A-Za-z0-9-]+)$", max_length=64)],
                     document_id: Annotated[int, Query(gt=0)],
                     item: Annotated[str, Query(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9.-]+$")],
                     q: Annotated[str, Query(min_length=1, max_length=300)],
                     match: Annotated[int, Query(ge=0, le=100100)] = 0) -> DocumentFindOut:
    return documents.document_find(ticker.upper(), accession, document_id=document_id,
                                   item=item, query=q, match_index=match)


@router.get("/search", response_model=FilingSearchOut)
def search(q: Annotated[str, Query(max_length=300)] = "",
           tickers: Annotated[str | None, Query(max_length=650)] = None,
           form: Form = None, item: Item = None,
           offset: Annotated[int, Query(ge=0, le=1000)] = 0,
           limit: Annotated[int, Query(ge=1, le=50)] = 20) -> FilingSearchOut:
    # An explicitly empty scope means no companies, not every indexed company.
    symbols = None if tickers is None else list(dict.fromkeys(
        value.strip().upper() for value in tickers.split(",") if value.strip()))
    if symbols is not None and (len(symbols) > 50 or any(
            not documents.valid_ticker(symbol) for symbol in symbols)):
        raise HTTPException(422, detail={"error": {
            "code": "invalid_request", "message": "Choose at most 50 valid ticker symbols."}})
    return documents.search_view(q.strip(), tickers=symbols, form=form,
                                 item=item.upper() if item else None,
                                 offset=offset, limit=limit)
