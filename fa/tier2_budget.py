"""Separate, opt-in generation reservations for text-only OpenAI extraction.

Input reservations include messages, the function schema, and framing. They
are deliberately conservative allowances, not exact provider-billed tokens.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from decimal import Decimal

from fa.ingestion_budget import IngestionBudgetError, _positive_decimal
from fa.model_budget import ModelBudgetExceeded, RequestModelBudget

SUPPORTED_MODELS = {"gpt-5.4-mini", "gpt-5.4"}
FRAMING_ALLOWANCE_TOKENS = 4096


class Tier2BudgetError(IngestionBudgetError):
    """Generation requires its own configured and model-bound allowance."""


class Tier2BudgetExceeded(Tier2BudgetError):
    """The next generation would exceed the authorized run allowance."""


@dataclass
class Tier2GenerationBudget:
    model: str
    max_input_tokens: int
    max_calls: int
    max_output_tokens: int
    max_usd: Decimal
    input_usd_per_million: Decimal
    output_usd_per_million: Decimal
    reserved_usd: Decimal = field(default=Decimal("0"), init=False)
    reserved_output_tokens: int = field(default=0, init=False)
    _envelope: RequestModelBudget = field(init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self):
        if self.model not in SUPPORTED_MODELS:
            raise Tier2BudgetError("Tier 2 budget supports only the configured text-only OpenAI GPT-5.4 extraction models.")
        for value in (self.max_input_tokens, self.max_calls, self.max_output_tokens):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise Tier2BudgetError("Tier 2 input, call, and per-call output limits must be positive integers.")
        try:
            self.max_usd = _positive_decimal(self.max_usd, "Tier 2 USD limit")
            self.input_usd_per_million = _positive_decimal(self.input_usd_per_million, "Tier 2 input price")
            self.output_usd_per_million = _positive_decimal(self.output_usd_per_million, "Tier 2 output price")
        except IngestionBudgetError as error:
            raise Tier2BudgetError(str(error)) from None
        self._envelope = RequestModelBudget(self.max_input_tokens, self.max_calls)

    def validate_model(self, model: str) -> None:
        if model != self.model:
            raise Tier2BudgetError("The extraction model does not match its separately configured price.")

    def reserve(self, messages: list[dict], tool_schema: dict) -> None:
        if not messages or any(not isinstance(message, dict) or message.get("role") not in {"system", "user"} or not isinstance(message.get("content"), str)
                               for message in messages):
            raise Tier2BudgetError("Tier 2 reservations support system/user text messages only.")
        if (not isinstance(tool_schema, dict) or tool_schema.get("type") != "function"
                or not isinstance(tool_schema.get("function"), dict)
                or not isinstance(tool_schema["function"].get("name"), str)
                or not tool_schema["function"]["name"]):
            raise Tier2BudgetError("The extraction function schema is required for a generation reservation.")
        payload = {"model": self.model, "messages": messages, "tools": [tool_schema],
                   "tool_choice": {"type": "function", "function": {"name": tool_schema["function"]["name"]}},
                   "parallel_tool_calls": False, "max_completion_tokens": self.max_output_tokens}
        # A UTF-8 byte allowance is intentionally larger than ordinary text
        # token counts. Include the whole tool schema plus explicit framing
        # headroom; never present this as exact OpenAI token accounting.
        input_allowance = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + FRAMING_ALLOWANCE_TOKENS
        cost = (Decimal(input_allowance) * self.input_usd_per_million
                + Decimal(self.max_output_tokens) * self.output_usd_per_million) / Decimal(1_000_000)
        with self._lock:
            if self.reserved_usd + cost > self.max_usd:
                raise Tier2BudgetExceeded("Tier 2 stopped before exceeding its generation USD allowance.")
            try:
                self._envelope.consume_tokens(input_allowance, usage_reported=False)
            except ModelBudgetExceeded as error:
                raise Tier2BudgetExceeded(str(error)) from None
            # Reserve the full output cap, including reasoning. A timeout or
            # parser failure cannot safely refund already dispatched work.
            self.reserved_usd += cost
            self.reserved_output_tokens += self.max_output_tokens

    def summary(self) -> dict:
        with self._lock:
            return {"model": self.model, "calls": self._envelope.calls,
                    "max_calls": self.max_calls, "max_input_tokens": self.max_input_tokens,
                    "max_output_tokens_per_call": self.max_output_tokens,
                    "reserved_input_allowance_tokens": self._envelope.input_tokens,
                    "reserved_output_tokens": self.reserved_output_tokens,
                    "max_usd": str(self.max_usd), "reserved_usd": str(self.reserved_usd),
                    "scope": "Tier 2 generation only; conservative reservations, not settled provider charges"}


def require_tier2_budget(budget: Tier2GenerationBudget | None, model: str) -> Tier2GenerationBudget:
    if not isinstance(budget, Tier2GenerationBudget):
        raise Tier2BudgetError("Tier 2 extraction requires a separate generation budget with its own model, prices, and limits.")
    budget.validate_model(model)
    return budget


def optional_configured_budget(configuration) -> Tier2GenerationBudget | None:
    values = (configuration.tier2_budget_model, configuration.tier2_budget_max_input_tokens,
              configuration.tier2_budget_max_calls, configuration.tier2_budget_max_usd,
              configuration.tier2_budget_input_usd_per_million, configuration.tier2_budget_output_usd_per_million)
    if not any(values):
        return None
    budget = Tier2GenerationBudget(
        model=configuration.tier2_budget_model,
        max_input_tokens=configuration.tier2_budget_max_input_tokens,
        max_calls=configuration.tier2_budget_max_calls,
        max_output_tokens=configuration.tier2_max_output_tokens,
        max_usd=configuration.tier2_budget_max_usd,
        input_usd_per_million=configuration.tier2_budget_input_usd_per_million,
        output_usd_per_million=configuration.tier2_budget_output_usd_per_million,
    )
    return require_tier2_budget(budget, configuration.fast_model)
