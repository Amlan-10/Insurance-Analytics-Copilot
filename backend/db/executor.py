"""
Safe Query Executor.

Runs validated SELECT queries against PostgreSQL with:
  - Statement timeout (prevents runaway queries)
  - Row limit enforcement
  - Column type serialisation (Decimal → float, date → str, etc.)
  - Structured result format consumed by the API layer
"""
import asyncio
import decimal
import json
import re
from datetime import date, datetime
from typing import Any

from sqlalchemy import text

from backend.db.connection import get_connection
from backend.utils.config import get_settings
from backend.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class QueryResult:
    """Holds the result of a query execution."""

    def __init__(
        self,
        columns: list[str],
        rows: list[dict[str, Any]],
        row_count: int,
        truncated: bool,
        execution_ms: float,
        error: str | None = None,
    ):
        self.columns = columns
        self.rows = rows
        self.row_count = row_count
        self.truncated = truncated
        self.execution_ms = execution_ms
        self.error = error

    @property
    def success(self) -> bool:
        return self.error is None

    def to_dict(self) -> dict[str, Any]:
        return {
            "columns": self.columns,
            "rows": self.rows,
            "row_count": self.row_count,
            "truncated": self.truncated,
            "execution_ms": round(self.execution_ms, 1),
            "error": self.error,
        }


def _serialize_value(value: Any) -> Any:
    """Convert PostgreSQL types to JSON-safe Python types."""
    if value is None:
        return None
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


async def execute_query(sql: str) -> QueryResult:
    """
    Execute a pre-validated SELECT query and return structured results.

    Safety measures applied:
      1. PostgreSQL statement_timeout set before execution
      2. Hard row-limit via LIMIT injection if missing
      3. All non-JSON types serialised
    """
    import time

    max_rows = settings.max_rows_returned
    timeout_ms = settings.query_timeout_seconds * 1000

    # Inject LIMIT if the query doesn't already have one.
    # Use a safe subquery wrapper instead of appending — this avoids
    # breaking queries where LIMIT would land inside a parenthesised expression.
    sql_clean = sql.strip().rstrip(";")
    sql_upper = sql_clean.upper()

    # Only check for LIMIT at the outermost level (not inside subqueries)
    # by looking for LIMIT after the last closing paren or at the end
    has_limit = bool(re.search(r'\bLIMIT\s+\d+\s*$', sql_upper))

    if not has_limit:
        sql = f"SELECT * FROM ({sql_clean}) AS _limited_q\nLIMIT {max_rows + 1};"

    start = time.perf_counter()

    try:
        async with get_connection() as conn:
            # Set query timeout at the session level
            await conn.execute(
                text(f"SET LOCAL statement_timeout = '{timeout_ms}ms'")
            )

            result = await conn.execute(text(sql))
            columns = list(result.keys())
            raw_rows = result.fetchall()

        elapsed_ms = (time.perf_counter() - start) * 1000

        # Check if we hit the row limit
        truncated = len(raw_rows) > max_rows
        raw_rows = raw_rows[:max_rows]

        rows = [
            {col: _serialize_value(val) for col, val in zip(columns, row)}
            for row in raw_rows
        ]

        logger.info(
            "Query executed",
            rows=len(rows),
            truncated=truncated,
            elapsed_ms=round(elapsed_ms, 1),
        )

        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            execution_ms=elapsed_ms,
        )

    except asyncio.TimeoutError:
        elapsed_ms = (time.perf_counter() - start) * 1000
        msg = f"Query timed out after {settings.query_timeout_seconds}s"
        logger.warning(msg)
        return QueryResult([], [], 0, False, elapsed_ms, error=msg)

    except Exception as exc:
        elapsed_ms = (time.perf_counter() - start) * 1000
        raw_msg = str(exc)
        logger.error("Query execution failed", error=raw_msg)

        # ── Sanitize error for user-facing display ───────────────
        friendly_msg = _sanitize_db_error(raw_msg)
        return QueryResult([], [], 0, False, elapsed_ms, error=friendly_msg)


def _sanitize_db_error(raw: str) -> str:
    """
    Convert raw SQLAlchemy / asyncpg errors into user-friendly messages.

    The raw errors look like:
      (sqlalchemy.dialects.postgresql.asyncpg.ProgrammingError)
      <class 'asyncpg.exceptions.PostgresSyntaxError'>: syntax error at ...
      [SQL: SELECT ...] (Background on this error at: ...)

    Users should never see these internals.
    """
    lower = raw.lower()

    # ── Connection errors ────────────────────────────────────────
    if "connect" in lower and ("refused" in lower or "timeout" in lower):
        return (
            "Unable to connect to the database. "
            "Please ensure PostgreSQL is running and try again."
        )

    # ── Syntax errors (usually from malformed LLM-generated SQL) ─
    if "syntax error" in lower or "syntaxerror" in lower:
        return (
            "The AI generated a query with a syntax error. "
            "Please try rephrasing your question."
        )

    # ── Relation / column not found ──────────────────────────────
    if "relation" in lower and "does not exist" in lower:
        # Extract table name if possible
        match = re.search(r'relation "([^"]+)" does not exist', raw, re.IGNORECASE)
        table = match.group(1) if match else "requested table"
        return (
            f"The table '{table}' was not found in the database. "
            "Please try a different question."
        )

    if "column" in lower and "does not exist" in lower:
        match = re.search(r'column "([^"]+)" does not exist', raw, re.IGNORECASE)
        col = match.group(1) if match else "requested column"
        return (
            f"The column '{col}' was not found. "
            "Please try rephrasing your question."
        )

    # ── Permission errors ────────────────────────────────────────
    if "permission denied" in lower:
        return "Database permission denied. Please contact your administrator."

    # ── Fallback: strip technical noise ──────────────────────────
    # Try to extract just the PostgreSQL error message
    match = re.search(r":\s*(.+?)(?:\s*\[SQL:|\s*$)", raw)
    if match:
        core_msg = match.group(1).strip()
        # Remove class references like <class '...'>:
        core_msg = re.sub(r"<class '[^']+'>:\s*", "", core_msg)
        if len(core_msg) > 10:
            return f"Query error: {core_msg}"

    return "The query could not be executed. Please try rephrasing your question."
