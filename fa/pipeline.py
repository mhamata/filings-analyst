"""The seam between the UI and the graph. ui/data.py imports exactly this.

Contract (mirrors ui.demo_data.answer, so the UI needs no changes):

    answer(question, session_id, api_key=None, on_event=None) ->
        {"answer", "route", "tier", "citations": [{n, header, snippet, url}],
         "latency_ms"}

Also serves the dashboard from real XBRL facts (overview, metric_series) once
a company is ingested. Nothing here connects to the database at import time:
the UI imports this module at startup to decide demo vs live, and that import
must always succeed.

Concurrency note: one process-wide graph with one checkpointer connection,
guarded by a lock. Right for a single-user MVP; a deployment with real traffic
moves the checkpointer to a connection pool.
"""
from __future__ import annotations

import json
import threading
import time

import psycopg
from psycopg.rows import dict_row

from fa import db, facts
from fa.config import settings
from fa.graph import BYOK_KEY, ENRICH_ENABLED, build_graph

_lock = threading.Lock()
_graph = None

_EVENT_LABELS = {
    "rewrite": "Restating the question",
    "analyze": "Analyzing the question",
    "facts": "Checking XBRL facts",
    "retrieve": "Searching the filings",
    "generate": "Drafting with citations",
    "verify": "Verifying the numbers",
    "enrich": "Searching the web for background",
    "refuse": "Declining",
    "finish": "Assembling citations",
}

_NO_KEY_ANSWER = ("No OpenAI API key is available. Add your key in the sidebar "
                  "(kept in session memory only) to ask live questions, or run "
                  "the server with OPENAI_API_KEY set.")

_BYOK_REQUIRED_ANSWER = (
    "This shared demo answers questions with your own OpenAI API key, so "
    "nobody's budget is spent but yours. Add a project-scoped key with a "
    "monthly cap in the sidebar; it stays in session memory, is sent only to "
    "OpenAI, and is never stored. The dashboards above are free to explore "
    "without a key.")


def _effective_key(api_key: str | None) -> str | None:
    """The key a request may use. In shared mode the operator's key is off
    the table: user key or nothing."""
    if settings.require_user_key:
        return api_key
    return api_key or (settings.openai_api_key or None)


def _get_graph():
    global _graph
    if _graph is None:
        from langgraph.checkpoint.postgres import PostgresSaver
        connection = psycopg.connect(settings.database_url, autocommit=True,
                                     row_factory=dict_row, prepare_threshold=0)
        saver = PostgresSaver(connection)
        saver.setup()  # idempotent: creates the checkpoint tables once
        _graph = build_graph(checkpointer=saver)
    return _graph


def answer(question: str, session_id: str = "", api_key: str | None = None,
           on_event=None, on_token=None, include_context: bool = False,
           enrich: bool | None = None,
           context_ticker: str | None = None) -> dict:
    """on_event receives node labels; on_token receives generation text deltas
    (from the generate node only), so the UI can stream the draft as it forms.
    enrich turns web background on (UI default from settings); eval callers
    pass False so benchmark and calibration runs never touch the web."""
    started = time.time()
    key = _effective_key(api_key)
    if not key:
        message = (_BYOK_REQUIRED_ANSWER if settings.require_user_key
                   else _NO_KEY_ANSWER)
        return {"answer": message, "route": "out_of_scope", "tier": None,
                "citations": [], "suggestions": [], "enrichment": None,
                "latency_ms": 0}

    stream_modes = ["updates", "messages"] if on_token else ["updates"]
    token = BYOK_KEY.set(key)  # ContextVar, never near the checkpoint
    enrich_token = ENRICH_ENABLED.set(
        settings.web_enrich if enrich is None else enrich)
    try:
        with _lock:
            graph = _get_graph()
            config = {"configurable": {"thread_id": session_id or "default"}}
            state = {"question": question, "context_ticker": context_ticker,
                     "history": [{"role": "user", "content": question}]}
            merged: dict = dict(state)
            for mode, chunk in graph.stream(state, config=config,
                                            stream_mode=stream_modes):
                if mode == "updates":
                    for node, values in chunk.items():
                        if on_event:
                            on_event(_EVENT_LABELS.get(node, node))
                        if values:
                            merged.update(values)
                elif mode == "messages":
                    message, metadata = chunk
                    if (metadata or {}).get("langgraph_node") == "generate":
                        delta = message.content if isinstance(message.content, str) else ""
                        if delta:
                            on_token(delta)
    finally:
        BYOK_KEY.reset(token)
        ENRICH_ENABLED.reset(enrich_token)

    result = {
        "answer": merged.get("answer") or merged.get("draft") or
                  "No answer was produced. Try rephrasing the question.",
        "route": merged.get("route", "narrative"),
        "tier": merged.get("tier"),
        "citations": merged.get("citations", []),
        "suggestions": merged.get("suggestions", []),
        "enrichment": merged.get("enrichment"),
        "selected_accessions": merged.get("selected_accessions", []),
        "latency_ms": int((time.time() - started) * 1000),
    }
    if include_context:  # for the eval judge, never for the UI
        result["context_blocks"] = merged.get("blocks", [])
    result["query_id"] = _log_query(session_id, question, result)
    return result


