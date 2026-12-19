from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.api.routes import auth, ontology_router, pipeline_router, sar_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.metrics import LATENCY, REQUESTS
from app.db.session import get_engine, get_sessionmaker
from app.llm.clients import build_client
from app.ontology.actions import ActionValidationError
from app.ontology.registry import OntologyError, get_ontology
from app.services.sar_drafting import PROMPT_VERSION, SarDrafter

log = structlog.get_logger("api")


def build_drafter() -> SarDrafter:
    settings = get_settings()
    client = build_client(
        settings.llm_mode,
        model=settings.llm_model,
        effort=settings.llm_effort,
        max_tokens=settings.llm_max_tokens,
        fixtures_dir=settings.llm_fixtures_dir,
        prompt_version=PROMPT_VERSION,
    )
    return SarDrafter(client, settings.sar_draft_max_evidence)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, json_logs=settings.environment != "local")
    app.state.drafter = build_drafter()
    log.info(
        "startup",
        llm_mode=settings.llm_mode,
        prompt_version=PROMPT_VERSION,
        object_types=len(get_ontology().object_types),
    )
    yield
    await get_engine().dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="AML Investigations - Ontology API",
        version="1.0.0",
        description="Local emulator of the Foundry Ontology for the AML investigations project: objects, links, "
        "aggregations, Actions, Functions, and SAR narrative drafting.",
        lifespan=lifespan,
    )
    hits: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def observe(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        structlog.contextvars.bind_contextvars(request_id=request_id)
        # Sliding one-minute window per client for API calls. CORS preflights are not counted: a
        # refused preflight surfaces in the browser as an opaque network error, not a 429.
        if request.method != "OPTIONS" and request.url.path.startswith("/api/"):
            client = request.client.host if request.client else "unknown"
            now = time.monotonic()
            window = hits[client]
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= settings.rate_limit_per_minute:
                retry_after = max(1, int(60 - (now - window[0])) + 1)
                return JSONResponse(
                    {"errorCode": "RATE_LIMITED", "message": "Too many requests"},
                    status_code=429,
                    headers={"retry-after": str(retry_after)},
                )
            window.append(now)
            if len(hits) > 10_000:  # bound memory: forget idle clients
                for key in [k for k, w in hits.items() if not w or now - w[-1] > 60]:
                    del hits[key]
        started = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        template = getattr(route, "path", "unmatched")
        LATENCY.labels(request.method, template).observe(time.perf_counter() - started)
        REQUESTS.labels(request.method, template, response.status_code).inc()
        response.headers["x-request-id"] = request_id
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["x-frame-options"] = "DENY"
        response.headers["referrer-policy"] = "no-referrer"
        structlog.contextvars.clear_contextvars()
        return response

    # Added last so it is the outermost middleware: every response, including a 429, carries CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(ActionValidationError)
    async def action_invalid(_: Request, exc: ActionValidationError) -> JSONResponse:
        return JSONResponse(
            {"errorCode": "ACTION_VALIDATION_FAILED", "message": str(exc), "validation": exc.result.to_dict()},
            status_code=422,
        )

    @app.exception_handler(OntologyError)
    async def ontology_error(_: Request, exc: OntologyError) -> JSONResponse:
        code = 404 if "not found" in str(exc) or str(exc).startswith("Unknown") else 400
        return JSONResponse(
            {"errorCode": "INVALID_ARGUMENT" if code == 400 else "NOT_FOUND", "message": str(exc)}, status_code=code
        )

    @app.exception_handler(RequestValidationError)
    async def request_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {
                "errorCode": "INVALID_REQUEST",
                "message": "Request validation failed",
                "details": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()],
            },
            status_code=422,
        )

    @app.get("/health", tags=["ops"])
    async def health() -> JSONResponse:
        """Readiness: the API can reach Postgres. Liveness probes should use the TCP port instead."""
        try:
            async with get_sessionmaker()() as session:
                await session.execute(text("SELECT 1"))
        except (DBAPIError, OSError) as exc:
            log.warning("health_db_unreachable", error=type(exc).__name__)
            return JSONResponse({"status": "unavailable", "database": "unreachable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    @app.get("/metrics", tags=["ops"], include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    for router in (auth, ontology_router, sar_router, pipeline_router):
        app.include_router(router)

    if settings.otel_exporter_otlp_endpoint:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": "aml-investigations-api"}))
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint.rstrip("/") + "/v1/traces")
            )
        )
        trace.set_tracer_provider(provider)
        FastAPIInstrumentor.instrument_app(app)
    return app


app = create_app()
