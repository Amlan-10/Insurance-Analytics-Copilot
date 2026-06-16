"""
API Integration Tests — /api/v1/query and /api/v1/schema

Uses FastAPI's TestClient with mocked backend services
so no live DB or LLM is required for CI.

To run:
  pytest tests/test_api.py -v
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient

from backend.api.main import app

client = TestClient(app)


# ── Health endpoint ───────────────────────────────────────────────────

class TestHealthEndpoint:
    def test_health_returns_200(self):
        with patch("backend.api.routes.health.check_connection", return_value=True):
            response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert data["database"] == "connected"

    def test_health_degraded_when_db_down(self):
        with patch("backend.api.routes.health.check_connection", return_value=False):
            response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "degraded"


# ── Query endpoint ────────────────────────────────────────────────────

MOCK_SQL = "SELECT product_name, SUM(premium_amount) AS total_premium FROM policy_premium GROUP BY product_name ORDER BY total_premium DESC LIMIT 1000;"

MOCK_RESULT = {
    "columns": ["product_name", "total_premium"],
    "rows": [
        {"product_name": "Motor Comprehensive", "total_premium": 12500000.0},
        {"product_name": "Individual Health", "total_premium": 9800000.0},
        {"product_name": "Family Floater Health", "total_premium": 7300000.0},
    ],
    "row_count": 3,
    "truncated": False,
    "execution_ms": 45.3,
    "error": None,
}

MOCK_INSIGHT = {
    "headline": "Motor Comprehensive leads with ₹1.25Cr premium",
    "narrative": "Motor and Health products together account for 82% of total premium collected.",
    "key_metrics": [
        {"label": "Top Product", "value": "Motor Comprehensive", "trend": "up"},
        {"label": "Total GWP", "value": "₹2.96Cr", "trend": "up"},
    ],
    "recommendations": ["Focus renewal campaigns on Health products to narrow the gap."],
    "error": None,
}


class TestQueryEndpoint:

    def _mock_pipeline(self):
        """Return a context manager stack for mocking the full pipeline."""
        return {
            "generate_sql": patch(
                "backend.api.routes.query.generate_sql",
                new_callable=AsyncMock,
                return_value=MagicMock(
                    success=True,
                    sql=MOCK_SQL,
                    tables_used=["policy_premium", "product"],
                    model="gpt-4o",
                    error=None,
                ),
            ),
            "execute_query": patch(
                "backend.api.routes.query.execute_query",
                new_callable=AsyncMock,
                return_value=MagicMock(**MOCK_RESULT),
            ),
            "generate_insights": patch(
                "backend.api.routes.query.generate_insights",
                new_callable=AsyncMock,
                return_value=MagicMock(**MOCK_INSIGHT, success=True, to_dict=lambda: MOCK_INSIGHT),
            ),
            "recommend_chart": patch(
                "backend.api.routes.query.recommend_chart",
                return_value={"data": [], "layout": {}},
            ),
        }

    def test_query_returns_200(self):
        mocks = self._mock_pipeline()
        with mocks["generate_sql"], mocks["execute_query"], \
             mocks["generate_insights"], mocks["recommend_chart"]:
            response = client.post(
                "/api/v1/query",
                json={"question": "Show premium by product"},
            )
        assert response.status_code == 200

    def test_query_response_structure(self):
        mocks = self._mock_pipeline()
        with mocks["generate_sql"], mocks["execute_query"], \
             mocks["generate_insights"], mocks["recommend_chart"]:
            response = client.post(
                "/api/v1/query",
                json={"question": "Show premium by product"},
            )
        data = response.json()
        assert "generated_sql" in data
        assert "validation" in data
        assert "result" in data
        assert "insight" in data
        assert "chart" in data

    def test_query_validation_passes(self):
        mocks = self._mock_pipeline()
        with mocks["generate_sql"], mocks["execute_query"], \
             mocks["generate_insights"], mocks["recommend_chart"]:
            response = client.post(
                "/api/v1/query",
                json={"question": "Show premium by product"},
            )
        data = response.json()
        assert data["validation"]["is_safe"] is True
        assert data["validation"]["status"] in ("PASSED", "WARNING")

    def test_blocked_sql_not_executed(self):
        """If LLM somehow generates DDL, the validator catches it."""
        with patch(
            "backend.api.routes.query.generate_sql",
            new_callable=AsyncMock,
            return_value=MagicMock(
                success=True,
                sql="DROP TABLE policy",
                tables_used=[],
                error=None,
            ),
        ), patch(
            "backend.api.routes.query.execute_query",
            new_callable=AsyncMock,
        ) as mock_exec:
            response = client.post(
                "/api/v1/query",
                json={"question": "Delete all policies"},
            )
            # Execute should NEVER be called for blocked SQL
            mock_exec.assert_not_called()

        data = response.json()
        assert data["validation"]["is_safe"] is False
        assert data["validation"]["status"] == "BLOCKED"

    def test_empty_question_rejected(self):
        response = client.post("/api/v1/query", json={"question": ""})
        assert response.status_code == 422  # Pydantic validation error

    def test_question_too_long_rejected(self):
        response = client.post("/api/v1/query", json={"question": "x" * 600})
        assert response.status_code == 422

    def test_no_chart_when_disabled(self):
        mocks = self._mock_pipeline()
        with mocks["generate_sql"], mocks["execute_query"], \
             mocks["generate_insights"], mocks["recommend_chart"] as mock_chart:
            response = client.post(
                "/api/v1/query",
                json={"question": "Show premium by product", "include_chart": False},
            )
            mock_chart.assert_not_called()

    def test_no_insight_when_disabled(self):
        mocks = self._mock_pipeline()
        with mocks["generate_sql"], mocks["execute_query"], \
             mocks["generate_insights"] as mock_insight, mocks["recommend_chart"]:
            response = client.post(
                "/api/v1/query",
                json={"question": "Show premium by product", "include_insights": False},
            )
            mock_insight.assert_not_called()


# ── Schema endpoint ───────────────────────────────────────────────────

from dataclasses import dataclass, field as dc_field

@dataclass
class MockColumn:
    name: str
    data_type: str
    is_nullable: bool
    comment: str | None

@dataclass
class MockTable:
    table_name: str
    table_type: str
    comment: str | None
    columns: list

    def to_dict(self):
        return {"table": self.table_name}

MOCK_SCHEMA = {
    "policy": MockTable(
        table_name="policy",
        table_type="TABLE",
        comment="Master policy table",
        columns=[
            MockColumn(name="policy_id", data_type="int4", is_nullable=False, comment="PK"),
            MockColumn(name="policy_number", data_type="varchar", is_nullable=False, comment=None),
        ],
    ),
}


class TestSchemaEndpoint:

    def test_schema_returns_200(self):
        with patch(
            "backend.api.routes.schema.load_schema",
            new_callable=AsyncMock,
            return_value=MOCK_SCHEMA,
        ):
            response = client.get("/api/v1/schema")
        assert response.status_code == 200

    def test_schema_response_structure(self):
        with patch(
            "backend.api.routes.schema.load_schema",
            new_callable=AsyncMock,
            return_value=MOCK_SCHEMA,
        ):
            response = client.get("/api/v1/schema")
        data = response.json()
        assert "tables" in data
        assert "table_count" in data
        assert data["table_count"] == len(MOCK_SCHEMA)

    def test_schema_table_has_columns(self):
        with patch(
            "backend.api.routes.schema.load_schema",
            new_callable=AsyncMock,
            return_value=MOCK_SCHEMA,
        ):
            response = client.get("/api/v1/schema")
        data = response.json()
        table = data["tables"][0]
        assert "columns" in table
        assert "column_count" in table

    def test_unknown_table_returns_404(self):
        with patch(
            "backend.api.routes.schema.load_schema",
            new_callable=AsyncMock,
            return_value=MOCK_SCHEMA,
        ):
            response = client.get("/api/v1/schema/nonexistent_table")
        assert response.status_code == 404
