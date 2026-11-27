"""DeepEval through the assembler's own providers.

DeepEval's metrics (G-Eval, faithfulness, contextual precision and the rest) call a
model through its `DeepEvalBaseLLM`. This adapter is that class over a `Provider`, so
the library's metric catalogue runs on Ollama, on the Claude API or on the fake provider,
with every call tagged, costed and traced like the assembler's own judge. DeepEval is
in the optional `operations` group (`uv sync --extra operations`); importing this module
without it raises a clear error. See docs/design.md §6.
"""

import asyncio
from typing import Any

from pydantic import BaseModel

from assembler.models.ledger import UsageLedger
from assembler.models.provider import Provider

try:
    from deepeval.models.base_model import DeepEvalBaseLLM
except ImportError as e:  # pragma: no cover - exercised only without the extra
    raise ImportError("deepeval is not installed; run `uv sync --extra operations`") from e


class ProviderModel(DeepEvalBaseLLM):
    """A DeepEval model backed by one of the assembler's providers."""

    def __init__(self, provider: Provider, ledger: UsageLedger | None = None) -> None:
        self.provider = provider
        self.ledger = ledger
        super().__init__(model_name=provider.model)

    def load_model(self) -> Provider:
        return self.provider

    def get_model_name(self) -> str:
        return f"{self.provider.name}/{self.provider.model}"

    async def a_generate(self, prompt: str, schema: type[BaseModel] | None = None, **_: Any):
        if schema is not None:
            result = await self.provider.structured(prompt, schema, purpose="eval.deepeval")
            if self.ledger is not None:
                await self.ledger.record(result.usage)
            return result.value
        completion = await self.provider.complete(prompt, purpose="eval.deepeval")
        if self.ledger is not None:
            await self.ledger.record(completion.usage)
        return completion.text

    def generate(self, prompt: str, schema: type[BaseModel] | None = None, **kwargs: Any):
        return asyncio.run(self.a_generate(prompt, schema, **kwargs))


async def faithfulness(
    provider: Provider,
    question: str,
    answer: str,
    passages: list[str],
    ledger: UsageLedger | None = None,
) -> tuple[float, str]:
    """DeepEval's FaithfulnessMetric on one answer: (score 0..1, reason)."""
    from deepeval.metrics import FaithfulnessMetric
    from deepeval.test_case import LLMTestCase

    metric = FaithfulnessMetric(model=ProviderModel(provider, ledger), include_reason=True)
    case = LLMTestCase(input=question, actual_output=answer, retrieval_context=passages)
    await metric.a_measure(case)
    return float(metric.score or 0.0), metric.reason or ""
