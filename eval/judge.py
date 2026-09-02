"""LLM judge for narrative answers (PRD 13.6).

Scores three things against the SAME context the generator saw: faithfulness
(share of claims supported by the cited blocks), citation precision (share of
citations that support their sentence), and correctness against the reference
answer. The judge checks grounding, not world knowledge, and runs on the fast
model with a different prompt than the generator to reduce self-agreement.

Calibration is not optional: hand-grade 30 answers, run the judge on the same
30, and report the agreement number before trusting any judge column.
"""
from __future__ import annotations

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from fa.config import settings

JUDGE_SYSTEM = """You grade an answer produced strictly from the provided context
blocks. Be strict. faithfulness: fraction of factual claims supported by the
cited or provided blocks (0 to 1). citation_precision: fraction of citation
markers whose block actually supports the attached sentence (0 to 1; 0 if no
citations). correctness: 0 wrong or missing, 1 partially right, 2 right. Judge
correctness against the REFERENCE when one is given (2 means the answer states
what the reference states, in any wording); when no reference is given, 2
means the answer is complete and fully supported by the context.
abstained: true if the answer declines or says the information is unavailable.
readability: 0 legal or accounting boilerplate pasted without explanation,
1 mostly plain language with some undefined jargon, 2 plain everyday language
that leads with the answer and defines any term of art it uses."""

# Characters of context shown to the judge. The generator reads up to 16,000
# tokens on enumeration questions, so the cap sits well above that; a judge
# that saw less context than the generator scored grounded claims as unfaithful.
CONTEXT_CHAR_CAP = 80_000


class Judgment(BaseModel):
    faithfulness: float = Field(ge=0, le=1)
    citation_precision: float = Field(ge=0, le=1)
    correctness: int = Field(ge=0, le=2)
    abstained: bool
    readability: int = Field(default=1, ge=0, le=2)
    notes: str = ""


def judge_error(message: str) -> dict:
    """A judge failure is recorded as missing, never as a zero score: a zero
    was indistinguishable from a bad answer and dragged every mean down."""
    return {"faithfulness": None, "citation_precision": None, "correctness": None,
            "abstained": None, "readability": None, "error": True,
            "notes": f"judge error: {message}"}


def judge(question: str, answer: str, context_text: str,
          reference: str | None = None, api_key: str | None = None) -> dict:
    kwargs: dict = {"model": settings.fast_model}
    if api_key:
        kwargs["api_key"] = api_key
    user = (f"QUESTION:\n{question}\n\nCONTEXT BLOCKS:\n"
            f"{context_text[:CONTEXT_CHAR_CAP]}\n\n"
            f"REFERENCE:\n{reference or '(none)'}\n\nANSWER:\n{answer}")
    messages = [{"role": "system", "content": JUDGE_SYSTEM},
                {"role": "user", "content": user}]
    # Deterministic where the provider allows it. Reasoning models reject a
    # temperature at call time; they then run at their default and the
    # benchmark's repeat count is what reports variance.
    attempts = ({**kwargs, "temperature": 0}, kwargs)
    last_error: Exception | None = None
    for attempt in attempts:
        try:
            model = ChatOpenAI(**attempt).with_structured_output(Judgment)
            verdict = model.invoke(messages).model_dump()
        except Exception as error:
            last_error = error
            if "temperature" in str(error).lower() and "temperature" in attempt:
                continue
            return judge_error(str(error))
        verdict["error"] = False
        return verdict
    return judge_error(str(last_error))
