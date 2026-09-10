"""Exact filing identities shared by the API, pipeline and evidence guards.

The request names sources, never supplies trusted CIKs, passages or coverage.
Validation reads their stored ownership before an allowance or model is used.
"""
from dataclasses import dataclass
import hashlib
import json
import re
from typing import Annotated, Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator

Accession = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^(?:[0-9]{10}-[0-9]{2}-[0-9]{6}|demo-[A-Z0-9.\-]+-(?:10-K|10-Q|8-K)-[0-9]{4}(?:-Q[1-4])?)$")]
COVERAGE_NOTE = "Answers are limited to indexed passages in these exact filings, including indexed primary documents and exhibits. Indexed passages may omit parts of a filing; this is not a completeness claim."


class FilingScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(min_length=1, max_length=12, pattern=r"^[A-Z0-9.\-]+$")
    accessions: list[Accession] = Field(min_length=1, max_length=2)

    @field_validator("ticker", mode="before")
    @classmethod
    def normalize_ticker(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("accessions")
    @classmethod
    def distinct_accessions(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("Choose distinct exact filing accessions.")
        return sorted(values)


class ScopedFiling(BaseModel):
    accession: str
    form: str
    filing_date: str | None = None
    report_date: str | None = None
    indexed_passages: int = Field(ge=1)


class FilingScopeOut(FilingScope):
    coverage: Literal["indexed_passages"] = "indexed_passages"
    message: str = COVERAGE_NOTE
    filings: list[ScopedFiling]


@dataclass(frozen=True)
class ValidatedScope:
    request: FilingScope
    cik: int
    filings: tuple[ScopedFiling, ...]

    def public(self) -> dict:
        return FilingScopeOut(**self.request.model_dump(), filings=list(self.filings)).model_dump(mode="json")

    def state(self) -> dict:
        return {**self.public(), "cik": self.cik}


class ScopeUnavailable(ValueError):
    def __init__(self, message: str, *, code: str = "filing_scope_unavailable", status: int = 404):
        super().__init__(message)
        self.code, self.status = code, status


def request_scope(value: FilingScope | Mapping, context_ticker: str | None = None) -> FilingScope:
    scope = value if isinstance(value, FilingScope) else FilingScope.model_validate(value)
    if context_ticker and context_ticker.strip().upper() != scope.ticker:
        raise ScopeUnavailable("The selected filing company does not match the question's company.", code="filing_scope_conflict", status=422)
    return scope


def identity(scope: FilingScope | Mapping | None) -> str:
    if scope is None:
        return "unscoped"
    source = scope.model_dump() if isinstance(scope, FilingScope) else scope
    payload = {"ticker": source["ticker"], "accessions": sorted(source["accessions"])}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_live(scope: FilingScope) -> ValidatedScope:
    from fa import db
    if any(accession.startswith("demo-") for accession in scope.accessions):
        raise ScopeUnavailable("Synthetic filing IDs cannot be used in live mode.")
    connection = None
    try:
        connection = db.connect()
        connection.execute("set transaction read only")
        connection.execute("set local statement_timeout = '3s'")
        company = connection.execute("""select coalesce(
            (select cik from company_tickers where ticker = %s limit 1),
            (select cik from companies where ticker = %s limit 1))""", (scope.ticker, scope.ticker)).fetchone()
        if not company or not company[0]:
            raise ScopeUnavailable("The selected filing company is unavailable in the local corpus.")
        cik = int(company[0])
        rows = connection.execute("""select f.accession, f.form, f.filing_date, f.report_date,
                   (select count(*) from chunks ch where ch.accession = f.accession and ch.cik = f.cik)
            from filings f where f.cik = %s and f.accession = any(%s) and f.status = 'ingested'
            order by f.accession limit 2""", (cik, scope.accessions)).fetchall()
        if {row[0] for row in rows if row[4] > 0} != set(scope.accessions):
            raise ScopeUnavailable("Every selected filing must belong to this company and have indexed passages. No latest filing was substituted.")
        filings = tuple(ScopedFiling(accession=row[0], form=row[1], filing_date=str(row[2]) if row[2] else None,
            report_date=str(row[3]) if row[3] else None, indexed_passages=row[4]) for row in rows)
        return ValidatedScope(scope, cik, filings)
    except ScopeUnavailable:
        raise
    except Exception as error:
        raise ScopeUnavailable("The exact filing sources could not be validated. Retry when the filing database is available.", status=503) from error
    finally:
        if connection is not None:
            connection.close()


def public_scope(scope: Mapping) -> dict:
    return {key: scope[key] for key in ("ticker", "accessions", "coverage", "message", "filings")}


def block_in_scope(block: Mapping, scope: Mapping) -> bool:
    chunk_ids = block.get("chunk_ids")
    return bool(block.get("accession") in scope["accessions"] and block.get("cik") == scope["cik"]
        and isinstance(chunk_ids, list) and chunk_ids
        and all(isinstance(value, int) and not isinstance(value, bool) and value > 0 for value in chunk_ids))


def withheld_result(scope: Mapping) -> dict:
    return {"answer": "An answer could not be verified using only the selected filing sources. No other filing was substituted.",
        "route": "service_error", "error_code": "filing_scope_violation", "evidence_unavailable": True,
        "filing_scope_violation": True, "source_state": "unavailable", "citations": [], "report": None,
        "enrichment": None, "suggestions": [], "next_actions": [], "can_rate": False,
        "omitted_details": [], "omitted_sentences": 0,
        "filing_scope": public_scope(scope), "tickers": [scope["ticker"]]}


def guard_result(result: Mapping, scope: Mapping | None) -> dict:
    """Guard both the answer-first frame and final response, not just citations.

    A failed scope check withholds the prose as well. Dropping a citation
    alone would leave an unsupported assertion looking like an answer.
    """
    output = dict(result)
    if scope is None:
        output.pop("filing_scope", None)
        output.pop("filing_scope_violation", None)
        return output
    citations = output.get("citations") or []
    bad = not isinstance(citations, list) or bool(output.get("report")) or bool(output.get("enrichment"))
    if not bad:
        for citation in citations:
            if not isinstance(citation, Mapping) or not block_in_scope(citation, scope):
                bad = True
                break
            span = citation.get("evidence_span") or {}
            if not isinstance(span, Mapping) or span.get("kind") != "filing_text" or not isinstance(span.get("text"), str) or not span["text"].strip() or span.get("chunk_ids") != citation.get("chunk_ids"):
                bad = True
                break
        identifiers = {str(citation.get("n")) for citation in citations if isinstance(citation, Mapping)}
        if not set(re.findall(r"\[([A-Za-z]*\d+)\]", str(output.get("answer") or ""))).issubset(identifiers):
            bad = True
    # A refusal or unavailable result can legitimately have no evidence. A
    # substantive scoped answer cannot inherit uncited prose from a checkpoint.
    if not citations and not output.get("error_code") and not output.get("evidence_unavailable") and output.get("route") not in {"out_of_scope", "refusal", "service_error", "setup_required", "invalid_request"}:
        bad = True
    if bad or output.get("filing_scope_violation"):
        output.update(withheld_result(scope))
    else:
        output["filing_scope"] = public_scope(scope)
    return output
