"""
Glossary RAG — Business term retrieval for insurance domain knowledge.

Stores insurance-specific terms (Premium Leakage, Loss Ratio, etc.)
in a FAISS index. At query time, retrieves relevant definitions and
SQL hints to include in the LLM prompt.

This is the DIFFERENTIATOR — generic LLMs don't know these terms.
"""
import argparse
import json
import os
from pathlib import Path

from backend.rag.vector_store import VectorStore, SearchResult
from backend.utils.config import get_settings
from backend.utils.logger import get_logger

logger = get_logger(__name__)

GLOSSARY_PATH = Path(__file__).parent.parent.parent / "data" / "glossary.json"

_glossary_store: VectorStore | None = None


def get_glossary_store() -> VectorStore:
    """Return the shared glossary vector store (lazy-loaded)."""
    global _glossary_store
    if _glossary_store is None:
        settings = get_settings()
        _glossary_store = VectorStore(
            index_path=settings.glossary_index_path,
            embedding_model=settings.embedding_model,
        )
        loaded = _glossary_store.load()
        if not loaded:
            # Try to build from glossary.json if FAISS index missing
            logger.warning(
                "Glossary FAISS index not found. "
                "Run: python -m backend.rag.glossary_rag --build"
            )
    return _glossary_store


def build_glossary_index() -> None:
    """Build (or rebuild) the glossary FAISS index from glossary.json."""
    logger.info("Building glossary RAG index...")

    if not GLOSSARY_PATH.exists():
        raise FileNotFoundError(f"Glossary file not found: {GLOSSARY_PATH}")

    with open(GLOSSARY_PATH) as f:
        glossary = json.load(f)

    documents: list[tuple[str, str]] = []
    metadata: list[dict] = []

    for entry in glossary["terms"]:
        term = entry["term"]
        aliases = ", ".join(entry.get("aliases", []))
        definition = entry["definition"]
        sql_hint = entry.get("sql_hint", "")
        formula = entry.get("formula", "")

        # Rich text for embedding — includes term, aliases, definition, formula
        text = (
            f"Term: {term}\n"
            f"Aliases: {aliases}\n"
            f"Definition: {definition}\n"
        )
        if formula:
            text += f"Formula: {formula}\n"
        if sql_hint:
            text += f"SQL hint: {sql_hint}\n"

        documents.append((term, text))
        metadata.append({
            "term": term,
            "aliases": aliases,
            "definition": definition,
            "sql_hint": sql_hint,
            "formula": formula,
            "related_tables": entry.get("related_tables", []),
        })

    store = VectorStore(
        index_path=get_settings().glossary_index_path,
        embedding_model=get_settings().embedding_model,
    )
    store.build(documents, metadata)
    logger.info("Glossary index built", terms=len(documents))


def retrieve_business_context(query: str, top_k: int | None = None) -> str:
    """
    Given a natural-language query, return a formatted string of
    relevant business term definitions + SQL hints for LLM injection.
    """
    settings = get_settings()
    k = top_k or settings.top_k_glossary

    try:
        store = get_glossary_store()
        results: list[SearchResult] = store.search(query, top_k=k)

        if not results:
            return ""

        context_lines = ["Business Term Definitions:"]
        for r in results:
            meta = r.metadata
            context_lines.append(f"\n• {r.id}: {meta.get('definition', '')}")
            if meta.get("formula"):
                context_lines.append(f"  Formula: {meta['formula']}")
            if meta.get("sql_hint"):
                context_lines.append(f"  SQL hint: {meta['sql_hint']}")
            if meta.get("related_tables"):
                context_lines.append(
                    f"  Related tables: {', '.join(meta['related_tables'])}"
                )

        context = "\n".join(context_lines)
        logger.info("Glossary RAG retrieved", terms=[r.id for r in results])
        return context

    except Exception as exc:
        logger.error("Glossary RAG failed", error=str(exc))
        return ""


# ── CLI entry point ─────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Glossary RAG index management")
    parser.add_argument("--build", action="store_true", help="Build the glossary FAISS index")
    parser.add_argument("--search", type=str, help="Test a search query")
    args = parser.parse_args()

    if args.build:
        build_glossary_index()
    elif args.search:
        context = retrieve_business_context(args.search)
        print(context)
