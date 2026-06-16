"""
Chart Recommender — Automatically selects and builds Plotly charts.

Given a query result and the user's question, this module:
  1. Analyses the column types in the result set
  2. Infers the best chart type (bar, line, pie, scatter, table)
  3. Returns a Plotly figure dict (JSON-serialisable)

The chart is then rendered in Streamlit via st.plotly_chart().
"""
from __future__ import annotations

import re
from enum import Enum
from typing import Any

from backend.db.executor import QueryResult
from backend.utils.logger import get_logger

logger = get_logger(__name__)


class ChartType(str, Enum):
    BAR = "bar"
    LINE = "line"
    PIE = "pie"
    SCATTER = "scatter"
    TABLE = "table"
    NONE = "none"


# ── Column type inference ────────────────────────────────────────────

def _is_numeric(values: list[Any]) -> bool:
    non_null = [v for v in values if v is not None]
    return bool(non_null) and all(isinstance(v, (int, float)) for v in non_null)


def _is_date_like(col_name: str, values: list[Any]) -> bool:
    date_keywords = ("date", "month", "year", "quarter", "period", "day", "week")
    if any(kw in col_name.lower() for kw in date_keywords):
        return True
    non_null = [v for v in values if v is not None]
    if non_null and isinstance(non_null[0], str):
        # Basic ISO date detection
        return bool(re.match(r"\d{4}-\d{2}", str(non_null[0])))
    return False


def _is_categorical(values: list[Any], threshold: int = 50) -> bool:
    non_null = [v for v in values if v is not None]
    return bool(non_null) and len(set(str(v) for v in non_null)) <= threshold


# ── Chart type selection ─────────────────────────────────────────────

def _select_chart_type(
    result: QueryResult,
    question: str,
) -> ChartType:
    """Heuristically choose the best chart type."""
    if result.row_count == 0 or not result.columns:
        return ChartType.NONE

    cols = result.columns
    rows = result.rows
    q_lower = question.lower()

    # Explicit question intent
    if any(w in q_lower for w in ("trend", "over time", "by month", "by year", "quarterly")):
        return ChartType.LINE
    if any(w in q_lower for w in ("distribution", "breakdown", "share", "percentage", "ratio")):
        return ChartType.PIE
    if any(w in q_lower for w in ("compare", "top", "bottom", "ranking", "leaderboard")):
        return ChartType.BAR

    # Column structure heuristics
    numeric_cols = [c for c in cols if _is_numeric([r.get(c) for r in rows])]
    date_cols = [c for c in cols if _is_date_like(c, [r.get(c) for r in rows])]
    cat_cols = [c for c in cols if c not in numeric_cols and c not in date_cols]

    n_numeric = len(numeric_cols)
    n_date = len(date_cols)
    n_cat = len(cat_cols)

    if n_date >= 1 and n_numeric >= 1:
        return ChartType.LINE
    if n_cat == 1 and n_numeric == 1 and result.row_count <= 10:
        return ChartType.PIE
    if (n_cat >= 1 or n_date >= 1) and n_numeric >= 1:
        return ChartType.BAR
    if n_numeric >= 2:
        return ChartType.SCATTER
    if result.row_count > 0:
        return ChartType.TABLE

    return ChartType.NONE


# ── Plotly figure builders ───────────────────────────────────────────

def _build_bar(result: QueryResult, question: str) -> dict:
    rows = result.rows
    cols = result.columns

    numeric_cols = [c for c in cols if _is_numeric([r.get(c) for r in rows])]
    x_col = next((c for c in cols if c not in numeric_cols), cols[0])
    y_col = numeric_cols[0] if numeric_cols else cols[-1]

    # Sort by value descending for bar charts
    sorted_rows = sorted(rows, key=lambda r: r.get(y_col) or 0, reverse=True)[:20]

    return {
        "data": [{
            "type": "bar",
            "x": [str(r.get(x_col, "")) for r in sorted_rows],
            "y": [r.get(y_col, 0) for r in sorted_rows],
            "name": y_col,
            "marker": {"color": "#2563EB"},
            "text": [_fmt_value(r.get(y_col, 0)) for r in sorted_rows],
            "textposition": "outside",
        }],
        "layout": {
            "title": {"text": question[:80], "font": {"size": 14}},
            "xaxis": {"title": x_col, "tickangle": -30},
            "yaxis": {"title": y_col},
            "plot_bgcolor": "white",
            "paper_bgcolor": "white",
            "showlegend": False,
            "margin": {"t": 60, "b": 80},
        },
    }


