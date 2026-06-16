"""
FastAPI Application Entry Point.

Exposes the Insurance Analytics Copilot API with:
  - /query   — NL → SQL → Results → Insights
  - /schema  — Browse tables and columns
  - /health  — Service health check
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.routes import health, query, schema
from backend.db.connection import check_connection, dispose_engine
from backend.utils.config import get_settings
from backend.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown logic."""
    # ── Startup ──────────────────────────────────────────────────
    logger.info("Starting Insurance Analytics Copilot API...")

    db_ok = await check_connection()
    if db_ok:
        logger.info("Database connection verified")
    else:
        logger.warning(
            "Database not reachable at startup. "
            "Queries will fail until DB is available."
        )

    yield  # ← application runs here

    # ── Shutdown ─────────────────────────────────────────────────
    logger.info("Shutting down...")
    await dispose_engine()


# ── App instance ─────────────────────────────────────────────────────

app = FastAPI(
    title="Insurance Analytics Copilot",
    description=(
        "AI-powered analytics assistant for insurance data. "
        "Ask questions in plain English and get SQL, results, and insights."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# ── CORS ─────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins.split(","),
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# ── Routers ──────────────────────────────────────────────────────────

app.include_router(health.router, tags=["Health"])
app.include_router(query.router, prefix="/api/v1", tags=["Query"])
app.include_router(schema.router, prefix="/api/v1", tags=["Schema"])
