"""Structured output with bounded validation retry.

Stage 2, task "Force structured output into a Pydantic schema" (lesson 2, §6). A
provider's `structured()` makes one attempt with constrained decoding and validates.
This wrapper retries a bounded number of times, feeding the validation error and the
previous answer back to the model so it can correct itself, and records the usage of
every attempt because failed attempts cost money too. The alternative, parsing model
text with regular expressions, fails silently; validation fails loudly and the retry
fixes most cases.

To write: `structured()` loops `max_attempts` times over `provider.structured`,
catching StructuredOutputError, appending RETRY_INSTRUCTION with the error and the text
to the prompt, collecting usages, and raising StructuredFailure when attempts run out.
`attempts` on the result says how many it took.
"""

from <project>.models.provider import Provider, Structured, StructuredOutputError, T, Usage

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
) -> Structured[T]:
    """The first valid result within `max_attempts`, or StructuredFailure with every usage."""
    raise NotImplementedError("stage 2: bounded retry that feeds the error back")
