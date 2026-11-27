"""Stage 2: one protocol, two providers, cost that is computed."""

from <project>.models.claude import ClaudeProvider
from <project>.models.ollama import OllamaProvider
from <project>.models.pricing import PRICES, cost
from <project>.models.provider import Provider, Usage


def test_both_implementations_satisfy_the_protocol():
    assert isinstance(ClaudeProvider(model="claude-opus-5-5", api_key="test"), Provider)
    assert isinstance(OllamaProvider(model="llama3.2:3b"), Provider)


def test_a_priced_model_costs_what_the_table_says():
    assert PRICES, "fill PRICES from the vendor's price page"
    model, (per_in, per_out) = next(iter(PRICES.items()))
    assert cost(model, 1_000_000, 1_000_000) == per_in + per_out


def test_an_unpriced_model_costs_zero_rather_than_a_guess():
    assert cost("no-such-model", 1000, 1000) == 0.0


def test_usage_adds_up():
    usage = Usage(
        provider="x", model="m", input_tokens=10, output_tokens=5, latency_ms=1, cost_usd=0
    )
    assert usage.total_tokens == 15