def answer_agent(question: str, session_id: str = "", api_key: str | None = None,
                 on_event=None, include_context: bool = False) -> dict:
    """The orchestration-ablation twin of answer(): same tools, agent-chosen
    sequence, no conversation checkpoint. Adds `steps` (tool rounds used)."""
    from langchain_core.messages import HumanMessage
    from fa.agent_graph import build_agent_graph

    started = time.time()
    key = _effective_key(api_key)
    if not key:
        message = (_BYOK_REQUIRED_ANSWER if settings.require_user_key
                   else _NO_KEY_ANSWER)
        return {"answer": message, "route": "out_of_scope", "tier": None,
                "citations": [], "latency_ms": 0, "steps": 0}

    global _agent_graph
    token = BYOK_KEY.set(key)
    try:
        with _lock:
            if _agent_graph is None:
                _agent_graph = build_agent_graph()
            merged: dict = {}
            state = {"messages": [HumanMessage(content=question)], "steps": 0}
            for update in _agent_graph.stream(state, stream_mode="updates"):
                for node, values in update.items():
                    if on_event:
                        labels = {"agent": "Choosing the next step",
                                  "tools": "Gathering evidence",
                                  "finish": "Writing the answer"}
                        on_event(labels.get(node, node))
                    if values:
                        for key, value in values.items():
                            if key == "blocks":  # additive reducer: mirror it
                                merged["blocks"] = merged.get("blocks", []) + value
                            elif key != "messages":
                                merged[key] = value
    finally:
        BYOK_KEY.reset(token)

    result = {
        "answer": merged.get("answer", ""),
        "route": merged.get("route", "agent"),
        "tier": merged.get("tier"),
        "citations": merged.get("citations", []),
        "latency_ms": int((time.time() - started) * 1000),
        "steps": merged.get("steps", 0),
    }
    if include_context:
        result["context_blocks"] = merged.get("blocks", [])
    result["query_id"] = _log_query(session_id, question,
                                    {**result, "route": "agent"})
    return result


_agent_graph = None


def rate(query_id: int | None, value: int) -> None:
    """Persist a thumbs rating; PRD 13.10 online evaluation."""
    if not query_id:
        return
    try:
        conn = db.connect()
        try:
            conn.execute("insert into ratings (query_id, value) values (%s, %s)",
                         (query_id, value))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def ingest(ticker: str, api_key: str | None = None) -> dict:
    """Lazy ingestion for the UI: one company, fetched and embedded once."""
    key = _effective_key(api_key)
    if not key:
        raise RuntimeError("This shared demo ingests new companies with your "
                           "own OpenAI key; add one in the sidebar first.")
    from fa.ingest import ingest_ticker
    return ingest_ticker(ticker, since="2025-01-01", limit=4, api_key=key)


def recent_filings(limit: int = 6) -> list[dict]:
    """The sidebar what's-new feed, from actually ingested filings."""
    conn = db.connect()
    try:
        rows = conn.execute(
            """select co.ticker, f.form, f.filing_date
               from filings f join companies co using (cik)
               where f.status = 'ingested'
               order by f.filing_date desc limit %s""", (limit,)).fetchall()
    finally:
        conn.close()
    titles = {"10-K": "Annual report", "10-Q": "Quarterly report",
              "8-K": "Earnings release"}
    return [{"ticker": ticker, "form": form,
             "what": titles.get(form, form),
             "when": filing_date.strftime("%b %-d")}
            for ticker, form, filing_date in rows]


