"""
Schema RAG — Embedding-based table/column retrieval.

Instead of sending 200+ tables to the LLM, this module:
  1. Embeds every table's description at index-build time
  2. At query time, finds the top-K most relevant tables
  3. Returns only those table schemas to the SQL generator

This dramatically reduces token usage and improves accuracy.
"""
import argparse
import asyncio

from backend.db.schema_loader import get_all_tables_text, load_schema
from backend.rag.vector_store import VectorStore, SearchResult
from backend.utils.config import get_settings
from backend.utils.logger import get_logger

logger = get_logger(__name__)

_schema_store: VectorStore | None = None


def get_schema_store() -> VectorStore:
    """Return the shared schema vector store (lazy-loaded)."""
    global _schema_store
    if _schema_store is None:
        settings = get_settings()
        _schema_store = VectorStore(
            index_path=settings.schema_index_path,
            embedding_model=settings.embedding_model,
        )
        loaded = _schema_store.load()
        if not loaded:
            logger.warning(
                "Schema FAISS index not found. "
                "Run: python -m backend.rag.schema_rag --build"
            )
    return _schema_store


async def build_schema_index() -> None:
    """
    Build (or rebuild) the schema FAISS index.
    Run once after schema changes.
    """
    logger.info("Building schema RAG index...")
    schema = await load_schema(refresh=True)
    documents = get_all_tables_text(schema)

    # Attach metadata (table name, type, comment) for display
    metadata = [
        {
            "table_name": name,
            "table_type": info.table_type,
            "comment": info.comment,
        }
        for name, info in schema.items()
    ]

    store = VectorStore(
        index_path=get_settings().schema_index_path,
        embedding_model=get_settings().embedding_model,
    )
    store.build(documents, metadata)
    logger.info("Schema index built", tables=len(documents))


def retrieve_relevant_tables(query: str, top_k: int | None = None) -> list[str]:
    """
    Given a natural-language query, return the names of the most
    relevant tables. Falls back to a curated default set if index
    is unavailable.
    """
    settings = get_settings()
    k = top_k or settings.top_k_tables

    try:
        store = get_schema_store()
        results: list[SearchResult] = store.search(query, top_k=k)
        table_names = [r.id for r in results]
        logger.info("Schema RAG retrieved tables", tables=table_names, query=query[:60])
        return table_names
    except Exception as exc:
        logger.error("Schema RAG failed, using fallback", error=str(exc))
        # Safe fallback — the most commonly needed tables
        return ["policy", "policy_premium", "customer", "product", "claim"]


# ── CLI entry point ─────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Schema RAG index management")
    parser.add_argument("--build", action="store_true", help="Build the schema FAISS index")
    parser.add_argument("--search", type=str, help="Test a search query")
    args = parser.parse_args()

    if args.build:
        asyncio.run(build_schema_index())
    elif args.search:
        tables = retrieve_relevant_tables(args.search)
        print(f"Relevant tables for '{args.search}':")
        for t in tables:
            print(f"  - {t}")
