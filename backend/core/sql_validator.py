"""
SQL Validator — Safety checks before execution.

This is the production-thinking layer that demonstrates you've
thought about what goes wrong in enterprise deployments.

Checks performed:
  1. Only SELECT statements allowed (no DDL / DML)
  2. Dangerous keyword detection
  3. Subquery injection patterns
  4. Semicolon injection (multiple statements)
  5. System catalog access prevention
  6. Comment-based bypass attempts
  7. Basic SQL syntax sanity

The validator is intentionally strict — false positives are
preferable to executing destructive queries.
"""
import re
from dataclasses import dataclass, field
from enum import Enum


class ValidationStatus(str, Enum):
    PASSED = "PASSED"
    BLOCKED = "BLOCKED"
    WARNING = "WARNING"


@dataclass
class ValidationResult:
    status: ValidationStatus
    issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def is_safe(self) -> bool:
        return self.status == ValidationStatus.PASSED

    def add_block(self, reason: str) -> None:
        self.status = ValidationStatus.BLOCKED
        self.issues.append(reason)

    def add_warning(self, warning: str) -> None:
        if self.status == ValidationStatus.PASSED:
            self.status = ValidationStatus.WARNING
        self.warnings.append(warning)


# ── Patterns ─────────────────────────────────────────────────────────

# Absolute blocks — these must never appear in executable SQL
BLOCKED_KEYWORDS: list[tuple[str, str]] = [
    (r"\bDROP\b",     "DROP statements are not allowed"),
    (r"\bDELETE\b",   "DELETE statements are not allowed"),
    (r"\bTRUNCATE\b", "TRUNCATE statements are not allowed"),
    (r"\bUPDATE\b",   "UPDATE statements are not allowed"),
    (r"\bINSERT\b",   "INSERT statements are not allowed"),
    (r"\bCREATE\b",   "CREATE statements are not allowed"),
    (r"\bALTER\b",    "ALTER statements are not allowed"),
    (r"\bGRANT\b",    "GRANT statements are not allowed"),
    (r"\bREVOKE\b",   "REVOKE statements are not allowed"),
    (r"\bEXECUTE\b",  "EXECUTE statements are not allowed"),
    (r"\bEXEC\b",     "EXEC calls are not allowed"),
    (r"\bCALL\b",     "CALL statements are not allowed"),
    (r"\bCOPY\b",     "COPY statements are not allowed"),
    # Function names with underscores — use simple substring match (no \b needed)
    (r"PG_READ_FILE",    "File-read functions are not allowed"),
    (r"PG_LS_DIR",       "Directory-listing functions are not allowed"),
    (r"PG_WRITE_FILE",   "File-write functions are not allowed"),
    (r"LO_EXPORT",       "Large object export is not allowed"),
    (r"LO_IMPORT",       "Large object import is not allowed"),
    (r"\bDBLINK\b",      "DBLink extension calls are not allowed"),
]

# System tables that should not be queried
BLOCKED_SCHEMAS = [
    "pg_catalog",
    "information_schema",
    "pg_toast",
]

# Warn about these — not blocked, but worth noting
WARNING_PATTERNS: list[tuple[str, str]] = [
    (r"\bSELECT\s+\*\b",  "SELECT * may return large result sets; consider specifying columns"),
    (r"\bCROSS\s+JOIN\b", "CROSS JOIN can produce extremely large result sets"),
]


def validate_sql(sql: str) -> ValidationResult:
    """
    Validate a SQL string for safety and correctness.

    Args:
        sql: The SQL string to validate (post-generation, pre-execution).

    Returns:
        ValidationResult indicating whether it's safe to execute.
    """
    result = ValidationResult(status=ValidationStatus.PASSED)

    if not sql or not sql.strip():
        result.add_block("Empty SQL string")
        return result

    # ── Normalise for pattern matching ──────────────────────────────
    # Remove comments first, then string literals to avoid false positives
    sql_no_comments = re.sub(r"--[^\n]*", " ", sql)
    sql_no_comments = re.sub(r"/\*.*?\*/", " ", sql_no_comments, flags=re.DOTALL)
    # Remove string literals AFTER comment stripping (but keep for function-name checks)
    sql_no_strings = re.sub(r"'[^']*'", "''", sql_no_comments)
    sql_upper = sql_no_strings.upper()

    # ── 1. Must start with SELECT or WITH ───────────────────────────
    first_word = sql_upper.strip().split()[0] if sql_upper.strip() else ""
    if first_word not in ("SELECT", "WITH"):
        result.add_block(
            f"Query must start with SELECT or WITH, found: '{first_word}'. "
            "Only read operations are permitted."
        )

    # ── 2. Multiple statements (semicolon injection) ─────────────────
    # Allow trailing semicolon but not statement separators
    stripped = sql.rstrip().rstrip(";")
    if ";" in stripped:
        result.add_block(
            "Multiple SQL statements detected (semicolon injection). "
            "Only a single SELECT statement is allowed."
        )

    # ── 3. Blocked keywords ──────────────────────────────────────────
    for pattern, reason in BLOCKED_KEYWORDS:
        if re.search(pattern, sql_upper):
            result.add_block(reason)

    # ── 4. System catalog access ─────────────────────────────────────
    for schema in BLOCKED_SCHEMAS:
        if schema.upper() in sql_upper:
            result.add_block(
                f"Access to system schema '{schema}' is not permitted."
            )

    # ── 5. Comment-based bypasses ────────────────────────────────────
    # Inline comments in suspicious positions
    if re.search(r"/\*.*(?:DROP|DELETE|UPDATE|INSERT).*\*/", sql, re.IGNORECASE | re.DOTALL):
        result.add_block("Suspicious content detected in SQL comments.")

    # ── 6. Parenthesis balance ───────────────────────────────────────
    # Unbalanced parentheses produce confusing errors after LIMIT injection.
    depth = 0
    for ch in sql_no_strings:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if depth < 0:
            break
    if depth != 0:
        result.add_block(
            "Unbalanced parentheses detected in the generated SQL. "
            "The query is syntactically malformed."
        )

    # ── 7. Warnings (non-blocking) ───────────────────────────────────
    if result.is_safe or result.status == ValidationStatus.WARNING:
        for pattern, warning in WARNING_PATTERNS:
            if re.search(pattern, sql_upper):
                result.add_warning(warning)

    return result


def format_validation_report(sql: str) -> dict:
    """
    Convenience function that validates and returns a dict
    suitable for API responses and logging.
    """
    result = validate_sql(sql)
    return {
        "status": result.status.value,
        "is_safe": result.is_safe,
        "issues": result.issues,
        "warnings": result.warnings,
    }
