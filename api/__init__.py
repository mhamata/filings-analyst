"""HTTP API for Filings Analyst.

A thin FastAPI layer over ``fa.pipeline`` and the runtime trust modes. The
package holds no product logic of its own: routes validate and shape, services
cache and translate, and everything about filings, facts, verification and
answers lives in ``fa``.
"""