def _log_query(session_id: str, question: str, result: dict) -> int | None:
    """Outcome logging for the eval loop. Never the API key, never a failure.
    Returns the row id so the UI can attach thumbs ratings."""
    try:
        conn = db.connect()
        try:
            row = conn.execute(
                """insert into queries (session_id, question, route, answer,
                                        citations, latency_ms, model, config)
                   values (%s, %s, %s, %s, %s, %s, %s, %s) returning id""",
                (session_id, question, result["route"], result["answer"],
                 json.dumps(result["citations"]), result["latency_ms"],
                 settings.gen_model, "graph-v1")).fetchone()
            conn.commit()
            return row[0]
        finally:
            conn.close()
    except Exception:
        return None


# ----------------------------------------------------- dashboard from facts --

_QUARTER_LABEL = "Q{q} {year}"


def _label(end_date) -> str:
    return _QUARTER_LABEL.format(q=(end_date.month - 1) // 3 + 1, year=end_date.year)


def is_ingested(ticker: str) -> bool:
    conn = db.connect()
    try:
        return conn.execute("select 1 from companies where ticker = %s",
                            (ticker.upper(),)).fetchone() is not None
    finally:
        conn.close()


def ingested_tickers() -> list[str]:
    conn = db.connect()
    try:
        return [t for (t,) in conn.execute("select ticker from companies")]
    finally:
        conn.close()


def _series(conn, cik: int, metric: str, n: int = 8) -> list[dict]:
    return list(reversed(facts.get_metric(conn, cik, metric, period="quarter", n=n)))


def _margin_series(conn, cik: int, n: int = 8) -> list[tuple]:
    """Gross margin by quarter; falls back to revenue minus cost of revenue."""
    revenue = {r["end_date"]: float(r["val"]) for r in _series(conn, cik, "revenue", n)}
    gross = {r["end_date"]: float(r["val"]) for r in _series(conn, cik, "gross_profit", n)}
    if not gross:
        cost = {r["end_date"]: float(r["val"])
                for r in _series(conn, cik, "cost_of_revenue", n)}
        gross = {end: revenue[end] - cost[end] for end in revenue if end in cost}
    return sorted((end, gross[end] / revenue[end])
                  for end in gross if end in revenue and revenue[end])


def overview(ticker: str) -> dict:
    conn = db.connect()
    try:
        cik, name = conn.execute(
            "select cik, name from companies where ticker = %s",
            (ticker.upper(),)).fetchone()
        revenue = _series(conn, cik, "revenue", 5)
        net_income = _series(conn, cik, "net_income", 5)
        eps = _series(conn, cik, "eps_diluted", 5)
        margins = _margin_series(conn, cik, 8)

        def yoy(series: list[dict]) -> float:
            if len(series) < 5 or not float(series[0]["val"]):
                return 0.0
            return float(series[-1]["val"]) / float(series[0]["val"]) - 1

        margin_now = margins[-1][1] if margins else None
        margin_then = margins[-5][1] if len(margins) >= 5 else margin_now
        return {
            "ticker": ticker.upper(), "name": name, "cik": cik,
            "period": _label(revenue[-1]["end_date"]) if revenue else "",
            "revenue_b": float(revenue[-1]["val"]) / 1e9 if revenue else 0.0,
            "revenue_yoy": yoy(revenue),
            "net_income_b": float(net_income[-1]["val"]) / 1e9 if net_income else 0.0,
            "net_income_yoy": yoy(net_income),
            "eps": float(eps[-1]["val"]) if eps else 0.0,
            "eps_yoy": yoy(eps),
            "gross_margin": margin_now,
            "gross_margin_pp": ((margin_now - margin_then) * 100
                                if margin_now is not None and margin_then else 0.0),
        }
    finally:
        conn.close()


def metric_series(ticker: str, metric: str) -> list[tuple[str, float]]:
    conn = db.connect()
    try:
        row = conn.execute("select cik from companies where ticker = %s",
                           (ticker.upper(),)).fetchone()
        if not row:
            return []
        cik = row[0]
        if metric == "gross_margin":
            return [(_label(end), round(value, 3))
                    for end, value in _margin_series(conn, cik, 8)]
        column = {"revenue": "revenue", "net_income": "net_income",
                  "eps": "eps_diluted"}[metric]
        scale = 1.0 if metric == "eps" else 1e9
        return [(_label(r["end_date"]), round(float(r["val"]) / scale, 2))
                for r in _series(conn, cik, column, 8)]
    finally:
        conn.close()
