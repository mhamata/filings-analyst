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
citations). correctness versus the REFERENCE: 0 wrong or missing, 1 partially
right, 2 right (2 only if no reference given and the answer is fully supported).
abstained: true if the answer declines or says the information is unavailable."""


class Judgment(BaseModel):
    faithfulness: float = Field(ge=0, le=1)
    citation_precision: float = Field(ge=0, le=1)
    correctness: int = Field(ge=0, le=2)
    abstained: bool
    notes: str = ""


def judge(question: str, answer: str, context_text: str,
          reference: str | None = None, api_key: str | None = None) -> dict:
    kwargs = {"model": settings.fast_model}
    if api_key:
        kwargs["api_key"] = api_key
    model = ChatOpenAI(**kwargs).with_structured_output(Judgment)
    user = (f"QUESTION:\n{question}\n\nCONTEXT BLOCKS:\n{context_text[:24000]}\n\n"
            f"REFERENCE:\n{reference or '(none)'}\n\nANSWER:\n{answer}")
    try:
        return model.invoke([{"role": "system", "content": JUDGE_SYSTEM},
                             {"role": "user", "content": user}]).model_dump()
    except Exception as error:
        return {"faithfulness": 0.0, "citation_precision": 0.0, "correctness": 0,
                "abstained": False, "notes": f"judge error: {error}"}