def _build_line(result: QueryResult, question: str) -> dict:
    rows = result.rows
    cols = result.columns

    numeric_cols = [c for c in cols if _is_numeric([r.get(c) for r in rows])]
    date_cols = [c for c in cols if _is_date_like(c, [r.get(c) for r in rows])]
    x_col = date_cols[0] if date_cols else cols[0]

    # Sort chronologically
    sorted_rows = sorted(rows, key=lambda r: str(r.get(x_col) or ""))

    traces = []
    for y_col in numeric_cols[:3]:  # max 3 lines
        traces.append({
            "type": "scatter",
            "mode": "lines+markers",
            "x": [str(r.get(x_col, "")) for r in sorted_rows],
            "y": [r.get(y_col, 0) for r in sorted_rows],
            "name": y_col,
        })

    return {
        "data": traces,
        "layout": {
            "title": {"text": question[:80], "font": {"size": 14}},
            "xaxis": {"title": x_col},
            "yaxis": {"title": numeric_cols[0] if numeric_cols else ""},
            "plot_bgcolor": "white",
            "paper_bgcolor": "white",
        },
    }


def _build_pie(result: QueryResult, question: str) -> dict:
    rows = result.rows[:10]  # pie charts with > 10 slices are unreadable
    cols = result.columns

    numeric_cols = [c for c in cols if _is_numeric([r.get(c) for r in rows])]
    label_col = next((c for c in cols if c not in numeric_cols), cols[0])
    value_col = numeric_cols[0] if numeric_cols else cols[-1]

    return {
        "data": [{
            "type": "pie",
            "labels": [str(r.get(label_col, "")) for r in rows],
            "values": [r.get(value_col, 0) for r in rows],
            "textinfo": "label+percent",
            "hole": 0.3,  # donut style
        }],
        "layout": {
            "title": {"text": question[:80], "font": {"size": 14}},
            "showlegend": True,
            "paper_bgcolor": "white",
        },
    }


def _build_scatter(result: QueryResult, question: str) -> dict:
    rows = result.rows
    cols = result.columns
    numeric_cols = [c for c in cols if _is_numeric([r.get(c) for r in rows])]

    x_col = numeric_cols[0] if len(numeric_cols) > 0 else cols[0]
    y_col = numeric_cols[1] if len(numeric_cols) > 1 else cols[-1]
    label_col = next((c for c in cols if c not in numeric_cols), None)

    trace = {
        "type": "scatter",
        "mode": "markers",
        "x": [r.get(x_col, 0) for r in rows],
        "y": [r.get(y_col, 0) for r in rows],
        "marker": {"size": 8, "color": "#2563EB", "opacity": 0.7},
    }
    if label_col:
        trace["text"] = [str(r.get(label_col, "")) for r in rows]
        trace["hovertemplate"] = "%{text}<br>%{x} / %{y}<extra></extra>"

    return {
        "data": [trace],
        "layout": {
            "title": {"text": question[:80], "font": {"size": 14}},
            "xaxis": {"title": x_col},
            "yaxis": {"title": y_col},
            "plot_bgcolor": "white",
            "paper_bgcolor": "white",
        },
    }


def _fmt_value(v: Any) -> str:
    if isinstance(v, float):
        if v >= 1_00_00_000:
            return f"₹{v/1_00_00_000:.1f}Cr"
        if v >= 1_00_000:
            return f"₹{v/1_00_000:.1f}L"
        return f"₹{v:,.0f}"
    return str(v) if v is not None else ""


# ── Public API ───────────────────────────────────────────────────────

def recommend_chart(
    result: QueryResult,
    question: str,
) -> dict | None:
    """
    Build and return a Plotly figure dict for the query result.
    Returns None if no appropriate chart can be built.

    The caller renders this with st.plotly_chart(fig, use_container_width=True)
    where fig = go.Figure(recommend_chart(...)).
    """
    if not result.success or result.row_count == 0:
        return None

    chart_type = _select_chart_type(result, question)
    logger.info("Chart type selected", chart_type=chart_type, rows=result.row_count)

    try:
        if chart_type == ChartType.BAR:
            return _build_bar(result, question)
        elif chart_type == ChartType.LINE:
            return _build_line(result, question)
        elif chart_type == ChartType.PIE:
            return _build_pie(result, question)
        elif chart_type == ChartType.SCATTER:
            return _build_scatter(result, question)
        else:
            return None  # TABLE or NONE — caller renders as DataFrame
    except Exception as exc:
        logger.error("Chart build failed", chart_type=chart_type, error=str(exc))
        return None
