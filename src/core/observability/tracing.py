from urllib.parse import urlparse

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)

from src.core.config import get_settings
from src.core.observability.logging import get_logger

logger = get_logger(__name__)


def _should_disable_otlp(endpoint: str) -> bool:
    parsed = urlparse(endpoint)
    return parsed.hostname in {"localhost", "127.0.0.1"}


def setup_tracing() -> None:
    """Configure OpenTelemetry distributed tracing."""
    settings = get_settings()

    resource = Resource.create({"service.name": settings.otel_service_name})
    provider = TracerProvider(resource=resource)

    if settings.env == "development":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif not settings.otel_exporter_otlp_endpoint:
        logger.info("otel_exporter_disabled")
    elif _should_disable_otlp(settings.otel_exporter_otlp_endpoint):
        logger.info(
            "otel_exporter_disabled_localhost_endpoint",
            endpoint=settings.otel_exporter_otlp_endpoint,
        )
    else:
        # Production: use OTLP exporter
        try:
            otlp_exporter = OTLPSpanExporter(
                endpoint=settings.otel_exporter_otlp_endpoint,
            )
            provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
            logger.info(
                "otel_otlp_exporter_configured",
                endpoint=settings.otel_exporter_otlp_endpoint,
            )
        except Exception as e:
            logger.warning("otel_otlp_exporter_failed_falling_back_to_console", error=str(e))
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    trace.set_tracer_provider(provider)


def get_tracer(name: str) -> trace.Tracer:
    return trace.get_tracer(name)
