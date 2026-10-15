# Answer stream contract, version 1

The Phase 2 contract between `api/` and `web/`. It refines section 4 of
`docs/HANDOFF-react-fastapi.md` with the shapes the Streamlit shell actually
produces today (`fa/pipeline._public_result`, `_error_result`, the graph's
citation builders, `fa/web_enrich`, `ui/answer_notes`, `ui/webcard`,
`ui/components`). Words live in Python (`fa/present`); structure is rendered
by React. Nothing here changes what the pipeline answers.

## 1. Endpoints

| Method and path | Body | Response |
|---|---|---|
| `POST /api/answers` | `AnswerRequest` | `text/event-stream` (section 2) |
| `POST /api/answers/{query_id}/rating` | `{value: 1 \| -1, reason?, comment?}` | `{saved: bool}`; 400 `{error}` on a rejected reason or an over-long comment |
| `POST /api/answers/{query_id}/background-rating` | `{value: 1 \| -1}` | `{saved: bool}` |
| `POST /api/keys/validate` | `{key}` | `{ok, masked, message}`; 429 after 5 calls per minute per session |
| `POST /api/console/view` | `{ticker}` | `{recorded: bool}` (demo mode: `false`, no call) |
| `POST /api/companies/{ticker}/ingest` | none | `text/event-stream` (section 6) |

Every POST requires `X-Requested-With: filings-analyst` (403 otherwise) and
carries the `fa_session` cookie (minted by the middleware on first contact).
The optional `X-OpenAI-Key` header carries a visitor's key for that request
only; it is never stored, and `api/redaction.py` masks it in every log line.

Error envelope for non-stream failures stays `{"error": {"code", "message",
"service"?}}` (raise `runtime.DataUnavailable` for 503; `HTTPException` with
`detail={"error": {...}}` is also accepted by the client).

`AnswerRequest`:

```
question: str            # 1..2000 chars after strip (server also enforces settings.question_max_chars)
conversation_id: str     # 8..64 chars [A-Za-z0-9_-]; the client mints one per conversation
context_ticker: str|None # the console symbol, upper-cased by the server
enrich: bool|None        # None -> runtime.web_enrichment_default()
web_tiers: "all"|"press"|"official" = "all"
charge: bool = True      # False for "Retry this question" and "Switch to T and ask again"
```

The pipeline session id is `f"{session_id}:{conversation_id}"`; the pipeline
hashes it (`fa.privacy.stable_session_identifier`) for the checkpoint thread
and the operator-funded usage identity. "New conversation" mints a new
`conversation_id`; the per-session quota (`api.session.quota`) carries on.

## 2. Server-sent events for `POST /api/answers`

Frames are produced by `api.streaming.frame`; the client parses them with
`web/src/api/stream.ts`. Order for a live question:

```
event: status      {"label": "Reading the filings", "node": "start", "draft": 0}   # synthesized, first frame, < 300 ms
event: status      {"label": <_EVENT_LABELS[node]>, "node": <node>, "draft": <drafts seen>}  # one per graph node
event: progress    {"words": <cumulative draft words>}      # every 25 words; never the text
event: answer      {<AnswerResult, partial>}                # at the finish node; no query_id, cost or enrichment
event: background  {"enrichment": {<Enrichment>, "streaming": true}}   # zero or more, from on_background
event: done        {<AnswerResult, final>}
: keepalive                                                 # every 15 s of silence
```

Failure paths:

- The pipeline returned an error route (`setup_required`, `invalid_request`,
  `service_busy`, `service_error`, `quota_exceeded`): the server still emits
  `done` with that `AnswerResult` (the card renders the trust line and the
  next actions), never `error`.
- The pipeline raised, or the session quota is exhausted before the call:
  `event: error {"route": "service_error" | "quota_exceeded" | "setup_required",
  "error_code", "message"}` and the stream closes. The quota case uses `error_code:
  "session_question_limit"` and the message
  `Session limit reached ({limit} questions). Start a new browser session later or contact the operator for access.`
  Any other raise is `error_code: "answer_failed"` with a retry message.
