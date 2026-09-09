"""Request and response models: the API contract the TypeScript types are
generated from. The answer stream's frames are declared as models too, so
the event shapes reach the generated types even though the route returns
``text/event-stream`` rather than JSON.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from fa.filing_scope import FilingScope, FilingScopeOut
from api.statement_coverage_schemas import StatementCoverage, validate_coverage_owner
from fa.statement_coverage import exact_date
from api.earnings_schemas import HeadlineComparison, validate_headline_owner
from fa import earnings
from fa.facts import METRICS as SOURCE_METRIC_CONCEPTS

# The pipeline's own cap (``settings.question_max_chars``) defaults to the
# same figure; the request model rejects longer questions before any work.
QUESTION_MAX_CHARS = 2000
CONVERSATION_ID_PATTERN = r"^[A-Za-z0-9_-]+$"
TICKER_PATTERN = r"^[A-Za-z0-9.\-]+$"


class ErrorBody(BaseModel):
    code: str
    message: str
    service: str | None = None


class ErrorOut(BaseModel):
    error: ErrorBody


class LiveOut(BaseModel):
    status: str = "ok"


class ReadinessOut(BaseModel):
    ready: bool
    code: str
    message: str
    warnings: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class IngestionPolicyOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_id: str = Field(pattern=r"^[a-f0-9]{64}$", min_length=64, max_length=64)
    lookback_years: Literal[5] = 5
    since_date: str
    supported_forms: list[str]
    earnings_8k_only: Literal[True] = True
    requires_user_key: Literal[True] = True
    embedding_model: str
    max_input_tokens: int = Field(gt=0)
    max_usd: str
    input_usd_per_million: str
    filing_limit: int | None = None
    scope: Literal["embedding_input_only"] = "embedding_input_only"
    sdk_retries: Literal[0] = 0


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_id: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")


class RuntimeOut(BaseModel):
    mode: str
    requested_mode: str
    availability: str
    label: str
    detail: str
    is_synthetic: bool
    live_ready: bool
    require_user_key: bool
    question_limit: int
    can_ingest: bool
    ingest_unavailable_reason: str | None = None
    ingestion_policy: IngestionPolicyOut | None = None
    web_enrich_default: bool
    watcher_enabled: bool
    filing_scope_supported: bool = Field(default=False, description="True only when this server enforces validated exact filing scope throughout the answer pipeline.")


class CoverageOut(BaseModel):
    filings: int
    oldest: str
    newest: str
    years: float


class CompanyOut(BaseModel):
    ticker: str
    name: str
    cik: int | None
    ingested: bool
    indexed: bool
    coverage: CoverageOut | None
    examples: list[str]
    placeholder: str
    example_note: str | None
    can_ingest: bool
    ingest_unavailable_reason: str | None = None
    is_synthetic: bool
    error: str | None = None


class OverviewOut(BaseModel):
    """The headline XBRL dashboard; extra keys carry metric provenance."""
    model_config = ConfigDict(extra="allow")
    statement_coverage: StatementCoverage | None = None
    metric_comparisons: dict[Literal['revenue', 'net_income', 'eps'], HeadlineComparison] | None = None

    ticker: str
    cik: int | None = None
    name: str
    source: str
    is_synthetic: bool
    period: str = ""
    filed_date: str | None = None
    revenue_b: float | None = None
    revenue_yoy: float | None = None
    net_income_b: float | None = None
    net_income_yoy: float | None = None
    eps: float | None = None
    eps_yoy: float | None = None
    gross_margin: float | None = None
    gross_margin_pp: float | None = None
    metric_unavailable_reasons: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode='after')
    def coverage_retains_headline_owner(self):
        provenance = (self.model_extra or {}).get('metric_provenance')
        sources = provenance if isinstance(provenance, dict) else {}
        primary = sources.get('revenue') or next((source for source in sources.values() if isinstance(source, dict) and source), None)
        end = exact_date(primary.get('period_end')) if isinstance(primary, dict) else None
        validate_coverage_owner(self.statement_coverage, self.ticker, self.cik, scopes={'headline'},
                                period_ends={'headline': end})
        return self

    @model_validator(mode='after')
    def comparisons_retain_headline_values_and_owner(self):
        if self.metric_comparisons is None:
            return self
        sources = (self.model_extra or {}).get('metric_provenance') or {}
        for key, comparison in self.metric_comparisons.items():
            metric = 'eps_diluted' if key == 'eps' else key
            native_unit = 'USD/shares' if key == 'eps' else 'USD'
            scalar = getattr(self, key if key == 'eps' else f'{key}_b')
            expected = None if comparison.current is None else comparison.current.value / (1 if key == 'eps' else 1e9)
            if scalar != expected or getattr(self, f'{key}_yoy') != comparison.change_ratio:
                raise ValueError('Headline scalars must match their exact current and comparative observations.')
            for observation in (comparison.current, comparison.prior):
                if observation is not None and observation.unit != native_unit:
                    raise ValueError('Headline amounts must retain the metric’s canonical native unit.')
                if observation is not None and observation.source is not None:
                    if observation.source.get('metric') != metric:
                        raise ValueError('Headline evidence must retain its metric identity.')
                    validate_headline_owner(observation.source, self.cik)
                    # Unknown observations remain inspectable when no comparison
                    # is claimed. Comparable amounts must resolve entirely to
                    # this metric's existing source concepts, not just its name.
                    if comparison.change_kind != 'unavailable' and any(
                        earnings.concept(node) not in SOURCE_METRIC_CONCEPTS[metric]
                        for node in observation.source['sources'] + observation.source['derivations']):
                        raise ValueError('Comparable headline inputs must belong to the underlying metric concepts.')
            if comparison.current is not None and comparison.current.source != sources.get(key):
                raise ValueError('Headline comparison evidence must match the current headline evidence.')
        return self


class MetricPoint(BaseModel):
    period: str
    value: float


class MetricSeriesOut(BaseModel):
    ticker: str
    metric: str
    points: list[MetricPoint]
    source: str
    is_synthetic: bool


class FilingsOut(BaseModel):
    filings: list[dict[str, Any]]
    source: str
    availability: str
    is_synthetic: bool
    message: str = ""


class QuoteOut(BaseModel):
    ticker: str
    price: float
    previous_close: float
    change: float
    change_pct: float
    currency: str
    live: bool
    is_synthetic: bool
    observed_at: datetime | None = None
    retrieved_at: datetime | None = None


class HistoryOut(BaseModel):
    ticker: str
    range: str
    points: list[dict[str, Any]]
    is_synthetic: bool


class MarketRangeOut(BaseModel):
    label: str
    low: float
    high: float
    value: float
    currency: str


class EarningsEstimateOut(BaseModel):
    date: str
    date_end: str | None = None
    note: str


class VolumeContextOut(BaseModel):
    average: float | None = None
    current: float | None = None
    relative: float | None = None
    session_date: str | None = None
    from_date: str | None = None
    to_date: str | None = None
    sessions: int = 0
    history_retrieved_at: datetime | None = None
    history_source_url: str | None = None
    note: str


class StatsOut(BaseModel):
    ticker: str
    rows: list[dict[str, Any]] = Field(default_factory=list)
    after_hours: dict[str, Any] | None = None
    as_of: str | None = None
    exchange: str | None = None
    profile: dict[str, Any] = Field(default_factory=dict)
    is_synthetic: bool
    retrieved_at: datetime | None = None
    quote_observed_at: datetime | None = None
    currency: str | None = None
    source_url: str | None = None
    earnings_estimate: EarningsEstimateOut | None = None
    ranges: list[MarketRangeOut] = Field(default_factory=list)
    volume_context: VolumeContextOut | None = None


# ------------------------------------------------------------ answers, in --


def _stripped(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


class AnswerRequest(BaseModel):
    """``POST /api/answers`` body (contract section 1)."""

    question: str = Field(min_length=1, max_length=QUESTION_MAX_CHARS,
                          description="The question, 1 to 2,000 characters after trimming.")
    conversation_id: str = Field(min_length=8, max_length=64, pattern=CONVERSATION_ID_PATTERN,
                                 description="Minted by the client once per conversation; a new "
                                             "id starts a fresh checkpoint, the quota carries on.")
    context_ticker: str | None = Field(default=None, max_length=12, pattern=TICKER_PATTERN,
                                       description="The console symbol; upper-cased by the server.")
    enrich: bool | None = Field(default=None, description="Web background on or off; null means "
                                                          "the deployment default.")
    web_tiers: Literal["all", "press", "official"] = "all"
    filing_scope: FilingScope | None = Field(default=None, description="Optional exact filing scope. One company's one or two indexed filings; primary documents and exhibits are included. No latest filing substitution or web background.")
    charge: bool = Field(default=True, description="False for a retry or a console switch, which "
                                                   "do not count against the session quota.")

    @field_validator("question", mode="before")
    @classmethod
    def _strip_question(cls, value: Any) -> Any:
        # Length limits apply to what the reader typed, not to surrounding whitespace.
        return _stripped(value)

    @field_validator("context_ticker", mode="before")
    @classmethod
    def _normalize_ticker(cls, value: Any) -> Any:
        value = _stripped(value)
        if isinstance(value, str):
            return value.upper() or None
        return value

    @model_validator(mode="after")
    def _match_filing_company(self):
        if self.filing_scope:
            if self.context_ticker and self.context_ticker != self.filing_scope.ticker:
                raise ValueError("The filing scope must match the question's company.")
            self.context_ticker = self.filing_scope.ticker
        return self


class RatingIn(BaseModel):
    """Feedback on one answer. A reason outside ``fa.feedback.RATING_REASONS``
    or a comment over 1,000 characters is a 400, not a 422, so the message
    matches the pipeline's own words."""

    value: Literal[1, -1]
    reason: str | None = Field(default=None, description="One of fa.feedback.RATING_REASONS; "
                                                         "read only when value is -1.")
    comment: str | None = Field(default=None, description="At most 1,000 characters; read only "
                                                          "when value is -1.")


