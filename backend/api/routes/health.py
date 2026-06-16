"""Health check endpoint."""
from fastapi import APIRouter
from backend.db.connection import check_connection

router = APIRouter()


@router.get("/health")
async def health():
    db_ok = await check_connection()

    # Include LLM cache stats for monitoring
    try:
        from backend.utils.llm_cache import llm_cache
        cache_stats = llm_cache.stats
    except Exception:
        cache_stats = {"status": "unavailable"}

    return {
        "status": "healthy" if db_ok else "degraded",
        "database": "connected" if db_ok else "unreachable",
        "service": "Insurance Analytics Copilot",
        "version": "1.0.0",
        "llm_cache": cache_stats,
    }