- OpenAI rejected the key (`openai.AuthenticationError`, HTTP 401
  `invalid_api_key`, found anywhere in the exception's cause chain by
  `fa.provider_errors`): `error_code: "provider_auth"`. Retrying with the same
  key cannot help, so the route says who has to act and no wording quotes any
  part of the key:

  | Key that failed | `route` | `message` | `next_actions` |
  |---|---|---|---|
  | The server's (`OPENAI_API_KEY`) | `service_error` | `The answer service's model key was rejected; the operator needs to update it.` | none (no Retry) |
  | The visitor's (`X-OpenAI-Key`) | `setup_required` | `Your API key was rejected; check it and try again.` | `[{"kind": "retry"}]` |

  The pipeline catches this inside the graph, so it normally arrives as the
  `done` frame's error result; if it is raised instead, the same `route`,
  `error_code` and `message` arrive as the `error` frame. Words live in
  `fa.present.chat.provider_auth_failure`. Both routes are refunded. The
  clients title the failure "Service unavailable" for `service_error` and
  "Setup required" for `setup_required`.
- Readiness not ready (`backend_unavailable`, `api_key_required`): HTTP 409
  with `{"error": {"code": <readiness code>, "message": <readiness message>}}`
  before any stream. The client shows it as the setup banner and holds the
  question.

Rules:

- `status.label` for a second `generate` update is the raw pipeline label;
  the client applies `stage_label` semantics (`draft > 1` means
  "Verifier flagged an issue · redrafting"). The server sets `draft` to the
  number of `Drafting with citations` events seen so far.
- The server maps the undeclared node `numeric_fallback` to
  "Searching the filings for the figure" (added to `fa.pipeline._EVENT_LABELS`).
- Draft text never leaves the server. `progress` carries only a word count.
- `answer` always precedes `background`, which always precedes `done`
  (pinned by a stream test).
- The client disconnecting stops the response, not the pipeline.
- Demo mode (`APP_MODE=demo`): the server emits `status` (Reading the
  filings), then `answer`, then `done` with the synthetic result from
  `fa.demo_data.answer` (scoped as `ui/data.answer` does today, answer
  prefixed with `Synthetic demo fixture — not company-reported or SEC-sourced.\n\n`,
  `is_synthetic: true`, `query_id: null`, `can_rate: false`).

## 3. `AnswerResult`

`fa/pipeline` public result plus API additions, minus server-only keys.
Pydantic model `AnswerResult` in `api/schemas.py` with `extra="allow"` so new
pipeline keys pass through; the fields below are declared and typed.

```
answer: str
route: str                 # numeric | narrative | comparison | recent | analysis | out_of_scope | refusal (demo)
                           # | setup_required | invalid_request | service_busy | service_error | quota_exceeded
