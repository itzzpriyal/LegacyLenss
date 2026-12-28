import logging
import os
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from sqlalchemy import text

from app.config import settings
from app.database import Base, engine
from app.routers import ai, analysis, auth, debt, export, github, graph, projects, roadmap, security
from app.services.observability import (
    ObservabilityMiddleware,
    configure_logging,
    correlation_id_ctx,
    metrics_response,
    setup_opentelemetry,
)

configure_logging()
os.makedirs(settings.WORKSPACE_DIR, exist_ok=True)

limiter = Limiter(key_func=get_remote_address, default_limits=[settings.RATE_LIMIT_DEFAULT])

app = FastAPI(
    title="LegacyLens Software Intelligence API",
    description="Production-grade AI-powered Software Intelligence & Code Modernization Platform",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(ObservabilityMiddleware)

# Restricted CORS in production; configured origins in dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list if settings.ENV == "production" else ["*"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

setup_opentelemetry(app)

# Mount routers
app.include_router(auth.router, prefix="/api/auth", tags=["Auth"])
app.include_router(projects.router, prefix="/api/projects", tags=["Projects"])
app.include_router(analysis.router, prefix="/api/projects", tags=["Analysis"])
app.include_router(graph.router, prefix="/api/projects", tags=["Graph"])
app.include_router(debt.router, prefix="/api/projects", tags=["Debt"])
app.include_router(security.router, prefix="/api/projects", tags=["Security"])
app.include_router(roadmap.router, prefix="/api/projects", tags=["Roadmap"])
app.include_router(ai.router, prefix="/api/projects", tags=["AI"])
app.include_router(export.router, prefix="/api/projects", tags=["Export"])
app.include_router(github.router, prefix="/api/github", tags=["GitHub"])


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.detail,
            "error": {"code": exc.status_code, "message": exc.detail},
            "correlation_id": correlation_id_ctx.get("-"),
        },
    )


@app.on_event("startup")
async def startup():
    """Create all DB tables and apply lightweight column migrations for existing DBs."""
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()


def _ensure_sqlite_columns():
    if engine.dialect.name != "sqlite":
        return
    migrations = {
        "users": [("role", "VARCHAR DEFAULT 'member' NOT NULL")],
        "projects": [
            ("user_id", "VARCHAR REFERENCES users(id)"),
            ("branch", "VARCHAR"),
            ("commit_sha", "VARCHAR"),
            ("base_project_id", "VARCHAR"),
            ("progress_pct", "INTEGER DEFAULT 0"),
            ("progress_stage", "VARCHAR DEFAULT 'pending'"),
            ("cancelled", "BOOLEAN DEFAULT 0"),
            ("quality_gate_passed", "BOOLEAN"),
            ("quality_gate_report", "JSON"),
        ],
        "source_files": [
            ("file_hash", "VARCHAR"),
            ("cognitive_complexity", "FLOAT DEFAULT 0.0"),
            ("cohesion_score", "FLOAT DEFAULT 1.0"),
            ("coupling_afferent", "INTEGER DEFAULT 0"),
            ("coupling_efferent", "INTEGER DEFAULT 0"),
            ("unused_imports_count", "INTEGER DEFAULT 0"),
            ("dead_code_count", "INTEGER DEFAULT 0"),
        ],
        "security_findings": [
            ("cwe_id", "VARCHAR"),
            ("rule_id", "VARCHAR"),
        ],
    }
    try:
        with engine.connect() as conn:
            for table, cols in migrations.items():
                existing = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})"))}
                for col_name, col_def in cols:
                    if col_name not in existing:
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))
            conn.commit()
    except Exception as e:
        logging.error(f"SQLite auto-migration warning: {e}")


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "2.0.0"}


@app.get("/api/ready")
def readiness():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ready", "database": "connected"}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database not ready: {e}")


@app.get("/api/metrics")
def prometheus_metrics():
    return metrics_response()


@app.get("/")
def root():
    return {"message": "LegacyLens Software Intelligence API — visit /api/docs"}