class BackgroundRatingIn(BaseModel):
    value: Literal[1, -1]


class SavedOut(BaseModel):
    saved: bool


class KeyValidateIn(BaseModel):
    key: str = Field(min_length=1, max_length=4096)


class KeyValidateOut(BaseModel):
    ok: bool
    masked: str
    message: str


class ConsoleViewIn(BaseModel):
    ticker: str = Field(min_length=1, max_length=12, pattern=TICKER_PATTERN,
                        description="The console symbol; trimmed and upper-cased by the server.")

    @field_validator("ticker", mode="before")
    @classmethod
    def _normalize_ticker(cls, value: Any) -> Any:
        value = _stripped(value)
        return value.upper() if isinstance(value, str) else value


class ConsoleViewOut(BaseModel):
    recorded: bool


# ----------------------------------------------------------- answers, out --


class Citation(BaseModel):
    """One source card's data; the three pipeline shapes (passage, fact,
    derived) share these keys and may carry more."""
    model_config = ConfigDict(extra="allow")

    n: int | str
    header: str | None = None
    snippet: str | None = None
    url: str | None = None
    source_url: str | None = None
    cik: int | None = None
    ticker: str | None = None
    company: str | None = None
    form: str | None = None
    filed_date: str | None = None
    period: str | None = None
    period_end: str | None = None
    accession: str | None = None
    section: str | None = None
    evidence_span: dict[str, Any] | None = None
    value: float | None = None
    unit: str | None = None
    tier: int | None = None
    metric: str | None = None
    derived: bool | None = None
    formula: str | None = None
    inputs: list[str] | None = None
    period_label: str | None = None


