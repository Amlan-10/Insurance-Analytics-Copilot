"""
LLM Response Cache & Rate Limiter.

Prevents Gemini 429 quota errors during demos by:
  1. Caching LLM responses in-memory (keyed by prompt hash)
  2. Persisting cache to disk so restarts don't lose pre-warmed data
  3. Rate-limiting outbound API calls with a token-bucket approach

Usage:
    from backend.utils.llm_cache import llm_cache, rate_limiter

    # Check cache first
    cached = llm_cache.get(system_prompt, user_message)
    if cached:
        return cached

    # Wait for rate limit clearance
    await rate_limiter.acquire()

    # Call API ...
    result = await call_api(...)

    # Store in cache
    llm_cache.put(system_prompt, user_message, result)
"""
import asyncio
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

from backend.utils.logger import get_logger

logger = get_logger(__name__)

# ── Cache ────────────────────────────────────────────────────────────

CACHE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data", "llm_cache")


class LLMResponseCache:
    """
    In-memory + disk-persisted cache for LLM responses.

    Cache keys are SHA-256 hashes of (system_prompt + user_message).
    This means identical questions with the same schema context
    will always hit cache — perfect for demo scenarios.
    """

    def __init__(self, cache_dir: str = CACHE_DIR, max_entries: int = 500):
        self._cache: dict[str, Any] = {}
        self._cache_dir = cache_dir
        self._max_entries = max_entries
        self._hits = 0
        self._misses = 0
        os.makedirs(self._cache_dir, exist_ok=True)
        self._load_disk_cache()

    def _make_key(self, system: str, user: str) -> str:
        """Create a deterministic cache key from the prompt pair."""
        combined = f"{system}|||{user}"
        return hashlib.sha256(combined.encode("utf-8")).hexdigest()

    def _load_disk_cache(self) -> None:
        """Load any previously persisted cache entries from disk."""
        index_file = os.path.join(self._cache_dir, "cache_index.json")
        if not os.path.exists(index_file):
            return
        try:
            with open(index_file, "r", encoding="utf-8") as f:
                index = json.load(f)
            for key, entry_file in index.items():
                entry_path = os.path.join(self._cache_dir, entry_file)
                if os.path.exists(entry_path):
                    with open(entry_path, "r", encoding="utf-8") as f:
                        self._cache[key] = json.load(f)
            logger.info("LLM cache loaded from disk", entries=len(self._cache))
        except Exception as exc:
            logger.warning("Failed to load LLM cache from disk", error=str(exc))

    def _persist_entry(self, key: str, value: Any) -> None:
        """Persist a single cache entry to disk."""
        try:
            entry_file = f"{key[:16]}.json"
            entry_path = os.path.join(self._cache_dir, entry_file)
            with open(entry_path, "w", encoding="utf-8") as f:
                json.dump(value, f, default=str)

            # Update index
            index_file = os.path.join(self._cache_dir, "cache_index.json")
            index = {}
            if os.path.exists(index_file):
                with open(index_file, "r", encoding="utf-8") as f:
                    index = json.load(f)
            index[key] = entry_file
            with open(index_file, "w", encoding="utf-8") as f:
                json.dump(index, f)
        except Exception as exc:
            logger.warning("Failed to persist cache entry", error=str(exc))

    def get(self, system: str, user: str) -> Any | None:
        """Retrieve a cached response, or None if not found."""
        key = self._make_key(system, user)
        result = self._cache.get(key)
        if result is not None:
            self._hits += 1
            logger.debug("LLM cache HIT", key=key[:12], hits=self._hits)
            return result
        self._misses += 1
        return None

    def put(self, system: str, user: str, value: Any) -> None:
        """Store a response in the cache (memory + disk)."""
        key = self._make_key(system, user)

        # Evict oldest entries if at capacity
        if len(self._cache) >= self._max_entries:
            oldest_key = next(iter(self._cache))
            del self._cache[oldest_key]

        self._cache[key] = value
        self._persist_entry(key, value)
        logger.debug("LLM cache STORE", key=key[:12], total=len(self._cache))

    def clear(self) -> None:
        """Clear all cached entries."""
        self._cache.clear()
        self._hits = 0
        self._misses = 0

    @property
    def stats(self) -> dict:
        total = self._hits + self._misses
        return {
            "entries": len(self._cache),
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": f"{self._hits / total * 100:.1f}%" if total > 0 else "N/A",
        }


# ── Rate Limiter ─────────────────────────────────────────────────────

class AsyncRateLimiter:
    """
    Token-bucket rate limiter for Gemini API calls.

    Instead of raising 429 errors, this limiter *sleeps* until
    a token is available — the user sees a brief delay instead
    of a crash.

    Default: 14 requests per minute (conservative for free-tier
    limit of 20 RPM with headroom for embeddings).
    """

    def __init__(self, max_requests: int = 14, window_seconds: float = 60.0):
        self._max_requests = max_requests
        self._window = window_seconds
        self._timestamps: list[float] = []
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until a request slot is available."""
        async with self._lock:
            now = time.monotonic()

            # Purge timestamps outside the window
            self._timestamps = [
                t for t in self._timestamps
                if now - t < self._window
            ]

            if len(self._timestamps) >= self._max_requests:
                # Calculate how long to wait
                oldest = self._timestamps[0]
                wait_time = self._window - (now - oldest) + 0.5  # 0.5s buffer
                logger.info(
                    "Rate limiter: throttling request",
                    wait_seconds=f"{wait_time:.1f}",
                    queued=len(self._timestamps),
                )
                await asyncio.sleep(wait_time)
                # Re-purge after sleeping
                now = time.monotonic()
                self._timestamps = [
                    t for t in self._timestamps
                    if now - t < self._window
                ]

            self._timestamps.append(time.monotonic())


# ── Singleton instances ──────────────────────────────────────────────

llm_cache = LLMResponseCache()
rate_limiter = AsyncRateLimiter()
