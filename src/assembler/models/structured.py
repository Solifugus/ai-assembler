"""Structured output with bounded validation retry.

A provider's `structured()` makes one attempt. This wrapper retries a bounded number
of times, feeding the validation error back to the model so it can correct itself.
The alternative, parsing model text with regular expressions, is brittle and fails
silently; validation fails loudly and the retry fixes most cases.
"""

from pydantic import BaseModel

from assembler import log
from assembler.models.provider import Provider, Structured, StructuredOutputError, T, Usage

logger = log.get(__name__)

RETRY_INSTRUCTION = (
    "\n\nYour previous answer did not satisfy the required schema. The validation error was:\n"
    "{error}\n\nPrevious answer:\n{text}\n\nAnswer again, satisfying the schema exactly."
)


class StructuredFailure(Exception):
    def __init__(self, attempts: int, last: StructuredOutputError, usages: list[Usage]) -> None:
        super().__init__(f"structured output failed after {attempts} attempts: {last}")
        self.attempts = attempts
        self.last = last
        self.usages = usages


async def structured(
    provider: Provider,
    prompt: str,
    schema: type[T],
    *,
    system: str | None = None,
    purpose: str = "",
    max_attempts: int = 3,
    on_usage=None,
) -> Structured[T]:
    """Call `provider.structured` up to `max_attempts` times. Returns the first valid result."""
    usages: list[Usage] = []
    current = prompt
    last: StructuredOutputError | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            result = await provider.structured(current, schema, system=system, purpose=purpose)
        except StructuredOutputError as e:
            last = e
            if e.usage is not None:
                usages.append(e.usage)
                if on_usage:
                    await on_usage(e.usage)
            logger.warning("structured attempt %d/%d failed: %s", attempt, max_attempts, e)
            current = prompt + RETRY_INSTRUCTION.format(error=e, text=e.text[:2000])
            continue
        if on_usage:
            await on_usage(result.usage)
        result.attempts = attempt
        return result
    assert last is not None
    raise StructuredFailure(max_attempts, last, usages)


def schema_summary(schema: type[BaseModel]) -> str:
    """A compact description of the schema for use in prompts (field: type, description)."""
    lines = []
    for name, field in schema.model_fields.items():
        desc = f" — {field.description}" if field.description else ""
        lines.append(f"- {name}: {field.annotation}{desc}")
    return "\n".join(lines)
