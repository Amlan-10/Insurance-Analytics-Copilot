"""
FAISS Vector Store Wrapper.

Provides a simple interface for:
  - Building an index from (id, text) pairs
  - Persisting to / loading from disk
  - Similarity search with top-k results
"""
import os
import pickle
from dataclasses import dataclass
from typing import Any

import numpy as np

from backend.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class SearchResult:
    id: str
    text: str
    score: float
    metadata: dict[str, Any]


class VectorStore:
    """
    Thin wrapper around FAISS with pluggable embeddings.
    Supports Gemini (default) and OpenAI embedding providers.

    Persists two files:
      <path>.faiss  — the FAISS index
      <path>.meta   — pickled list of (id, text, metadata) for each vector
    """

    def __init__(self, index_path: str, embedding_model: str = "models/text-embedding-004"):
        self.index_path = index_path
        self.embedding_model = embedding_model
        self._index = None
        self._meta: list[dict[str, Any]] = []
        self._client = None  # lazy-loaded

    # ── Private helpers ─────────────────────────────────────────────

    def _get_client(self):
        """Lazy-load the embedding client based on configured provider."""
        if self._client is None:
            from backend.utils.config import get_settings
            settings = get_settings()
            if settings.llm_provider == "gemini":
                import google.generativeai as genai
                genai.configure(api_key=settings.gemini_api_key)
                self._client = genai
            else:
                from openai import OpenAI
                self._client = OpenAI(api_key=settings.openai_api_key)
        return self._client

    def _embed(self, texts: list[str]) -> np.ndarray:
        """
        Embed texts using Gemini or OpenAI depending on provider.
        Returns a float32 numpy matrix of shape (len(texts), embedding_dim).
        """
        from backend.utils.config import get_settings
        settings = get_settings()

        if settings.llm_provider == "gemini":
            import google.generativeai as genai
            import time
            genai.configure(api_key=settings.gemini_api_key)
            vectors = []
            for text in texts:
                # Rate limit embedding calls to avoid 429
                try:
                    from backend.utils.llm_cache import rate_limiter
                    import asyncio
                    try:
                        loop = asyncio.get_running_loop()
                    except RuntimeError:
                        loop = None
                    if loop and loop.is_running():
                        # We're in an async context but called synchronously —
                        # use a simple time-based throttle instead
                        time.sleep(0.5)
                    else:
                        asyncio.run(rate_limiter.acquire())
                except Exception:
                    time.sleep(0.5)  # Fallback throttle

                for attempt in range(3):
                    try:
                        result = genai.embed_content(
                            model=settings.embedding_model,
                            content=text,
                            task_type="retrieval_document",
                        )
                        vectors.append(result["embedding"])
                        break
                    except Exception as exc:
                        exc_str = str(exc)
                        if ("429" in exc_str or "quota" in exc_str.lower()) and attempt < 2:
                            import re
                            delay_match = re.search(r"retry in ([\d.]+)s", exc_str, re.IGNORECASE)
                            wait = float(delay_match.group(1)) + 2.0 if delay_match else 50.0
                            logger.warning(
                                "Gemini 429 on embedding, retrying",
                                wait_seconds=f"{wait:.1f}",
                                attempt=attempt + 1,
                            )
                            time.sleep(wait)
                        else:
                            raise
            return np.array(vectors, dtype="float32")

        else:
            # OpenAI / NVIDIA NIM (OpenAI-compatible)
            client = self._get_client()
            response = client.embeddings.create(
                model=self.embedding_model,
                input=texts,
            )
            vectors = [item.embedding for item in response.data]
            return np.array(vectors, dtype="float32")

    # ── Public API ──────────────────────────────────────────────────

    def build(
        self,
        documents: list[tuple[str, str]],
        metadata: list[dict[str, Any]] | None = None,
    ) -> None:
        """
        Build the FAISS index from a list of (id, text) documents.
        Optionally attach arbitrary metadata dicts.
        """
        import faiss

        if not documents:
            raise ValueError("Cannot build index from empty document list")

        ids   = [d[0] for d in documents]
        texts = [d[1] for d in documents]
        meta  = metadata or [{} for _ in documents]

        logger.info("Building FAISS index", n_docs=len(texts))
        vectors = self._embed(texts)

        dimension = vectors.shape[1]
        index = faiss.IndexFlatIP(dimension)  # inner-product (cosine after L2 normalisation)
        faiss.normalize_L2(vectors)
        index.add(vectors)

        self._index = index
        self._meta = [
            {"id": id_, "text": text, **m}
            for id_, text, m in zip(ids, texts, meta)
        ]

        self.save()
        logger.info("FAISS index built and saved", path=self.index_path, dimension=dimension)

    def save(self) -> None:
        """Persist index and metadata to disk."""
        import faiss
        os.makedirs(os.path.dirname(self.index_path) or ".", exist_ok=True)
        faiss.write_index(self._index, self.index_path + ".faiss")
        with open(self.index_path + ".meta", "wb") as f:
            pickle.dump(self._meta, f)

    def load(self) -> bool:
        """Load index from disk. Returns True if successful, False if files not found."""
        import faiss
        faiss_file = self.index_path + ".faiss"
        meta_file  = self.index_path + ".meta"

        if not os.path.exists(faiss_file) or not os.path.exists(meta_file):
            logger.warning("FAISS index files not found", path=self.index_path)
            return False

        self._index = faiss.read_index(faiss_file)
        with open(meta_file, "rb") as f:
            self._meta = pickle.load(f)

        logger.info("FAISS index loaded", n_docs=len(self._meta), path=self.index_path)
        return True

    def search(self, query: str, top_k: int = 5) -> list[SearchResult]:
        """Find the top-k most similar documents to the query string."""
        import faiss

        if self._index is None:
            raise RuntimeError("Index not loaded. Call load() or build() first.")

        try:
            query_vec = self._embed([query])
        except Exception as exc:
            exc_str = str(exc)
            if "429" in exc_str or "quota" in exc_str.lower():
                logger.warning("Embedding rate-limited during search, returning empty", error=exc_str[:100])
                return []
            raise

        faiss.normalize_L2(query_vec)

        scores, indices = self._index.search(query_vec, top_k)

        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx == -1:
                continue
            meta = self._meta[idx]
            results.append(
                SearchResult(
                    id=meta["id"],
                    text=meta["text"],
                    score=float(score),
                    metadata={k: v for k, v in meta.items() if k not in ("id", "text")},
                )
            )
        return results