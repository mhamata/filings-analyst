"""As-reported disclosure versions keep their printed labels and source context."""
from typing import Literal
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import re

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from api.grid_schemas import GridEvidenceBundle
from api.runtime import Availability
from api.workspace_schemas import FilingIdentity


class DisclosurePeriod(BaseModel):
    header: str
    end: str | None = None
    months: int | None = None
    kind: Literal["duration", "instant", "unknown"] = "unknown"
    reason: str | None = None


class DisclosureCalculation(BaseModel):
    value: FiniteFloat | None = None
    unit: Literal["percent", "pp"] = "percent"
    evidence_id: str | None = None
    reason: str | None = None


class DisclosureCell(BaseModel):
    printed: str | None
    value: FiniteFloat | None = None
    unit: str | None = None
    evidence_id: str
    period_kind: Literal["duration", "instant", "unknown"] = "unknown"
    reason: str | None = None
    share: DisclosureCalculation = Field(default_factory=DisclosureCalculation)
    growth: DisclosureCalculation = Field(default_factory=DisclosureCalculation)


class DisclosureRow(BaseModel):
    label: str
    definition: str | None = None
    definition_evidence_id: str | None = None
    cells: list[DisclosureCell]


class DisclosureTable(BaseModel):
    id: str
    title: str
    category: Literal["segments", "operating_metrics"]
    filing: FilingIdentity
    periods: list[DisclosurePeriod]
    unit_text: str | None
    context: str
    layout_verified: bool
    raw_text: str
    rows: list[DisclosureRow]
    evidence_id: str
    bundle: GridEvidenceBundle
    notes: list[str]



class DisclosureVersion(BaseModel):
    accession: str
    form: str
    filing_date: str
    report_date: str | None
    tables: int
    narrative_metrics: int = 0
    message: str


class NarrativeSupportingEvidence(BaseModel):
    role: Literal["period", "unit", "definition"]
    evidence_id: str


