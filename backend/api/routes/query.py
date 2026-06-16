"""
Query Route — /api/v1/query

The main endpoint that powers the entire product:
  POST /api/v1/query
    → Natural Language → SQL → Validate → Execute → Insights → Chart
"""
import re
from typing import Any
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.chart_recommender import recommend_chart
from backend.core.insight_generator import generate_insights
from backend.core.sql_generator import GeneratedSQL, generate_sql
from backend.core.sql_validator import ValidationStatus, validate_sql
from backend.db.executor import execute_query
from backend.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


# ── Request / Response Models ────────────────────────────────────────

class QueryRequest(BaseModel):
    question: str = Field(
        ...,
        min_length=3,
        max_length=500,
        description="Natural language question about insurance data",
        examples=["Show premium collected by product in the last quarter"],
    )
    conversation_history: list[dict] | None = Field(
        default=None,
        description="Prior conversation turns for multi-turn analytics",
    )
    include_chart: bool = Field(
        default=True,
        description="Whether to generate a chart recommendation",
    )
    include_insights: bool = Field(
        default=True,
        description="Whether to generate AI business insights",
    )


class ValidationInfo(BaseModel):
    status: str
    is_safe: bool
    issues: list[str]
    warnings: list[str]


class QueryResultData(BaseModel):
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    execution_ms: float


class InsightData(BaseModel):
    headline: str
    narrative: str
    key_metrics: list[dict[str, str]]
    recommendations: list[str]


class QueryResponse(BaseModel):
    question: str
    generated_sql: str
    tables_used: list[str]
    validation: ValidationInfo
    result: QueryResultData | None = None
    insight: InsightData | None = None
    chart: dict | None = None  # Plotly figure dict
    error: str | None = None


# ── Endpoint ─────────────────────────────────────────────────────────

@router.post("/query", response_model=QueryResponse, summary="Query insurance data in natural language")
async def query_endpoint(request: QueryRequest) -> QueryResponse:
    """
    Full pipeline: Natural Language → SQL → Validate → Execute → Insights → Chart.

    - Refuses to execute unsafe SQL (DDL/DML)
    - Returns structured results with AI-generated business insights
    - Optionally includes a Plotly chart recommendation
    """
    logger.info("Query received", question=request.question[:80])

    try:
        return await _run_query_pipeline(request)
    except Exception as exc:
        error_msg = str(exc)
        # Catch any uncaught rate-limit errors at the top level
        if "429" in error_msg or "quota" in error_msg.lower() or re.search(r'\brate[\s_-]?limit', error_msg, re.IGNORECASE):
            friendly = "The AI service is temporarily rate-limited. Please wait a moment and try again."
            logger.warning("Query pipeline rate-limited", raw_error=error_msg[:200])
        else:
            friendly = f"An unexpected error occurred: {error_msg[:200]}"
            logger.error("Query pipeline error", error=error_msg)

        return QueryResponse(
            question=request.question,
            generated_sql="",
            tables_used=[],
            validation=ValidationInfo(
                status="BLOCKED", is_safe=False,
                issues=[friendly], warnings=[],
            ),
            error=friendly,
        )


async def _run_query_pipeline(request: QueryRequest) -> QueryResponse:
    """Inner pipeline logic, separated to allow top-level error handling."""

    # ── Step 1: Generate SQL ─────────────────────────────────────
    generated: GeneratedSQL = await generate_sql(
        question=request.question,
        conversation_history=request.conversation_history,
    )

    if not generated.success:
        return QueryResponse(
            question=request.question,
            generated_sql="",
            tables_used=generated.tables_used,
            validation=ValidationInfo(
                status="BLOCKED",
                is_safe=False,
                issues=[f"SQL generation failed: {generated.error}"],
                warnings=[],
            ),
            error=generated.error,
        )

    # ── Step 2: Validate SQL ─────────────────────────────────────
    validation = validate_sql(generated.sql)
    logger.info(
        "SQL validation",
        status=validation.status,
        issues=validation.issues,
    )

    validation_info = ValidationInfo(
        status=validation.status.value,
        is_safe=validation.is_safe,
        issues=validation.issues,
        warnings=validation.warnings,
    )

    if not validation.is_safe:
        return QueryResponse(
            question=request.question,
            generated_sql=generated.sql,
            tables_used=generated.tables_used,
            validation=validation_info,
            error=f"SQL blocked by safety validator: {'; '.join(validation.issues)}",
        )

    # ── Step 3: Execute Query ────────────────────────────────────
    result = await execute_query(generated.sql)

    if not result.success:
        return QueryResponse(
            question=request.question,
            generated_sql=generated.sql,
            tables_used=generated.tables_used,
            validation=validation_info,
            result=QueryResultData(
                columns=[],
                rows=[],
                row_count=0,
                truncated=False,
                execution_ms=result.execution_ms,
            ),
            error=result.error,
        )

    result_data = QueryResultData(
        columns=result.columns,
        rows=result.rows,
        row_count=result.row_count,
        truncated=result.truncated,
        execution_ms=result.execution_ms,
    )

    # ── Step 4: Generate Insights ────────────────────────────────
    insight_data = None
    if request.include_insights:
        insight = await generate_insights(
            question=request.question,
            sql=generated.sql,
            result=result,
        )
        if insight.success:
            insight_data = InsightData(
                headline=insight.headline,
                narrative=insight.narrative,
                key_metrics=insight.key_metrics,
                recommendations=insight.recommendations,
            )

    # ── Step 5: Recommend Chart ──────────────────────────────────
    chart = None
    if request.include_chart:
        chart = recommend_chart(result=result, question=request.question)

    logger.info(
        "Query pipeline complete",
        rows=result.row_count,
        has_insight=insight_data is not None,
        has_chart=chart is not None,
    )

    return QueryResponse(
        question=request.question,
        generated_sql=generated.sql,
        tables_used=generated.tables_used,
        validation=validation_info,
        result=result_data,
        insight=insight_data,
        chart=chart,
    )
