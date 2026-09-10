from __future__ import annotations

import pytest
from langchain_core.documents import Document
from langchain_core.messages import AIMessage
from langchain_core.retrievers import BaseRetriever

from fa.model_budget import (
    ModelBudgetExceeded,
    RequestModelBudget,
    consume_provider_request,
    mark_provider_usage_complete,
    mark_provider_usage_failed,
    provider_max_retries,
    reset_budget,
    set_budget,
)
from fa.retrievers import RrfFusionRetriever
from fa.pipeline import _ProviderBudgetCallback


def test_provider_budget_rejects_a_call_before_exceeding_the_call_limit():
    budget = RequestModelBudget(max_input_tokens=100, max_calls=1)
    token = set_budget(budget)
    try:
        consume_provider_request(["first request"], usage_reported=True)
        with pytest.raises(ModelBudgetExceeded, match="call limit"):
            consume_provider_request(["second request"], usage_reported=True)
    finally:
        reset_budget(token)

    assert budget.calls == 1


def test_provider_budget_rejects_input_before_dispatch_and_tracks_unreported_calls():
    budget = RequestModelBudget(max_input_tokens=3, max_calls=2)
    token = set_budget(budget)
    try:
        consume_provider_request(["one token"], usage_reported=False)
        with pytest.raises(ModelBudgetExceeded, match="input-token limit"):
            consume_provider_request(
                ["this request contains far too many tokens"],
                usage_reported=False,
            )
    finally:
        reset_budget(token)

    assert (budget.calls, budget.unreported_calls) == (1, 1)


@pytest.mark.parametrize("reservation", [-1, True, 1.5])
def test_invalid_precounted_reservations_cannot_bypass_the_input_envelope(reservation):
    budget = RequestModelBudget(max_input_tokens=100, max_calls=2)
    with pytest.raises(ModelBudgetExceeded, match="nonnegative integer"):
        budget.consume_tokens(reservation, usage_reported=False)
    assert (budget.calls, budget.input_tokens) == (0, 0)


def test_usage_bearing_calls_settle_only_after_successful_completion():
    budget = RequestModelBudget(max_input_tokens=100, max_calls=2)
    token = set_budget(budget)
    try:
        consume_provider_request(["request"], usage_reported=True)
        assert budget.usage_complete is False
        mark_provider_usage_complete()
        assert budget.usage_complete is True
        mark_provider_usage_failed()
        assert budget.usage_complete is False
    finally:
        reset_budget(token)


def test_empty_model_end_cannot_claim_that_usage_was_reported():
    callback = _ProviderBudgetCallback()
    budget = RequestModelBudget(max_input_tokens=100, max_calls=2)
    token = set_budget(budget)
    try:
        callback.on_chat_model_start({}, [[AIMessage(content="request")]])
        callback.on_llm_end(type("EmptyResult", (), {
            "llm_output": {}, "generations": [],
        })())
    finally:
        reset_budget(token)

    assert budget.usage_complete is False
    assert (budget.completed_usage_calls, budget.failed_usage_calls) == (0, 1)


def test_model_end_settles_only_its_own_usage_bearing_completion():
    callback = _ProviderBudgetCallback()
    budget = RequestModelBudget(max_input_tokens=100, max_calls=2)
    token = set_budget(budget)
    try:
        callback.on_chat_model_start({}, [[AIMessage(content="request")]])
        message = AIMessage(
            content="answer",
            usage_metadata={
                "input_tokens": 2, "output_tokens": 1, "total_tokens": 3,
            },
        )
        generation = type("Generation", (), {"message": message})()
        result = type("UsageResult", (), {
            "llm_output": {}, "generations": [[generation]],
        })()
        callback.on_llm_end(result)
    finally:
        reset_budget(token)

    assert budget.usage_complete is True
    assert budget.completed_usage_calls == 1


def test_sdk_retries_are_disabled_only_inside_an_answer_budget():
    assert provider_max_retries(2) == 2
    token = set_budget(RequestModelBudget(max_input_tokens=100, max_calls=2))
    try:
        assert provider_max_retries(2) == 0
    finally:
        reset_budget(token)


class _BudgetAwareRetriever(BaseRetriever):
    chunk_id: int
    billable: bool = False

    def _get_relevant_documents(self, query: str, *, run_manager):
        if self.billable:
            consume_provider_request([query])
        return [Document(
            page_content=query,
            metadata={"chunk_id": self.chunk_id},
        )]


def test_hybrid_retrieval_propagates_the_provider_budget_to_worker_threads():
    fusion = RrfFusionRetriever(
        retrievers=[
            _BudgetAwareRetriever(chunk_id=1, billable=True),
            _BudgetAwareRetriever(chunk_id=2),
        ],
        top_n=2,
    )
    budget = RequestModelBudget(max_input_tokens=100, max_calls=2)
    token = set_budget(budget)
    try:
        fusion.invoke("revenue")
    finally:
        reset_budget(token)

    assert (budget.calls, budget.unreported_calls) == (1, 1)
