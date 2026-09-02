"""Filing sentences are normalised into one-figure shapes before binding."""
from fa import evidence


def test_distributive_repurchase_sentence_expands_per_period():
    text = ("We repurchased 70 million and 262 million shares of our common stock for $12.6 billion "
            "and $36.7 billion during the third quarter and first nine months of fiscal year 2026, respectively.")
    variants = evidence.expand_distributive(text)
    assert len(variants) == 3
    assert variants[1] == ("We repurchased 70 million shares of our common stock for $12.6 billion "
                           "during the third quarter of fiscal year 2026.")
    assert variants[2] == ("We repurchased 262 million shares of our common stock for $36.7 billion "
                           "during the first nine months of fiscal year 2026.")


def test_leading_period_group_and_appositive_pairs():
    text = ("In the second quarter and first half of fiscal year 2027, we repurchased 94 million and "
            "203 million shares of our common stock for $19.7 billion and $39.8 billion, respectively.")
    variants = evidence.expand_distributive(text)
    assert variants[1].startswith("In the second quarter of fiscal year 2027, we repurchased 94 million shares")
    assert "$19.7 billion." in variants[1] and "203 million" not in variants[1]

    text = ("Reality Labs RL revenue in the three and six months ended June 30, 2026 increased $61 million, "
            "or 16%, and $51 million, or 7%, respectively, compared to the same periods in 2025.")
    variants = evidence.expand_distributive(text)
    assert variants[1] == ("Reality Labs RL revenue in the three months ended June 30, 2026 increased "
                           "$61 million, or 16%, compared to the same periods in 2025.")
    assert variants[2].startswith("Reality Labs RL revenue in the six months ended June 30, 2026 increased $51 million, or 7%")


def test_plain_sentences_and_unequal_groups_are_left_alone():
    assert evidence.expand_distributive("Revenue was $94.9 billion in the quarter.") == ["Revenue was $94.9 billion in the quarter."]
    text = "We opened 3 and 4 stores in the first quarter, second quarter and third quarter."
    assert evidence.expand_distributive(text) == [text]
    text = "Net sales increased 8% to $94.9 billion compared to $85.8 billion."
    assert evidence.expand_distributive(text) == [text]


def test_figure_segment_stops_at_explanatory_connectors():
    text = ("RL loss from operations in the three months ended June 30, 2026 increased $89 million, or 2%, "
            "compared to the same period in 2025, driven by higher RL costs and expenses partially offset "
            "by an increase in revenue.")
    segment = evidence.figure_segment(text, text.index("$89"))
    assert segment.endswith("compared to the same period in 2025")
    assert "revenue" not in segment
    tail = evidence.figure_segment(text, text.index("revenue")).lstrip(", ")
    assert tail.startswith(("driven by", "partially offset by"))


def test_conversions_are_stripped():
    assert evidence.strip_conversions("imposed a €2.4 billion ($2.7 billion as of June 27, 2017) fine.") == \
        "imposed a €2.4 billion fine."
    assert evidence.strip_conversions("a fine of €1.5 billion ($1.7 billion as of March 20, 2019) and directed") == \
        "a fine of €1.5 billion and directed"
    assert evidence.strip_conversions("revenue of $2.1 billion (up 20%)") == "revenue of $2.1 billion (up 20%)"


def test_other_parenthetical_figures_are_removed_but_the_kept_one_stays():
    text = "Revenue in Intelligent Cloud was $39.3 billion and increased 32% (up 31% in constant currency)."
    assert evidence.strip_other_parentheticals(text, "32%") == \
        "Revenue in Intelligent Cloud was $39.3 billion and increased 32%."
    assert evidence.strip_other_parentheticals(text, "31%") == text
    assert evidence.strip_other_parentheticals("a fine (see Note 12) applies", "€1 billion") == "a fine (see Note 12) applies"
