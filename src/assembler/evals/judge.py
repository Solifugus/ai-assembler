"""The LLM judge: two pointwise scores with a reason, through `structured()`.

Faithfulness asks whether every claim in the answer is supported by the passages the
tutor read; correctness asks whether the answer says what the reference says. Integer
scores from 0 to 3 are what a small local model returns reliably and what a threshold
can be set on; pairwise comparison and free-text grades are harder to calibrate. The
judge is a Provider call like any other, tagged `eval.judge`, so it is costed, traced
and runs on the fake provider in tests. Its verdicts are checked against the operator's
labels by `calibration.py`. See docs/design.md §5.1.
"""

from pydantic import BaseModel, Field

from assembler.models.ledger import UsageLedger
from assembler.models.provider import Provider
from assembler.models.structured import structured

PASSAGE_CHARS = 1500
MAX_SCORE = 3


class Verdict(BaseModel):
    faithfulness: int = Field(
        ge=0,
        le=MAX_SCORE,
        description="3: every claim is supported by the passages; 2: minor unsupported detail; "
        "1: a central claim is unsupported; 0: contradicts the passages or ignores them",
    )
    correctness: int = Field(
        ge=0,
        le=MAX_SCORE,
        description="3: says what the reference says; 2: right but incomplete; "
        "1: partly wrong or misses the point; 0: wrong",
    )
    reason: str = Field(description="One sentence naming the decisive claim")


SYSTEM = """You are a strict evaluator of answers written by a tutor for a software engineer. \
You score one answer on two scales, each an integer from 0 to 3, and you explain the decisive \
reason in one sentence. Score only what is written: do not reward length, confidence or \
style. Faithfulness is judged against the passages only; a true statement that the passages \
do not support is still unsupported. Correctness is judged against the reference answer; the \
answer may use different words and may add correct detail, but it must not omit the \
reference's main point or contradict it."""

PROMPT = """## Question
{question}

## Passages the tutor read
{passages}

## Reference answer
{reference}

## The tutor's answer to score
{answer}
"""


class Judge:
    def __init__(self, provider: Provider, ledger: UsageLedger, max_attempts: int = 2) -> None:
        self.provider = provider
        self._ledger = ledger
        self._max_attempts = max_attempts

    async def judge(
        self, question: str, answer: str, passages: list[str], reference: str
    ) -> Verdict:
        shown = (
            "\n\n".join(f"[{i}] {p[:PASSAGE_CHARS]}" for i, p in enumerate(passages, start=1))
            or "(no passages were shown)"
        )
        result = await structured(
            self.provider,
            PROMPT.format(question=question, passages=shown, reference=reference, answer=answer),
            Verdict,
            system=SYSTEM,
            purpose="eval.judge",
            max_attempts=self._max_attempts,
            on_usage=self._ledger.record,
        )
        return result.value
