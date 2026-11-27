"""Usage ledger: every model call's tokens, latency and cost, in one place.

In-memory for now; it moves to Postgres with iteration 2 behind the same interface.
Cost governance (stage 5) starts with being able to see cost at all.
"""

from collections.abc import Awaitable, Callable

from pydantic import BaseModel

from assembler.models.provider import Usage


class UsageTotals(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms_total: float = 0.0

    @property
    def latency_ms_mean(self) -> float:
        return self.latency_ms_total / self.calls if self.calls else 0.0


class UsageReport(BaseModel):
    totals: UsageTotals
    by_model: dict[str, UsageTotals]
    recent: list[Usage]


class UsageLedger:
    def __init__(self, on_record: Callable[[Usage], Awaitable[None]] | None = None) -> None:
        self._records: list[Usage] = []
        self._on_record = on_record

    async def record(self, usage: Usage) -> None:
        self._records.append(usage)
        if self._on_record:
            await self._on_record(usage)

    @property
    def count(self) -> int:
        return len(self._records)

    def records(self, since: int = 0) -> list[Usage]:
        """Every usage recorded from index `since` on; the evaluation suite costs a run this way."""
        return list(self._records[since:])

    @staticmethod
    def _add(totals: UsageTotals, u: Usage) -> None:
        totals.calls += 1
        totals.input_tokens += u.input_tokens
        totals.output_tokens += u.output_tokens
        totals.cache_read_tokens += u.cache_read_tokens
        totals.cache_write_tokens += u.cache_write_tokens
        totals.cost_usd += u.cost_usd
        totals.latency_ms_total += u.latency_ms

    def report(self, recent: int = 20) -> UsageReport:
        totals = UsageTotals()
        by_model: dict[str, UsageTotals] = {}
        for u in self._records:
            self._add(totals, u)
            self._add(by_model.setdefault(f"{u.provider}/{u.model}", UsageTotals()), u)
        return UsageReport(totals=totals, by_model=by_model, recent=self._records[-recent:])