tier: int | None           # 1 XBRL fact, 2 press-release fact
citations: list[Citation]
suggestions: list[str]
enrichment: Enrichment | None
tickers: list[str]
latency_ms: int
can_rate: bool
verification_failed: bool
evidence_unavailable: bool
outside_corpus_transcript: bool
error_code: str | None
source_state: str
usage: {input_tokens, output_tokens, total_tokens, cached_tokens?, web_search_calls?}   # totals only, no per-model map
cost_usd: float | None
cache_hit: bool
conversation_continuable: bool
omitted_sentences: int
omitted_details: list[{sentence, reasons: list[str], quote_covered: bool, figures_present?: bool}]
citations_repaired: int    # forwarded from the verifier (fa/graph AnswerState + _public_result gain the key)
next_actions: list[{kind, ticker?, question?, accession?, status?}]
report: Report | None      # dict, extra allowed; see section 5
query_id: int | None
is_synthetic: bool
charged: bool              # whether this question counted against the session quota
questions_asked: int       # the session counter after any refund
question_limit: int
presentation: Presentation
```

Removed before serialization: `rule_events`, `context_blocks`, `timings`,
`selected_accessions`, `usage.models`, `enrichment.usage`,
`enrichment.dropped_examples`. Error results from `_error_result` lack
`tickers`, `omitted_*`, `report`, `cache_hit`; the server fills defaults
(`tickers: [context_ticker]` when known, `0`, `[]`, `null`, `false`).

Quota: the server charges `api.session.quota` before calling the pipeline
when `charge` is true, and refunds when the final `route` is in
`fa.present.chat.REFUNDABLE_ROUTES` (`out_of_scope`, `service_busy`,
`service_error`, `setup_required`, `invalid_request`, and the demo fixture's
`refusal`, the synthetic twin of a live advice refusal) or the pipeline raised.
The limit is `runtime.question_limit()`. The pipeline's own daily reservation
(`session_usage`) is unchanged and remains authoritative.

`Citation` (extra allowed) declares: `n: int | str`, `header`, `snippet`,
`url`, `source_url`, `cik`, `ticker`, `company`, `form`, `filed_date`,
`period`, `period_end`, `accession`, `section`, `evidence_span: dict | None`,
`value`, `unit`, `tier`, `metric`, `derived`, `formula`, `inputs`,
`period_label`. URLs pass `fa.present.safety.safe_https_url` with the sec.gov
allowlist; a rejected URL is sent as `null` (never as text the client must
validate).

`Enrichment` (extra allowed): `text`, `sources: [{n, title, url, domain,
tier}]`, `tiers`, `followups: [{text, kind}]`, `dropped_units`, `empty?`,
`reason?`, `streaming?`. Source URLs pass `safe_https_url` (any https host,
no credentials); rejected ones become `null`.

## 4. `Presentation`

Built by `fa.present.presentation.build(result, *, directory=None)` from the
same result, so the words stay in tested Python. Every string is the one
`ui/components.py`, `ui/answer_notes.py` and `ui/webcard.py` produce today
(see the maps in the handoff's build log for the exact copy).

```
trust_line: str
badge: {label: str, tone: str}        # tone: numeric|narrative|comparison|recent|analysis|refusal|out_of_scope|muted
route_tone: str                       # for the card's left edge; same vocabulary as badge.tone
tier_chip: str | None                 # "press release · pre-XBRL" for tier 2, not synthetic
ticker_chips: list[str]               # first 4 distinct upper-cased tickers
withheld_summary: str | None          # "2 sentences withheld · 1 citation corrected"
withheld_items: list[{sentence, reason}]
withheld_note_intro: str              # the explanatory sentence pair
withheld_none: str                    # "Every sentence shown was verified against its cited passage."
sources_title: str                    # "Sources" | "Illustrative demo fixtures"
sources_count: str                    # "3 passages from 2 filings"
sources_hide_facts: bool              # true when a real report lists the F cells in its facts table
citations: list[{
  n: str, kind: "passage"|"fact"|"derived", company, ticker, form, filed, period, section, accession,
  heading: str,                       # "Apple Inc. (AAPL) · 10-K"  |  "Same filing as [1]"
  same_as: str | None,                # marker of the first card for the same accession
  meta: str,                          # source_meta(identity) | "Section X" (compact) | "Illustrative fixture · not SEC-sourced"
  details: str | None,                # "Filed 2026-08-05 · Accession 0001783879-26-000041"
  fact_line: str | None,              # "Revenue for the period ended 2026-06-27: $94.0 billion"
  show_passage: bool,                 # evidence_span.text is meaningfully longer than the snippet
  url: str | None, is_deep_link: bool, link_label: str | None   # "Open cited passage" | "Open filing"
}]
actions: list[{kind, label: str | None, caption: str | None, ticker?, question?, accession?, status?}]
actions_note: str | None              # the "If you meant one of these..." caption when it applies
web: {
  label: str,                         # "Background from the web · not from filings" (+ " · still searching")
  legend_tiers: list[str], tier_labels: {tier: label},
  who_is: {body, markers: list[int], tier} | null,
  units: [{date: str|null, label: str|null, body: str, markers: list[int], tier}],
  sources: [{n, label: "[W1] reuters.com", url: str|null, tier, aria: str}],
  followups: {filings: list[str], web: [{text, url, aria}]},
  followups_label: "People also ask", beyond_label: "Beyond the filings",
  empty_note: str | null,             # operator budget or "no credible web sources" note
  thumbs: {prompt, thanks, up_help, down_help}
} | null
rating: {helpful, not_helpful, thanks, error, reasons: [{code, label}], reason_label, reason_placeholder,
         comment_label, comment_placeholder, submit, reason_required, comment_max: 1000}
```

`badge.tone` and `route_tone` map to CSS tokens on the client
(`--route-<tone>`); the label text is the badge copy (including the
`* DEMO · SYNTHETIC` overrides when `is_synthetic`).

## 5. `Report`

Sent as the pipeline builds it (`fa/graph` statement analysis, peer
comparison, extracted tables) with these keys typed on the client:
`company, ticker, statements, horizon, periods, latest_label, headline[],
series{}, notes[], frame{key,title,question}, findings[], headings[],
compact, focus_chart, sources[], peer_table[], companies[], tables[]`.
Client formatting mirrors `ui/report.py`: `format_value(value, unit)`,
`change` arrows, the "derived" tag on D ids, chart order from
`CHARTS_FOR_STATEMENT`, USD series scaled to billions with the
" (US$ billions)" title, at most 3 extracted tables of 14 rows, compact
reports hide the headline table and charts unless `focus_chart` is set,
notes shown only when the narrative has no `Data notes:` heading. The
presentation carries `report_titles` (chart titles, headline title,
facts-used summary, peer title, table captions) so the words stay in Python:

```
presentation.report: {headline_title, facts_summary, peer_title, table_titles: list[str], chart_titles: {key: title}, notes_label} | null
```

## 6. Ingest stream

`POST /api/companies/{ticker}/ingest`:

```
event: status  {"label": "Ingesting AAPL", "detail": "Fetching filings, loading XBRL facts, embedding sections. A minute or three."}
: keepalive
event: done    {"ticker", "filings_registered", "filings_ingested", "failed", "chunks", "fact_rows",
                "readiness": {...CompanyReadiness.as_dict()}, "attempts": [{accession, state, chunks, error: {error_type, transient} | null}],
                "label": "Ingested 6 filings, 1,204 chunks, 25,135 facts"}
