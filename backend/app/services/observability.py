"""
Observability — Structured JSON logging with correlation IDs, Prometheus metrics,
and OpenTelemetry tracing setup.
"""
import contextvars
import json
import logging
import time
from typing import Optional

from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings

correlation_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="-")

# ── Prometheus Metrics ────────────────────────────────────────────────────────

HTTP_REQUESTS_TOTAL = Counter(
    "legacylens_http_requests_total",
    "Total HTTP requests",
    ["method", "path", "status"],
)
HTTP_REQUEST_LATENCY = Histogram(
    "legacylens_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
)
ANALYSIS_DURATION_SECONDS = Histogram(
    "legacylens_analysis_duration_seconds",
    "Repository analysis duration in seconds",
    ["status"],
)
CACHE_HITS_TOTAL = Counter("legacylens_cache_hits_total", "Cache hits")
CACHE_MISSES_TOTAL = Counter("legacylens_cache_misses_total", "Cache misses")
ACTIVE_ANALYSIS_JOBS = Gauge("legacylens_active_analysis_jobs", "Currently running analysis jobs")


class JSONLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "correlation_id": correlation_id_ctx.get("-"),
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging() -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(JSONLogFormatter())
    root.handlers = [handler]


class ObservabilityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        import uuid

        cid = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())[:12]
        token = correlation_id_ctx.set(cid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            elapsed = time.perf_counter() - start
            path = request.url.path
            if not path.startswith("/api/metrics"):
                HTTP_REQUESTS_TOTAL.labels(request.method, path, str(response.status_code)).inc()
                HTTP_REQUEST_LATENCY.labels(request.method, path).observe(elapsed)
            response.headers["X-Correlation-ID"] = cid
            return response
        finally:
            correlation_id_ctx.reset(token)


def setup_opentelemetry(app: FastAPI) -> None:
    if not settings.OTEL_ENABLED:
        return
    try:
        from opentelemetry import trace
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider

        resource = Resource.create({"service.name": settings.SERVICE_NAME})
        provider = TracerProvider(resource=resource)
        trace.set_tracer_provider(provider)
        FastAPIInstrumentor.instrument_app(app)
    except Exception:
        pass


def metrics_response() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