class EnrichmentSource(BaseModel):
    model_config = ConfigDict(extra="allow")

    n: int
    title: str | None = None
    url: str | None = None
    domain: str | None = None
    tier: str | None = None


class EnrichmentFollowup(BaseModel):
    text: str
    kind: str = "web"


class Enrichment(BaseModel):
    """The web-background card. Never filing evidence; shown apart."""
    model_config = ConfigDict(extra="allow")

    text: str = ""
    sources: list[EnrichmentSource] = Field(default_factory=list)
    tiers: list[str] = Field(default_factory=list)
    followups: list[EnrichmentFollowup] = Field(default_factory=list)
    dropped_units: int = 0
    empty: bool | None = None
    reason: str | None = None
    streaming: bool | None = None


class OmittedDetail(BaseModel):
    sentence: str
    reasons: list[str] = Field(default_factory=list)
    quote_covered: bool = False
    figures_present: bool | None = None


class NextAction(BaseModel):
    model_config = ConfigDict(extra="allow")

    kind: str
    ticker: str | None = None
    question: str | None = None
    accession: str | None = None
    status: str | None = None


class Usage(BaseModel):
    """Token totals only; the per-model map stays on the server."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int | None = None
    web_search_calls: int | None = None


class Report(BaseModel):
    """Statement analysis, peer comparison or extracted tables (contract
    section 5); the client formats it, so the keys stay loose."""
    model_config = ConfigDict(extra="allow")

    company: str | None = None
    ticker: str | None = None
    statements: list[str] = Field(default_factory=list)
    horizon: dict[str, Any] | None = None
    periods: list[str] = Field(default_factory=list)
    latest_label: str | None = None
    headline: list[dict[str, Any]] = Field(default_factory=list)
    series: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    frame: dict[str, Any] | None = None
    findings: list[dict[str, Any]] = Field(default_factory=list)
    headings: list[str] = Field(default_factory=list)
    compact: bool = False
    focus_chart: str | None = None
    sources: list[dict[str, Any]] = Field(default_factory=list)
    peer_table: list[dict[str, Any]] = Field(default_factory=list)
    companies: list[dict[str, Any]] = Field(default_factory=list)
    tables: list[dict[str, Any]] = Field(default_factory=list)


class PresentationBadge(BaseModel):
    label: str
    tone: str


class Presentation(BaseModel):
    """Contract section 4: the words for one answer, built by
    ``fa.present.presentation.build``. The client renders structure."""
    model_config = ConfigDict(extra="allow")

    trust_line: str = ""
    badge: PresentationBadge
    route_tone: str = "narrative"
    tier_chip: str | None = None
    ticker_chips: list[str] = Field(default_factory=list)
    withheld_summary: str | None = None
    withheld_items: list[dict[str, Any]] = Field(default_factory=list)
    withheld_note_intro: str = ""
    withheld_none: str = ""
    sources_title: str = ""
    sources_count: str | None = None
    sources_hide_facts: bool = False
    citations: list[dict[str, Any]] = Field(default_factory=list)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    actions_note: str | None = None
    web: dict[str, Any] | None = None
    rating: dict[str, Any] = Field(default_factory=dict)
    report: dict[str, Any] | None = None


class AnswerResult(BaseModel):
    """Contract section 3: the pipeline's public result plus the API's
    additions, minus server-only keys. New pipeline keys pass through."""
    model_config = ConfigDict(extra="allow")

    answer: str = ""
    route: str = "narrative"
    tier: int | None = None
    citations: list[Citation] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    enrichment: Enrichment | None = None
    tickers: list[str] = Field(default_factory=list)
    latency_ms: int = 0
    can_rate: bool = False
    verification_failed: bool = False
    evidence_unavailable: bool = False
    outside_corpus_transcript: bool = False
    error_code: str | None = None
    source_state: str = "unavailable"
    usage: Usage = Field(default_factory=Usage)
    cost_usd: float | None = None
    cache_hit: bool = False
    conversation_continuable: bool = True
    omitted_sentences: int = 0
    omitted_details: list[OmittedDetail] = Field(default_factory=list)
    citations_repaired: int = 0
    next_actions: list[NextAction] = Field(default_factory=list)
    report: Report | None = None
    query_id: int | None = None
    is_synthetic: bool = False
    charged: bool = False
    questions_asked: int = 0
    question_limit: int = 0
    presentation: Presentation | None = None
    filing_scope: FilingScopeOut | None = None


# -------------------------------------------------------- stream frames --


class StatusEvent(BaseModel):
    label: str
    node: str
    draft: int = 0


class ProgressEvent(BaseModel):
    """A word count only; draft text never leaves the server."""

    words: int


class BackgroundEvent(BaseModel):
    enrichment: Enrichment


class ErrorEvent(BaseModel):
    route: str
    error_code: str
    message: str


class AnswerStreamFrame(BaseModel):
    """One ``text/event-stream`` frame of ``POST /api/answers``: the event
    name and the JSON its ``data:`` line carries."""

    event: Literal["status", "progress", "answer", "background", "done", "error"]
    data: StatusEvent | ProgressEvent | AnswerResult | BackgroundEvent | ErrorEvent


# ---------------------------------------------------------------- ingest --


class IngestAttemptError(BaseModel):
    """The error's type and whether it is worth retrying; the message text
    stays on the server."""

    error_type: str
    transient: bool


class IngestAttempt(BaseModel):
    accession: str
    state: str
    chunks: int = 0
    error: IngestAttemptError | None = None


class IngestResult(BaseModel):
    ticker: str
    filings_registered: int = 0
    filings_ingested: int = 0
    failed: int = 0
    chunks: int = 0
    fact_rows: int = 0
    readiness: dict[str, Any] = Field(default_factory=dict)
    attempts: list[IngestAttempt] = Field(default_factory=list)
    label: str = ""
    embedding_budget: dict[str, Any] | None = None
    stopped_reason: Literal["embedding_budget", "provider_quota", "provider_access", "filing_limit"] | None = None
    remaining_filings: int = 0
    since_date: str | None = None
    scoped_filings: int = 0
    indexed_filings: int = 0
    scope_gaps: int = 0
    protected_filings: int = 0


class IngestStatusEvent(BaseModel):
    label: str
    detail: str


class IngestErrorEvent(BaseModel):
    error_code: str
    message: str


class IngestStreamFrame(BaseModel):
    """One frame of ``POST /api/companies/{ticker}/ingest``."""

    event: Literal["status", "done", "error"]
    data: IngestStatusEvent | IngestResult | IngestErrorEvent
