"""
Schema Loader — reads PostgreSQL information_schema and caches
table/column metadata for use in SQL generation and RAG indexing.
"""
import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text

from backend.db.connection import get_connection
from backend.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class ColumnInfo:
    name: str
    data_type: str
    is_nullable: bool
    column_default: str | None
    comment: str | None = None


@dataclass
class TableInfo:
    schema_name: str
    table_name: str
    table_type: str       # TABLE or VIEW
    comment: str | None
    columns: list[ColumnInfo] = field(default_factory=list)
    row_count: int | None = None

    @property
    def full_name(self) -> str:
        return f"{self.schema_name}.{self.table_name}"

    def to_text(self) -> str:
        """Produce a human-readable description for embedding."""
        lines = [
            f"Table: {self.table_name}",
            f"Type: {self.table_type}",
        ]
        if self.comment:
            lines.append(f"Description: {self.comment}")
        lines.append("Columns:")
        for col in self.columns:
            nullable = "" if col.is_nullable else " NOT NULL"
            comment = f"  -- {col.comment}" if col.comment else ""
            lines.append(f"  {col.name} {col.data_type}{nullable}{comment}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema_name,
            "table": self.table_name,
            "type": self.table_type,
            "comment": self.comment,
            "columns": [
                {
                    "name": c.name,
                    "type": c.data_type,
                    "nullable": c.is_nullable,
                    "comment": c.comment,
                }
                for c in self.columns
            ],
        }


# In-memory cache
_schema_cache: dict[str, TableInfo] | None = None


async def load_schema(refresh: bool = False) -> dict[str, TableInfo]:
    """
    Load full schema from PostgreSQL information_schema.
    Returns a dict keyed by table_name.
    Results are cached in memory; pass refresh=True to force reload.
    """
    global _schema_cache
    if _schema_cache is not None and not refresh:
        return _schema_cache

    logger.info("Loading database schema...")
    tables: dict[str, TableInfo] = {}

    async with get_connection() as conn:
        # ── 1. Tables and Views ──────────────────────────────────
        table_rows = await conn.execute(text("""
            SELECT
                t.table_schema,
                t.table_name,
                t.table_type,
                obj_description(
                    (quote_ident(t.table_schema) || '.' || quote_ident(t.table_name))::regclass,
                    'pg_class'
                ) AS table_comment
            FROM information_schema.tables t
            WHERE t.table_schema NOT IN ('pg_catalog', 'information_schema')
              AND t.table_schema = 'public'
            ORDER BY t.table_name
        """))

        for row in table_rows.mappings():
            tbl = TableInfo(
                schema_name=row["table_schema"],
                table_name=row["table_name"],
                table_type=row["table_type"],
                comment=row["table_comment"],
            )
            tables[row["table_name"]] = tbl

        # ── 2. Columns ───────────────────────────────────────────
        col_rows = await conn.execute(text("""
            SELECT
                c.table_name,
                c.column_name,
                c.udt_name           AS data_type,
                c.is_nullable = 'YES' AS is_nullable,
                c.column_default,
                pg_catalog.col_description(
                    (quote_ident(c.table_schema) || '.' || quote_ident(c.table_name))::regclass,
                    c.ordinal_position
                ) AS column_comment
            FROM information_schema.columns c
            WHERE c.table_schema = 'public'
            ORDER BY c.table_name, c.ordinal_position
        """))

        for row in col_rows.mappings():
            tbl_name = row["table_name"]
            if tbl_name in tables:
                tables[tbl_name].columns.append(
                    ColumnInfo(
                        name=row["column_name"],
                        data_type=row["data_type"],
                        is_nullable=bool(row["is_nullable"]),
                        column_default=row["column_default"],
                        comment=row["column_comment"],
                    )
                )

    _schema_cache = tables
    logger.info("Schema loaded", table_count=len(tables))
    return tables


async def get_schema_context(table_names: list[str]) -> str:
    """
    Build a compact DDL-like context string for the given tables.
    This is injected into the LLM prompt.
    """
    schema = await load_schema()
    lines: list[str] = []
    for name in table_names:
        if name in schema:
            lines.append(schema[name].to_text())
            lines.append("")  # blank separator
    return "\n".join(lines)


def get_all_tables_text(tables: dict[str, TableInfo]) -> list[tuple[str, str]]:
    """
    Return a list of (table_name, description_text) tuples
    suitable for embedding into a FAISS index.
    """
    return [(name, info.to_text()) for name, info in tables.items()]
