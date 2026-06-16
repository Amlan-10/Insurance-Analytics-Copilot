"""
Integration tests for the SQL Generator.

These tests require:
  - A configured LLM API key in environment
  - A running PostgreSQL database

To run:
  pytest tests/test_sql_generator.py -v --asyncio-mode=auto
"""
import pytest
from unittest.mock import AsyncMock, patch


# ── Unit tests (no LLM required) ─────────────────────────────────────

class TestSQLCleaning:
    """Test that SQL post-processing works correctly."""

    def test_strip_markdown_fences(self):
        from backend.core.sql_generator import _clean_sql
        raw = "```sql\nSELECT 1\n```"
        assert _clean_sql(raw) == "SELECT 1"

    def test_strip_plain_fences(self):
        from backend.core.sql_generator import _clean_sql
        raw = "```\nSELECT * FROM policy\n```"
        assert "SELECT" in _clean_sql(raw)

    def test_strip_preamble(self):
        from backend.core.sql_generator import _clean_sql
        raw = "Here is the SQL:\nSELECT COUNT(*) FROM policy"
        result = _clean_sql(raw)
        assert result.startswith("SELECT")

    def test_preserves_multiline(self):
        from backend.core.sql_generator import _clean_sql
        raw = """SELECT
    product_name,
    SUM(premium_amount)
FROM policy_premium
GROUP BY product_name"""
        result = _clean_sql(raw)
        assert "product_name" in result
        assert "GROUP BY" in result


# ── Integration tests (requires LLM API key) ──────────────────────────

@pytest.mark.asyncio
@pytest.mark.integration
class TestSQLGeneration:
    """These tests call the real LLM. Skip in CI without API key."""

    async def test_simple_count_query(self):
        from backend.core.sql_generator import generate_sql
        result = await generate_sql("How many active policies are there?")
        assert result.success
        assert "SELECT" in result.sql.upper()
        assert "COUNT" in result.sql.upper() or "policy" in result.sql.lower()

    async def test_premium_by_product(self):
        from backend.core.sql_generator import generate_sql
        result = await generate_sql("Show total premium by product")
        assert result.success
        assert "premium" in result.sql.lower()
        assert "product" in result.sql.lower()
        assert "GROUP BY" in result.sql.upper()

    async def test_premium_leakage_uses_view_or_join(self):
        from backend.core.sql_generator import generate_sql
        result = await generate_sql("Show premium leakage for renewed policies")
        assert result.success
        # Should reference the v_premium_leakage view or do the join
        uses_view = "v_premium_leakage" in result.sql.lower()
        uses_renewal = "renewal" in result.sql.lower() or "parent_policy" in result.sql.lower()
        assert uses_view or uses_renewal

    async def test_date_filtering(self):
        from backend.core.sql_generator import generate_sql
        result = await generate_sql("Active policies issued in the last 30 days")
        assert result.success
        sql_upper = result.sql.upper()
        assert "CURRENT_DATE" in sql_upper or "NOW()" in sql_upper or "INTERVAL" in sql_upper

    async def test_no_ddl_generated(self):
        from backend.core.sql_generator import generate_sql
        from backend.core.sql_validator import validate_sql
        result = await generate_sql("Show all policies")
        assert result.success
        validation = validate_sql(result.sql)
        assert validation.is_safe, f"LLM generated unsafe SQL: {result.sql}"


# ── Mock-based tests (no API required) ───────────────────────────────

@pytest.mark.asyncio
class TestSQLGeneratorMocked:

    async def test_generates_sql_on_success(self):
        from backend.core.sql_generator import generate_sql

        with patch("backend.core.sql_generator._call_llm") as mock_llm:
            mock_llm.return_value = (
                "SELECT COUNT(*) AS policy_count FROM policy WHERE policy_status = 'ACTIVE'",
                "gpt-4o",
                100,
                50,
            )
            with patch("backend.core.sql_generator.retrieve_relevant_tables") as mock_tables:
                mock_tables.return_value = ["policy"]
                with patch("backend.core.sql_generator.get_schema_context") as mock_schema:
                    mock_schema.return_value = "Table: policy\n..."
                    with patch("backend.core.sql_generator.retrieve_business_context") as mock_gloss:
                        mock_gloss.return_value = ""

                        result = await generate_sql("How many active policies?")

        assert result.success
        assert "COUNT" in result.sql.upper()
        assert result.model == "gpt-4o"

    async def test_returns_error_on_llm_failure(self):
        from backend.core.sql_generator import generate_sql

        with patch("backend.core.sql_generator._call_llm") as mock_llm:
            mock_llm.side_effect = Exception("API timeout")
            with patch("backend.core.sql_generator.retrieve_relevant_tables") as mock_tables:
                mock_tables.return_value = ["policy"]
                with patch("backend.core.sql_generator.get_schema_context") as mock_schema:
                    mock_schema.return_value = ""
                    with patch("backend.core.sql_generator.retrieve_business_context") as mock_gloss:
                        mock_gloss.return_value = ""

                        result = await generate_sql("test")

        assert not result.success
        assert "API timeout" in result.error
