"""Logging plus optional OpenTelemetry tracing.

Tracing turns on when OTEL_EXPORTER_OTLP_ENDPOINT is set and the `otel` extra
is installed. Any OTLP backend works (Dynatrace, Jaeger, Honeycomb, ...).
"""

from __future__ import annotations

import logging
import os


def setup_logging_and_tracing() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        logging.getLogger(__name__).warning("Install the 'otel' extra to export traces.")
        return
    provider = TracerProvider(resource=Resource.create({"service.name": "salesdesk-agent"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