class DisclosureNarrativeMetric(BaseModel):
    """A printed operating measure keeps its own period and exact source."""

    id: str
    metric_key: Literal["meta_dap", "meta_ad_impressions_yoy", "meta_average_price_per_ad_yoy", "msft_cloud_revenue", "msft_azure_revenue_yoy", "msft_commercial_rpo"]
    label: str
    filing: FilingIdentity
    printed: str
    value: FiniteFloat | None = None
    unit: str | None = None
    period_label: str
    period_basis: Literal["monthly_average", "quarterly_yoy", "annual_yoy", "quarterly_revenue", "annual_revenue", "instant", "unknown"]
    status: Literal["available", "unavailable"]
    reason: str | None = None
    period_end: str | None = None
    currency: Literal["USD"] | None = None
    scale: FiniteFloat | None = None
    printed_precision: FiniteFloat | None = None
    supporting_evidence: list[NarrativeSupportingEvidence] = Field(default_factory=list)
    source_quote: str
    evidence_id: str
    bundle: GridEvidenceBundle
    notes: list[str]

    @model_validator(mode="after")
    def normalized_contract(self):
        if self.status == "unavailable":
            if self.value is not None or not self.reason:
                raise ValueError("Unavailable narrative values require a reason and no normalized number.")
        elif self.value is None or self.period_basis == "unknown" or not self.period_label:
            raise ValueError("Available narrative values require a printed period and supported basis.")
        elif self.metric_key == "meta_dap":
            if self.unit != "people" or self.period_basis != "monthly_average" or self.value < 0 or not self.value.is_integer():
                raise ValueError("DAP is a nonnegative people estimate with a printed monthly-average basis.")
        elif self.metric_key.startswith("meta_") and (self.unit != "percent" or self.period_basis not in {"quarterly_yoy", "annual_yoy"} or self.value < -100):
            raise ValueError("Advertising measures are printed quarterly or annual YoY percentages.")
        ticker, cik = ("META", 1326801) if self.metric_key.startswith("meta_") else ("MSFT", 789019)
        if self.filing.ticker != ticker or self.filing.cik != cik or self.bundle.ticker != self.filing.ticker:
            raise ValueError("The narrative metric must retain its supported issuer and bundle identity.")
        roots = [citation for citation in self.bundle.citations if citation.n == self.evidence_id]
        if len(roots) != 1 or len({str(citation.n) for citation in self.bundle.citations}) != len(self.bundle.citations):
            raise ValueError("Narrative evidence must contain one unique root and unique source IDs.")
        root = roots[0]
        span = root.evidence_span or {}
        chunks = getattr(root, "chunk_ids", [])
        if (root.ticker != self.filing.ticker or root.cik != self.filing.cik or root.accession != self.filing.accession
                or getattr(root, "document_id", None) != self.filing.document_id or root.derived is True
                or span.get("kind") != "filing_text" or not chunks or len(set(chunks)) != len(chunks)
                or any(type(chunk) is not int or chunk <= 0 for chunk in chunks)
                or span.get("chunk_ids") != chunks):
            raise ValueError("Narrative evidence does not close to the exact filing, document and passage.")
        if (not self.source_quote or self.source_quote not in (root.snippet or "") or self.source_quote not in str(span.get("text", ""))
                or root.value != self.value or root.unit != self.unit or root.period_label != self.period_label
                or span.get("period_label") != self.period_label or span.get("period_basis") != self.period_basis
                or root.source_url != self.filing.source_url):
            raise ValueError("Narrative evidence must preserve its literal quote, value, unit and printed period.")
        if ticker == "MSFT":
            self._microsoft_contract(root)
        return self

    def _microsoft_contract(self, root):
        """Microsoft supports carry their own immutable source ownership."""
        span = root.evidence_span
        if root.form != self.filing.form or root.filed_date != str(self.filing.filing_date):
            raise ValueError("Microsoft root source family and filed date must match its filing.")
        fields = ("period_end", "currency", "scale", "printed_precision")
        if any(span.get(field) != getattr(self, field) for field in fields) or root.period_end != self.period_end:
            raise ValueError("Microsoft period and unit metadata must close to the root source.")
        if self.period_end is not None:
            try:
                end = date.fromisoformat(self.period_end)
                if end > self.filing.filing_date:
                    raise ValueError("The observation cannot follow the filing.")
            except (ValueError, TypeError):
                raise ValueError("Microsoft observation dates must be valid and precede filing.")
        if self.status == "available":
            money = self.metric_key != "msft_azure_revenue_yoy"
            allowed = {"quarterly_revenue", "annual_revenue"} if self.metric_key == "msft_cloud_revenue" else {"instant"} if money else {"quarterly_yoy", "annual_yoy"}
            if (self.period_basis not in allowed or not self.period_end or self.unit != ("USD" if money else "percent")
                    or self.currency != ("USD" if money else None) or self.scale != (1e9 if money else 1)
                    or self.printed_precision is None or self.printed_precision <= 0
                    or self.value < (0 if money else -100)):
                raise ValueError("Microsoft metric must retain its supported measurement and printed precision.")
            if self.filing.form != ("8-K" if self.period_basis.startswith("quarterly") else "10-K"):
                raise ValueError("Microsoft measurement basis does not match its source family.")
        monetary = self.metric_key != "msft_azure_revenue_yoy"
        printed_match = re.fullmatch(r"\$(\d+(?:\.\d+)?) billion" if monetary else r"(\d+(?:\.\d+)?)%", self.printed)
        if not printed_match:
            raise ValueError("Microsoft printed token must retain its reviewed money or percent shape.")
        number = Decimal(printed_match[1])
        native_scale = Decimal(10) ** (9 if monetary else 0)
        if self.printed_precision != float(Decimal(10) ** (number.as_tuple().exponent + (9 if monetary else 0))):
            raise ValueError("Microsoft precision must match its literal printed digits.")
        if self.status == "available" and Decimal(str(self.value)) != number * native_scale:
            raise ValueError("Microsoft normalized value must equal its literal printed token and scale.")
        if self.period_end:
            if self.period_basis.startswith("quarterly"):
                period_match = re.fullmatch(r"quarter ended (.+)", self.period_label)
            elif self.period_basis == "instant":
                period_match = re.fullmatch(r"as of (.+)", self.period_label)
            else:
                period_match = None
            if self.period_basis.startswith("quarterly") or self.period_basis == "instant":
                try:
                    if not period_match or datetime.strptime(period_match[1], "%B %d, %Y").date().isoformat() != self.period_end:
                        raise ValueError("Printed observation date changed.")
                except (ValueError, TypeError):
                    raise ValueError("Microsoft period label must own its normalized endpoint.")
            elif self.period_label != "fiscal year " + self.period_end[:4] or not self.period_end.endswith("-06-30"):
                raise ValueError("Microsoft annual label must agree with its fiscal-year endpoint.")
        references = [entry.model_dump() for entry in self.supporting_evidence]
        ids = [entry.evidence_id for entry in self.supporting_evidence]
        if (len(ids) != len(set(ids)) or self.evidence_id in ids or span.get("supporting_evidence") != references
                or root.inputs != ids or span.get("inputs") != ids):
            raise ValueError("Microsoft supporting evidence must retain a complete, unique source graph.")
        if self.status == "available" and {entry.role for entry in self.supporting_evidence} != {"period", "unit", "definition"}:
            raise ValueError("Microsoft normalized metrics need period, unit and definition owners.")
        citations = {str(citation.n): citation for citation in self.bundle.citations}
        if set(citations) != {self.evidence_id, *ids}:
            raise ValueError("Microsoft citations must close exactly to the supporting source graph.")
        self._microsoft_source(root, "value")
        for reference in self.supporting_evidence:
            citation = citations[reference.evidence_id]
            self._microsoft_source(citation, reference.role)
            if reference.role == "definition" and (citation.form != "10-K" or citation.filed_date != root.filed_date or (self.period_end and getattr(citation, "report_date", None) != self.period_end)):
                raise ValueError("Microsoft definitions must retain their contemporaneous annual attribution.")
            if getattr(citation, "document_id", None) == self.filing.document_id and (citation.accession != root.accession
                    or citation.source_url != root.source_url or citation.form != root.form or citation.filed_date != root.filed_date
                    or (citation.evidence_span.get("document_content_sha256") or citation.evidence_span.get("source_sha256")) != span.get("document_content_sha256")):
                raise ValueError("Microsoft supporting hashes and metadata must retain their exact document owner.")
            if reference.role != "definition" and (citation.accession != self.filing.accession or getattr(citation, "document_id", None) != self.filing.document_id):
                raise ValueError("Microsoft period and unit proof must belong to the value document.")
        if self.status == "available":
            period_texts = [citations[entry.evidence_id].snippet or "" for entry in self.supporting_evidence if entry.role == "period"]
            if not any(self.period_label in text for text in period_texts):
                raise ValueError("Microsoft normalized period needs its printed period owner.")
            if monetary and self.filing.form == "10-K":
                from api.services.disclosure_msft_source import money_anchors
                raw_parts = [citation.evidence_span["text"] for citation in citations.values() if citation.evidence_span.get("kind") == "raw_filing_source"]
                if len(money_anchors("".join(raw_parts), self.metric_key, number, self.period_end)) != 3:
                    raise ValueError("Microsoft annual money requires its complete USD, value and dimensional period proof.")
        value_start, value_end = span.get("value_start"), span.get("value_end")
        content = span.get("chunk_content", "")
        if (type(value_start) is not int or type(value_end) is not int or not span["start"] <= value_start < value_end <= span["end"]
                or content[value_start:value_end] != self.printed):
            raise ValueError("Microsoft printed value token must slice its original root passage.")

    def _microsoft_source(self, citation, role):
        span = citation.evidence_span or {}
        document_id = getattr(citation, "document_id", None)
        if (citation.ticker != "MSFT" or citation.cik != 789019 or type(document_id) is not int or document_id <= 0
                or citation.derived is not False or citation.form not in {"10-K", "8-K"}
                or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", citation.accession or "")
                or not citation.filed_date or getattr(citation, "doc_type", None) != ("primary" if citation.form == "10-K" else "ex99")
                or not re.fullmatch(r"[A-Za-z0-9_.-]+\.html?", getattr(citation, "filename", "")) or span.get("evidence_role") != role
                or span.get("metric_key") != self.metric_key):
            raise ValueError("Microsoft support issuer, document or evidence role is inconsistent.")
        accession_path = citation.accession.replace("-", "")
        expected = f"https://www.sec.gov/Archives/edgar/data/789019/{accession_path}/"
        if not re.fullmatch(re.escape(expected) + r"[A-Za-z0-9_.-]+\.html?", citation.source_url or "") or citation.url != citation.source_url or citation.source_url != expected + citation.filename:
            raise ValueError("Microsoft evidence must keep its exact SEC document URL.")
        start, end, text = span.get("start"), span.get("end"), span.get("text")
        if (type(start) is not int or type(end) is not int or not 0 <= start < end or not isinstance(text, str)
                or len(text) != end - start or citation.snippet != text):
            raise ValueError("Microsoft source offsets must own their literal text.")
        if span.get("kind") == "filing_text":
            content = span.get("chunk_content")
            chunks = getattr(citation, "chunk_ids", None)
            if (span.get("offset_basis") != "indexed_chunk" or not isinstance(content, str) or end > len(content)
                    or content[start:end] != text or sha256(content.encode()).hexdigest() != span.get("chunk_content_sha256")
                    or not isinstance(chunks, list) or len(chunks) != 1 or type(chunks[0]) is not int or chunks[0] <= 0
                    or span.get("chunk_ids") != chunks or not re.fullmatch(r"[0-9a-f]{64}", span.get("document_content_sha256", ""))):
                raise ValueError("Microsoft indexed evidence must retain the original chunk and hashes.")
        elif span.get("kind") == "raw_filing_source":
            if (span.get("offset_basis") != "cached_document" or getattr(citation, "chunk_ids", None)
                    or span.get("chunk_ids") or role not in {"period", "unit"}
                    or not span.get("element_id") or not re.fullmatch(r"[0-9a-f]{64}", span.get("source_sha256", ""))):
                raise ValueError("Microsoft raw XML proof cannot impersonate an indexed passage.")
        else:
            raise ValueError("Microsoft evidence has an unsupported source location.")


class CompanyDisclosuresOut(BaseModel):
    ticker: str
    company: str
    versions: list[DisclosureVersion]
    tables: list[DisclosureTable]
    narrative_metrics: list[DisclosureNarrativeMetric] = Field(default_factory=list)
    coverage: Literal["indexed_passages", "synthetic"]
    source: str
    is_synthetic: bool
    availability: Availability
    message: str
    notes: list[str]
