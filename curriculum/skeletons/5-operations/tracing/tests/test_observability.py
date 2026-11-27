"""Stage 5: spans nest, carry attributes and record errors."""

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from <project>.observability import Telemetry


def test_spans_nest_and_carry_attributes():
    exporter = InMemorySpanExporter()
    telemetry = Telemetry(exporter)
    with telemetry.span("request", purpose="test"):
        with telemetry.span("model.call", model="m"):
            pass
    telemetry.close()
    spans = {s.name: s for s in exporter.get_finished_spans()}
    assert set(spans) == {"request", "model.call"}
    assert spans["model.call"].parent.span_id == spans["request"].context.span_id
    assert spans["request"].attributes["purpose"] == "test"


def test_an_exception_marks_the_span_and_propagates():
    exporter = InMemorySpanExporter()
    telemetry = Telemetry(exporter)
    with pytest.raises(ValueError), telemetry.span("boom"):
        raise ValueError("no")
    telemetry.close()
    (span,) = exporter.get_finished_spans()
    assert span.status.status_code.name == "ERROR"
    assert any(e.name == "exception" for e in span.events)
