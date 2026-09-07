"""The synthetic demo fixture: an analysis question gets a report whose
figures are marked as demo content."""
from fa import demo_data


def test_demo_mode_answers_an_analysis_question_with_a_report():
    result = demo_data.answer("Analyze Apple's income statement and create an analyst report")
    assert result["route"] == "analysis"
    assert result["report"]["headline"][0]["label"] == "Revenue"
    assert set(result["report"]["series"]) == {"income", "margins"}
    assert "[F1]" in result["answer"] and "[D1]" in result["answer"]
    assert any(c["n"] == "D3" for c in result["citations"])
    assert "Synthetic demo fixture" in result["answer"]
    assert demo_data.answer("What was Apple's revenue last quarter?")["route"] != "analysis"
