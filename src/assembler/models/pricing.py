"""Price per million tokens, per model. Local models cost nothing per token.

Prices are Anthropic first-party API list prices as of 2026-10-06. Update this table
when prices change; the usage ledger multiplies through it so cost is always visible.
"""

from pydantic import BaseModel


class Price(BaseModel):
    input_per_mtok: float
    output_per_mtok: float
    cache_read_per_mtok: float
    cache_write_per_mtok: float


FREE = Price(input_per_mtok=0, output_per_mtok=0, cache_read_per_mtok=0, cache_write_per_mtok=0)

CLAUDE_PRICES: dict[str, Price] = {
    "claude-fable-5-1": Price(
        input_per_mtok=10, output_per_mtok=50, cache_read_per_mtok=0.25, cache_write_per_mtok=12.5
    ),
    "claude-opus-5-5": Price(
        input_per_mtok=4, output_per_mtok=20, cache_read_per_mtok=0.20, cache_write_per_mtok=5
    ),
    "claude-opus-5": Price(
        input_per_mtok=5, output_per_mtok=25, cache_read_per_mtok=0.50, cache_write_per_mtok=6.25
    ),
    "claude-sonnet-5-5": Price(
        input_per_mtok=2, output_per_mtok=10, cache_read_per_mtok=0.20, cache_write_per_mtok=2.5
    ),
    "claude-sonnet-5": Price(
        input_per_mtok=2, output_per_mtok=10, cache_read_per_mtok=0.20, cache_write_per_mtok=2.5
    ),
    "claude-haiku-5-5": Price(
        input_per_mtok=0.10,
        output_per_mtok=0.50,
        cache_read_per_mtok=0.01,
        cache_write_per_mtok=0.125,
    ),
}


def price_for(model: str) -> Price | None:
    """Known price for a Claude model id; None when unknown so the caller can decide."""
    return CLAUDE_PRICES.get(model)


def cost_usd(
    price: Price,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    return (
        input_tokens * price.input_per_mtok
        + output_tokens * price.output_per_mtok
        + cache_read_tokens * price.cache_read_per_mtok
        + cache_write_tokens * price.cache_write_per_mtok
    ) / 1_000_000
