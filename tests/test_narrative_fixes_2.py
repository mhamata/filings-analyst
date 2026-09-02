"""Second round of verifier fixes from the benchmark: abbreviations, coordinated
clauses, press-release periods, partial form resolution, reference numbers,
and quote normalization."""
from __future__ import annotations

from fa import graph


def test_abbreviations_do_not_end_a_sentence():
    text = ("Micron said the jury assigned damages of $425.0 million for infringement of "
            "U.S. Patent No. 7,619,912 and $20.0 million for U.S. Patent No. 11,093,417. [2] "
            "A second sentence follows. [2]")

    sentences = [match.group(0).strip() for match in graph._sentence_matches(text)]

    assert len(sentences) == 2
    assert sentences[0].endswith("11,093,417. [2]")


def test_company_suffixes_still_end_sentences_before_a_capital():
    text = "Revenue rose at Apple Inc. The company also cut costs. [1]"

    sentences = [m.group(0).strip() for m in graph._sentence_matches(text) if m.group(0).strip()]

    assert len(sentences) == 2


def test_coordinated_clauses_split_at_comma_and():
    text = ("Microsoft Cloud revenue was $59.3 billion and increased 27%, and commercial "
            "remaining performance obligation increased 84% to $678 billion.")

    clauses = {clause.strip() for clause, _claim, _window in graph._local_numeric_clauses(text)}

    assert any(clause.startswith("Microsoft Cloud revenue") and "obligation" not in clause
               for clause in clauses)
    assert any(clause.startswith("commercial remaining performance obligation")
               for clause in clauses)


PRESS_RELEASE = {
    "n": 1, "form": "8-K", "period_end": "2026-07-29", "fiscal_year_end_month": 6,
    "cik": 789019, "ticker": "MSFT", "company": "MICROSOFT CORP",
    "header": "MICROSOFT CORP | 8-K (period ended 2026-07-29) | PR-0",
    "text": ("Microsoft Cloud revenue was $59.3 billion and increased 27%, and commercial "
             "remaining performance obligation increased 84% to $678 billion."),
}


def test_a_press_release_reports_on_the_quarter_before_its_event_date():
    assert graph._event_period_ends(PRESS_RELEASE) == {"2026-06-30", "2026-05-31", "2026-04-30"}
    claim = "Microsoft Cloud revenue for the quarter ended June 30, 2026 was $59.3 billion. [1]"
    stale = "Microsoft Cloud revenue for the quarter ended June 30, 2025 was $59.3 billion. [1]"

    assert graph._context_supports_claim("$59.3 billion", claim, [PRESS_RELEASE]) is True
    assert graph._context_supports_claim("$59.3 billion", stale, [PRESS_RELEASE]) is False


def test_fiscal_quarter_labels_match_a_press_release():
    claim = "Microsoft Cloud revenue in Q4 2026 was $59.3 billion. [1]"

    assert graph._context_supports_claim("$59.3 billion", claim, [PRESS_RELEASE]) is True


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class _Connection:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=None):
        return _Result(self.rows)

    def close(self):
        pass


def test_an_indexed_form_is_retrieved_even_when_another_form_is_skipped(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _Connection(
        [("0001045810-26-000060", "ingested"), ("0001045810-26-000071", "skipped")]))

    resolution = graph._resolve_filing_accessions(
        {"ciks": [1045810], "latest": True, "forms": ["10-Q", "8-K"]})

    assert list(resolution) == ["0001045810-26-000060"]
    assert resolution.unavailable_status == {"accession": "0001045810-26-000071", "status": "skipped"}


def test_reference_numbers_are_not_counts():
    text = "U.S. Patent No. 7,619,912 covers the design; Tesla delivered 12,364 Other models vehicles."

    counts = [match.group(0) for match in graph._plain_count_matches(text)]

    assert counts == ["12,364"]


def test_quotes_tolerate_inline_xbrl_spacing():
    block = {"n": 2, "text": "the jury found that Micron should pay $ 425 million for infringement, up 43 %."}
    sentence = "Micron should pay $425.0 million in damages. [2]"

    assert graph._quote_block({"block": 2, "span": "Micron should pay $425 million for infringement"},
                              sentence, [block]) is block
    assert graph._normalized_text("up 43 %") == "up 43%"


def test_sets_flag_limits_the_run():
    args = graph  # placeholder to keep import order stable
    from eval.run_experiments import _parser
    parsed = _parser().parse_args(["--engines", "pipeline", "--sets", "narrative"])
    assert parsed.sets == "narrative"
    assert parsed.engines == "pipeline"
