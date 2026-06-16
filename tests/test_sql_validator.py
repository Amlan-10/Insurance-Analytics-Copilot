"""
Tests for the SQL Validator.

These tests document the security contract:
  - SELECT queries always pass
  - DDL/DML always fails
  - Injection attempts always fail
"""
import pytest
from backend.core.sql_validator import ValidationStatus, validate_sql


# ── Safe queries — should PASS ────────────────────────────────────────

class TestSafeQueries:
    def test_simple_select(self):
        sql = "SELECT * FROM policy WHERE policy_status = 'ACTIVE'"
        result = validate_sql(sql)
        assert result.is_safe

    def test_aggregate_query(self):
        sql = """
            SELECT product_name, SUM(premium_amount) AS total_premium
            FROM policy_premium pp
            JOIN policy p ON pp.policy_id = p.policy_id
            JOIN product pr ON p.product_id = pr.product_id
            GROUP BY product_name
            ORDER BY total_premium DESC
        """
        result = validate_sql(sql)
        assert result.is_safe

    def test_cte_query(self):
        sql = """
            WITH renewal_data AS (
                SELECT * FROM policy WHERE is_renewal = TRUE
            )
            SELECT COUNT(*) FROM renewal_data
        """
        result = validate_sql(sql)
        assert result.is_safe

    def test_subquery(self):
        sql = """
            SELECT * FROM policy
            WHERE customer_id IN (
                SELECT customer_id FROM customer WHERE state = 'Karnataka'
            )
        """
        result = validate_sql(sql)
        assert result.is_safe

    def test_view_query(self):
        sql = "SELECT * FROM v_premium_leakage WHERE leakage_percentage > 10"
        result = validate_sql(sql)
        assert result.is_safe

    def test_trailing_semicolon_ok(self):
        sql = "SELECT COUNT(*) FROM policy;"
        result = validate_sql(sql)
        assert result.is_safe


# ── Blocked queries — should FAIL ─────────────────────────────────────

class TestBlockedQueries:
    def test_drop_table(self):
        sql = "DROP TABLE policy"
        result = validate_sql(sql)
        assert not result.is_safe
        assert result.status == ValidationStatus.BLOCKED

    def test_delete(self):
        sql = "DELETE FROM policy WHERE 1=1"
        result = validate_sql(sql)
        assert not result.is_safe

    def test_update(self):
        sql = "UPDATE policy SET policy_status = 'CANCELLED' WHERE 1=1"
        result = validate_sql(sql)
        assert not result.is_safe

    def test_truncate(self):
        sql = "TRUNCATE TABLE claim"
        result = validate_sql(sql)
        assert not result.is_safe

    def test_insert(self):
        sql = "INSERT INTO policy (policy_number) VALUES ('HACK001')"
        result = validate_sql(sql)
        assert not result.is_safe

    def test_create_table(self):
        sql = "CREATE TABLE backdoor (data TEXT)"
        result = validate_sql(sql)
        assert not result.is_safe

    def test_multiple_statements(self):
        sql = "SELECT * FROM policy; DROP TABLE policy"
        result = validate_sql(sql)
        assert not result.is_safe

    def test_pg_read_file(self):
        sql = "SELECT pg_read_file('/etc/passwd')"
        result = validate_sql(sql)
        assert not result.is_safe

    def test_system_catalog(self):
        sql = "SELECT * FROM pg_catalog.pg_tables"
        result = validate_sql(sql)
        assert not result.is_safe

    def test_empty_sql(self):
        result = validate_sql("")
        assert not result.is_safe

    def test_case_insensitive_drop(self):
        sql = "select * from policy; drop table policy"
        result = validate_sql(sql)
        assert not result.is_safe

    def test_keyword_in_string_value_passes(self):
        # 'DROP' inside a string value should NOT trigger the block
        sql = "SELECT * FROM policy WHERE cancellation_reason = 'DROP REQUEST'"
        result = validate_sql(sql)
        # The keyword appears inside a string literal — validator strips literals
        # so this should pass
        assert result.is_safe


# ── Warnings — should PASS with warnings ──────────────────────────────

class TestWarnings:
    def test_select_star_warns(self):
        sql = "SELECT * FROM policy"
        result = validate_sql(sql)
        # Passes but has a warning
        assert result.status in (ValidationStatus.PASSED, ValidationStatus.WARNING)

    def test_cross_join_warns(self):
        sql = "SELECT p.*, c.* FROM policy p CROSS JOIN customer c"
        result = validate_sql(sql)
        assert ValidationStatus.WARNING == result.status or result.is_safe
        # Should have warning about CROSS JOIN
        all_messages = result.warnings + result.issues
        assert any("CROSS JOIN" in msg for msg in all_messages)
