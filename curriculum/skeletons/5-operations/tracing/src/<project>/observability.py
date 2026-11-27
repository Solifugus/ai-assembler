"""Traces: one tracer, spans for retrieval, rerank, generation and tokens per span.

Stage 5, task "End-to-end traces" (lesson 5, §6). A trace breaks one request into the
things it waited for, which logs cannot: the cache check, the two retrieval passes, the
reranker, each model call with its token counts and cost. OpenTelemetry is the
vendor-neutral standard, so the instrumentation is written once and the destination is
configuration: an in-process store for the app and the tests, OTLP to Jaeger or
Langfuse when an endpoint is set.

To write: `Telemetry` owns a TracerProvider (its own, not the global one, so tests can
build many); `span()` is a context manager that opens a child of the current span,
records an exception and marks the status on error; `set_usage_attributes` puts the
GenAI semantic-convention attributes (gen_ai.request.model, gen_ai.usage.input_tokens,
gen_ai.usage.output_tokens) and your cost on a model span. Open spans in the layers
that see every call (the service, the retriever, the provider wrapper), never in the
prompt code.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.trace.export import SpanExporter


class Telemetry:
    def __init__(self, exporter: SpanExporter, *, otlp_endpoint: str | None = None) -> None:
        self.exporter = exporter
        self.otlp_endpoint = otlp_endpoint
        raise NotImplementedError("stage 5: a TracerProvider with the exporter attached")

    @contextmanager
    def span(self, name: str, **attributes: Any) -> Iterator[trace.Span]:
        """A span that is current for the block; an exception marks it and propagates."""
        raise NotImplementedError("stage 5")
        yield

    def close(self) -> None:
        raise NotImplementedError("stage 5: shut the provider down once")


def set_usage_attributes(span: trace.Span, usage) -> None:
    """Model, token counts and cost on a model span, under the GenAI semantic conventions."""
    raise NotImplementedError("stage 5")