event: error   {"error_code": "ingest_failed" | "api_key_required" | "unknown_ticker", "message": ...}
```

Gates, in order: `runtime.can_ingest()` else 503 `unavailable` with
"Ingestion is operator-only on this deployment."; ticker in the EDGAR
directory else 404; `REQUIRE_USER_KEY` and no `X-OpenAI-Key` header → the
error frame with the pipeline's message. `fa.ingest.ingest_ticker` is not
changed (no progress callback); the work runs in a thread and finishes even
if the client disconnects. `attempts[].error.message` is not forwarded.

## 7. Client state

- `conversation_id`: `crypto.randomUUID()` per conversation, memory only.
- Key: React memory; "remember for this tab" mirrors to `sessionStorage`
  (`fa-key`) and is sent as `X-OpenAI-Key`. Never in `localStorage`, never in
  URLs, never logged.
- Messages: `{id, role: "user", text}` and `{id, role: "assistant", pending,
  label, draft, words, result: AnswerResult | null, background: Enrichment |
  null}`. `answer` fills `result` (card renders, rating disabled),
  `background` fills `background`, `done` replaces `result` and enables
  rating. A message keeps its own `rating`, `webRating`, `ratingError`.
- Held question: when the readiness check (409) or the runtime says a key is
  required, the composer keeps the text and shows "Ask now: {question}" once
  a key is saved.
- Citation chips (`[1]`, `[F1]`, `[D2]`) open the evidence pane at that
  citation; `[W3]` scrolls to the web source. `[` and `]` step through the
  latest answer's citations.

## 8. Tests that pin this contract

Python (`tests/api/`): event order (status first, answer before background
before done), keepalive comment, disconnect keeps the pipeline running,
quota charge and refund by route, 409 on readiness, demo stream, header
redaction (`sk-` never in captured logs), key validation (200/401/403/429/
network), rating validation (bad reason 400, comment cap), ingest gates.
`tests/present/`: every string in section 4 against fixtures ported from
`tests/test_answer_notes.py`, `tests/test_answer_rendering.py` and
`tests/test_entity_and_web_card.py`. The presentation of a fixed demo result
is exported to `tests/fixtures/answer_rendering.json` and asserted by Vitest
so the React card renders the same words.

## 9. Hardening rules (after the 2026-09-07 review)

- The `fa_session` cookie value is `<id>.<hmac>` signed with `SESSION_SECRET`
  (a per-process secret when unset); an unsigned or tampered value is
  replaced. `POST /api/keys/validate` refuses a request that has no
  established session (`400 session_required`), allows 5 checks a minute per
  session and 60 a minute per process.
- `charge: false` is honoured only against a token the previous answer
  granted (its `next_actions` offered `retry` or `switch_ticker`); otherwise
  the question is charged like any other. `done.charged` tells the client.
- Ratings and background ratings land only on `query_id`s the session asked
  (`404 unknown_query` otherwise) and, like console views and ingests, are
  limited to 30 writes a minute per session. Console views for symbols the
  directory does not know are not recorded.
- Ingest: a visitor key is checked for shape and verified with OpenAI before
  any filing is touched (`error api_key_invalid`); at most
  `PUBLIC_INGEST_MAX_CONCURRENT` (2) public ingestions run at once and one
  per symbol (`error ingest_busy`); the ticker path is at most 12 characters.
- Detached workers run under their own thread budget (`API_WORKER_LIMIT`, 12)
  so they never starve request handling or the health check; a stopping
  process waits `API_DRAIN_TIMEOUT` (90 s) for them. Every worker ends with
  exactly one terminal frame even if building it raises.
- Bodies are limited to 64 KB (413); validation errors and unexpected
  `KeyError`s wear the flat envelope without echoing input or internals;
  `report.sources[].url` passes the sec.gov allowlist like citations. Log
  formatting redacts keys in tracebacks as well as messages.
- Known consequence: the pipeline's own daily reservation is keyed on the
  hashed `session:conversation_id`, so on operator-funded deployments it
  resets per conversation; the in-memory session quota does not. BYOK
  deployments (the shipped configuration) key that reservation on the key.
