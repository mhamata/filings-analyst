"""The answer-rendering fixture shared with the React app.

Both sides must show these exact words; the fixture is generated from
fa/present by scripts/export_answer_fixture.py, so changing any copy means
regenerating it and watching the TypeScript side fail until it matches.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from fa.present.presentation import build

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "answer_rendering.json"
SCRIPT = ROOT / "scripts" / "export_answer_fixture.py"


def _export_script():
    spec = importlib.util.spec_from_file_location("export_answer_fixture", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_fixture_matches_a_fresh_export():
    committed = json.loads(FIXTURE.read_text(encoding="utf-8"))
    fresh = json.loads(_export_script().render())
    assert [case["name"] for case in committed["cases"]] == [case["name"] for case in fresh["cases"]]
    for committed_case, fresh_case in zip(committed["cases"], fresh["cases"]):
        assert committed_case == fresh_case, committed_case["name"]
    assert committed == fresh


def test_every_case_carries_a_name_a_result_and_its_presentation():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture["contract"] == "answers-v1"
    names = [case["name"] for case in fixture["cases"]]
    assert len(names) == len(set(names)) and len(names) >= 9
    for case in fixture["cases"]:
        assert set(case) == {"name", "result", "presentation"}, case["name"]
        assert case["presentation"]["trust_line"], case["name"]
        assert case["presentation"]["badge"]["tone"], case["name"]


def test_the_fixture_covers_the_shapes_the_stream_carries():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    by_name = {case["name"]: case for case in fixture["cases"]}
    demo = by_name["demo numeric answer"]
    assert demo["result"]["is_synthetic"] is True
    assert demo["presentation"]["badge"]["label"] == "NUMERIC DEMO · SYNTHETIC"
    error = by_name["error result: service busy"]
    assert error["presentation"]["actions"][0]["label"] == "Retry this question"
    pair = by_name["same filing pair"]
    assert pair["presentation"]["citations"][1]["heading"] == "Same filing as [1]"
    tier2 = by_name["tier 2 press release fact"]
    assert tier2["presentation"]["tier_chip"] == "press release · pre-XBRL"
    web = by_name["web background with a who-is line, dates and follow-ups"]
    assert web["presentation"]["web"]["who_is"]["label"] == "Who is Virtu"
    assert web["presentation"]["web"]["units"][0]["date"] == "2025-01-13"
    assert web["presentation"]["web"]["followups"]["web"][0]["url"].startswith("https://www.google.com/search?q=")
    narrative = by_name["partial narrative answer before the web background"]
    assert narrative["presentation"]["withheld_summary"] == "1 sentence withheld · 1 citation corrected"
    assert narrative["presentation"]["citations"][0]["show_passage"] is True
    assert narrative["presentation"]["citations"][0]["link_label"] == "Open cited passage"
    # A committed presentation is what build() says today for that result.
    assert build(narrative["result"]) == narrative["presentation"]
