"""Compatibility shim: the synthetic fixtures moved to ``fa.demo_data`` for the
HTTP API. The Streamlit shell keeps importing ``ui.demo_data`` until cutover;
both names refer to the same module object, so monkeypatches apply to both.
"""
from fa.demo_data import *  # noqa: F401,F403
from fa import demo_data as _module

overview = _module.overview
series = _module.series
filings_for = _module.filings_for
recent_filings = _module.recent_filings
find_tickers = _module.find_tickers
answer = _module.answer
edgar_url = _module.edgar_url
COMPANIES = _module.COMPANIES
QUARTERS = _module.QUARTERS
METRICS = _module.METRICS
EXAMPLE_QUESTIONS = _module.EXAMPLE_QUESTIONS
REFUSAL = _module.REFUSAL
