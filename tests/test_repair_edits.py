"""A repair returns only the sentences it changes; the rest stay verbatim."""
from fa import graph

PREVIOUS = [
    {"text": "Headline:", "citations": [], "quotes": [], "figures": []},
    {"text": "Apple's cash pile shrank to $65.2 billion in Q3 2026.", "citations": ["F4"], "quotes": [], "figures": []},
    {"text": "Management says liquidity is sufficient.", "citations": [2],
     "quotes": [{"block": 2, "span": "liquidity is sufficient"}], "figures": []},
    {"text": "Debt matures on schedule.", "citations": [2], "quotes": [], "figures": []},
]


def test_edits_replace_and_remove_by_exact_text():
    edits = [
        {"replace": "Apple's cash pile shrank to $65.2 billion in Q3 2026.",
         "sentence": {"text": "Apple's cash and securities came to $65.2 billion at the end of Q3 2026.",
                      "citations": ["D7"], "quotes": [], "figures": []}},
        {"replace": "Debt matures on schedule.", "sentence": None},
    ]
    merged = graph._apply_sentence_edits(PREVIOUS, edits)
    assert [s["text"] for s in merged] == [
        "Headline:", "Apple's cash and securities came to $65.2 billion at the end of Q3 2026.",
        "Management says liquidity is sufficient."]
    figures: dict = {}
    prose, quotes = graph._render_sentences(merged, figures)
    assert "[D7]" in prose and "[F4]" not in prose
    assert quotes[graph._sentence_key("Management says liquidity is sufficient. [2]")][0]["span"] == "liquidity is sufficient"


def test_a_replace_text_may_carry_the_old_markers_and_match_by_opening_words():
    edits = [{"replace": "Apple's cash pile shrank to $65.2 billion in Q3 2026. [F4]",
              "sentence": "Apple's cash pile shrank to $65.2 billion in Q3 2026. [F4] [D7]"}]
    merged = graph._apply_sentence_edits(PREVIOUS, edits)
    assert merged[1]["text"].endswith("[D7]")
    partial = [{"replace": "Management says liquidity is sufficient", "sentence": None}]
    assert [s["text"] for s in graph._apply_sentence_edits(PREVIOUS, partial)] == [
        "Headline:", "Apple's cash pile shrank to $65.2 billion in Q3 2026.", "Debt matures on schedule."]


def test_an_edit_that_names_no_sentence_means_a_full_redraft():
    assert graph._apply_sentence_edits(PREVIOUS, [{"replace": "A sentence that was never written.", "sentence": None}]) is None
    assert graph._apply_sentence_edits(PREVIOUS, [{"replace": "", "sentence": None}]) is None
    assert graph._apply_sentence_edits(PREVIOUS, ["not an edit"]) is None


def test_rendering_a_sentence_list_matches_parsing_the_same_json():
    import json
    content = json.dumps({"sentences": PREVIOUS})
    figures_a: dict = {}
    figures_b: dict = {}
    assert graph._parse_structured_draft(content, figures_a) == graph._render_sentences(PREVIOUS, figures_b)
    assert figures_a == figures_b
    assert graph._load_structured("```json\n{\"edits\": []}\n```") == {"edits": []}
    assert graph._load_structured("not json") is None


def test_an_edit_matches_despite_quote_style_trailing_punctuation_or_one_changed_word():
    curly = [{"replace": "Apple\u2019s cash pile shrank to $65.2 billion in Q3 2026", "sentence": None}]
    assert [s["text"] for s in graph._apply_sentence_edits(PREVIOUS, curly)][1] == "Management says liquidity is sufficient."
    near = [{"replace": "Apple's cash pile fell to $65.2 billion in Q3 2026.", "sentence": None}]
    assert [s["text"] for s in graph._apply_sentence_edits(PREVIOUS, near)][1] == "Management says liquidity is sufficient."
    far = [{"replace": "Management says nothing about liquidity or anything else at all.", "sentence": None}]
    assert graph._apply_sentence_edits(PREVIOUS, far) is None
