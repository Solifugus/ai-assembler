"""Prices per million tokens and the cost of one call.

Stage 2 (lesson 2, §2). One table, one function. Cost is computed from the provider's
reported token counts, never estimated from characters. A model missing from the table
costs zero and is logged once, so an unpriced model is visible rather than silently
free or silently wrong. Local models cost zero per token; what they cost is the machine.

To write: fill PRICES from the vendor's current price page (input, output per million
tokens, in USD) and implement `cost`.
"""

# model -> (USD per million input tokens, USD per million output tokens)
PRICES: dict[str, tuple[float, float]] = {}


def cost(model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int = 0) -> float:
    """USD for one call. Cache reads are priced lower than input on the Claude API."""
    raise NotImplementedError("stage 2: look the model up in PRICES; unknown models cost 0")
