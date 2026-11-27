"""Traces: one OpenTelemetry tracer, an in-process span store, optional OTLP export.

The service opens a root span per operation; the retriever, the cache and the
resilient provider open children, and a model span carries tokens and cost as
attributes. Finished spans land in a ring buffer that `/api/traces` and the PWA read,
so "why did that take nine seconds" is answered with nothing else running; the same
spans go over OTLP to Jaeger or Langfuse when an endpoint is configured. Each
`Telemetry` owns its own `TracerProvider` rather than the process-global one so that
tests can build many services in one process. See docs/design.md §5.1 and §7.
"""

import threading
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import StatusCode
from pydantic import BaseModel, Field

from assembler import __version__, log

logger = log.get(__name__)


class Span(BaseModel):
    id: str
    parent: str | None
    name: str
    start: datetime
    duration_ms: float
    attributes: dict[str, Any] = Field(default_factory=dict)
    status: str = "ok"
    error: str | None = None
    children: list["Span"] = Field(default_factory=list)


class Trace(BaseModel):
    id: str
    name: str
    start: datetime
    duration_ms: float
    spans: int
    root: Span


def _ns(ns: int) -> datetime:
    return datetime.fromtimestamp(ns / 1e9, tz=UTC)


def _to_span(s: ReadableSpan) -> Span:
    start = s.start_time or 0
    end = s.end_time or start
    error = None
    for event in s.events:
        if event.name == "exception":
            error = str(event.attributes.get("exception.message", "")) if event.attributes else ""
    return Span(
        id=format(s.context.span_id, "016x"),
        parent=format(s.parent.span_id, "016x") if s.parent else None,
        name=s.name,
        start=_ns(start),
        duration_ms=round((end - start) / 1e6, 2),
        attributes=dict(s.attributes or {}),
        status="error" if s.status.status_code == StatusCode.ERROR else "ok",
        error=error or (s.status.description if s.status.status_code == StatusCode.ERROR else None),
    )


class SpanStore(SpanExporter):
    """The last `size` traces, in process, assembled into trees on request."""

    def __init__(self, size: int = 200) -> None:
        self._size = size
        self._traces: OrderedDict[str, list[ReadableSpan]] = OrderedDict()
        self._lock = threading.Lock()

    def export(self, spans) -> SpanExportResult:  # type: ignore[override]
        with self._lock:
            for s in spans:
                trace_id = format(s.context.trace_id, "032x")
                self._traces.setdefault(trace_id, []).append(s)
                self._traces.move_to_end(trace_id)
            while len(self._traces) > self._size:
                self._traces.popitem(last=False)
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True

    def traces(self, limit: int = 20) -> list[Trace]:
        """Complete traces (a root span has ended), newest first."""
        with self._lock:
            groups = [(tid, list(spans)) for tid, spans in reversed(self._traces.items())]
        out: list[Trace] = []
        for tid, raw in groups:
            spans = {sp.id: sp for sp in (_to_span(s) for s in raw)}
            roots = [sp for sp in spans.values() if sp.parent is None]
            if not roots:
                continue  # the root span is still running
            for sp in spans.values():
                if sp.parent in spans:
                    spans[sp.parent].children.append(sp)
            for sp in spans.values():
                sp.children.sort(key=lambda c: c.start)
            root = min(roots, key=lambda r: r.start)
            out.append(
                Trace(
                    id=tid,
                    name=root.name,
                    start=root.start,
                    duration_ms=root.duration_ms,
                    spans=len(spans),
                    root=root,
                )
            )
            if len(out) >= limit:
                break
        return out


def _parse_headers(text: str | None) -> dict[str, str]:
    headers = {}
    for pair in (text or "").split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            headers[k.strip()] = v.strip()
    return headers


class Telemetry:
    """The process's tracer and where its spans go."""

    def __init__(
        self,
        *,
        store_size: int = 200,
        otlp_endpoint: str | None = None,
        otlp_headers: str | None = None,
        service_name: str = "ai-assembler",
    ) -> None:
        self.store = SpanStore(store_size)
        resource = Resource.create({"service.name": service_name, "service.version": __version__})
        self._provider = TracerProvider(resource=resource)
        self._provider.add_span_processor(SimpleSpanProcessor(self.store))
        self.exporting_to: str | None = None
        if otlp_endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            endpoint = otlp_endpoint.rstrip("/")
            if not endpoint.endswith("/v1/traces"):
                endpoint += "/v1/traces"
            exporter = OTLPSpanExporter(endpoint=endpoint, headers=_parse_headers(otlp_headers))
            self._provider.add_span_processor(BatchSpanProcessor(exporter))
            self.exporting_to = endpoint
            logger.info("exporting traces over OTLP to %s", endpoint)
        self.tracer = self._provider.get_tracer("assembler")
        self._closed = False

    @contextmanager
    def span(self, name: str, **attributes: Any) -> Iterator[trace.Span]:
        """A span that is current for the block; an exception marks it and propagates."""
        clean = {k: v for k, v in attributes.items() if v is not None}
        with self.tracer.start_as_current_span(
            name, attributes=clean, record_exception=True, set_status_on_exception=True
        ) as span:
            yield span

    def traces(self, limit: int = 20) -> list[Trace]:
        return self.store.traces(limit)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._provider.shutdown()


def set_usage_attributes(span: trace.Span, usage) -> None:
    """Token counts and cost on a model span, under the GenAI semantic conventions."""
    span.set_attributes(
        {
            "gen_ai.provider.name": usage.provider,
            "gen_ai.request.model": usage.model,
            "gen_ai.usage.input_tokens": usage.input_tokens,
            "gen_ai.usage.output_tokens": usage.output_tokens,
            "assembler.cache_read_tokens": usage.cache_read_tokens,
            "assembler.cost_usd": usage.cost_usd,
        }
    )
