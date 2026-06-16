"""
Insurance Analytics Copilot — Streamlit Frontend

Provides a full-featured analytics interface:
  - Natural language query input
  - Real-time SQL generation display
  - Query validation status
  - Interactive data table
  - AI-generated business insights
  - Auto-rendered charts
  - Conversation history for multi-turn analytics
"""
import json
import time
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

# ── Page config ──────────────────────────────────────────────────────

st.set_page_config(
    page_title="Insurance Analytics Copilot",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Constants ────────────────────────────────────────────────────────

API_BASE = "http://localhost:8000/api/v1"

SAMPLE_QUESTIONS = [
    "Show premium collected by product in the last quarter",
    "Which policies renewed this month have lower premiums than their previous term?",
    "What is the renewal ratio for health insurance in Karnataka?",
    "Show me top 10 agents by gross written premium this year",
    "Which claims are pending for more than 30 days?",
    "What is the loss ratio by product for the current financial year?",
    "Show premium leakage for renewed policies",
    "How many active policies were issued in the last 30 days?",
    "Which states have the highest claim settlement ratio?",
    "Show month-on-month premium trend for Motor insurance",
]

# ── Custom CSS ────────────────────────────────────────────────────────

st.markdown("""
<style>
    /* ── Global ──────────────────────────────────────────────── */
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

    html, body, [class*="css"] {
        font-family: 'Inter', sans-serif;
    }

    /* ── Sidebar ─────────────────────────────────────────────── */
    .css-1d391kg { background-color: #0f172a; }
    section[data-testid="stSidebar"] { background-color: #0f172a; }
    section[data-testid="stSidebar"] .stMarkdown { color: #94a3b8; }

    /* ── Cards ───────────────────────────────────────────────── */
    .insight-card {
        background: linear-gradient(135deg, #1e3a5f 0%, #1e40af 100%);
        border-radius: 12px;
        padding: 20px 24px;
        margin-bottom: 16px;
        border-left: 4px solid #3b82f6;
        color: white;
    }
    .insight-headline {
        font-size: 18px;
        font-weight: 700;
        margin-bottom: 8px;
        color: #93c5fd;
    }
    .insight-narrative {
        font-size: 14px;
        line-height: 1.6;
        color: #e2e8f0;
    }
    .metric-pill {
        display: inline-block;
        background: rgba(255,255,255,0.12);
        border-radius: 20px;
        padding: 4px 12px;
        margin: 4px 4px 0 0;
        font-size: 13px;
        color: white;
    }
    .metric-up   { border: 1px solid #34d399; }
    .metric-down { border: 1px solid #f87171; }
    .metric-neutral { border: 1px solid #94a3b8; }

    .rec-item {
        background: rgba(255,255,255,0.08);
        border-radius: 8px;
        padding: 8px 12px;
        margin-top: 6px;
        font-size: 13px;
        color: #cbd5e1;
    }
    .rec-item::before { content: "→ "; color: #60a5fa; }

    /* ── SQL block ───────────────────────────────────────────── */
    .sql-block {
        background: #0f1117;
        border-radius: 8px;
        padding: 16px;
        font-family: 'Fira Code', 'Courier New', monospace;
        font-size: 13px;
        color: #a5f3fc;
        border: 1px solid #1e3a5f;
        overflow-x: auto;
        white-space: pre;
    }

    /* ── Status badges ───────────────────────────────────────── */
    .badge-safe    { color: #34d399; font-weight: 600; }
    .badge-warning { color: #fbbf24; font-weight: 600; }
    .badge-blocked { color: #f87171; font-weight: 600; }

    /* ── Query input ─────────────────────────────────────────── */
    div[data-testid="stTextInput"] input {
        font-size: 15px;
        border-radius: 8px;
        border: 2px solid #1e3a5f;
        padding: 12px 16px;
    }
    div[data-testid="stTextInput"] input:focus {
        border-color: #3b82f6;
        box-shadow: 0 0 0 3px rgba(59,130,246,0.2);
    }

    /* ── Buttons ─────────────────────────────────────────────── */
    .stButton button[kind="primary"] {
        background: linear-gradient(135deg, #1d4ed8, #2563eb);
        border: none;
        border-radius: 8px;
        font-weight: 600;
        letter-spacing: 0.3px;
        transition: all 0.2s;
    }

    /* ── Section headers ─────────────────────────────────────── */
    .section-header {
        font-size: 12px;
        font-weight: 700;
        letter-spacing: 1.5px;
        text-transform: uppercase;
        color: #64748b;
        margin-bottom: 8px;
        margin-top: 4px;
    }

    /* ── Welcome box ─────────────────────────────────────────── */
    .welcome-box {
        background: linear-gradient(135deg, #0f172a 0%, #1e3a5f 100%);
        border-radius: 16px;
        padding: 32px;
        text-align: center;
        margin-bottom: 24px;
        border: 1px solid #1e40af;
    }
    .welcome-title {
        font-size: 28px;
        font-weight: 800;
        color: white;
        margin-bottom: 8px;
    }
    .welcome-sub {
        font-size: 15px;
        color: #94a3b8;
    }

    /* ── History item ────────────────────────────────────────── */
    .history-item {
        background: #1e293b;
        border-radius: 8px;
        padding: 10px 12px;
        margin-bottom: 6px;
        cursor: pointer;
        border-left: 3px solid #3b82f6;
        font-size: 13px;
        color: #cbd5e1;
    }

    /* ── Dividers ────────────────────────────────────────────── */
    hr { border-color: #1e293b; }
</style>
""", unsafe_allow_html=True)


# ── Session State ────────────────────────────────────────────────────

def init_session():
    if "conversation" not in st.session_state:
        st.session_state.conversation = []  # list of {question, result}
    if "last_result" not in st.session_state:
        st.session_state.last_result = None
    if "question_input" not in st.session_state:
        st.session_state.question_input = ""


init_session()


# ── API Client ───────────────────────────────────────────────────────

def call_query_api(
    question: str,
    conversation_history: list[dict] | None = None,
) -> dict | None:
    """Call the FastAPI backend and return the response dict."""
    try:
        payload = {
            "question": question,
            "conversation_history": conversation_history,
            "include_chart": True,
            "include_insights": st.session_state.get("include_insights", True),
        }
        response = requests.post(
            f"{API_BASE}/query",
            json=payload,
            timeout=120,
        )
        response.raise_for_status()
        return response.json()
    except requests.exceptions.ConnectionError:
        st.error(
            "⚠️ Cannot connect to the API backend. "
            "Make sure the FastAPI server is running:\n\n"
            "`uvicorn backend.api.main:app --reload --port 8000`"
        )
        return None
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 429:
            st.warning(
                "⏳ The AI service is temporarily rate-limited. "
                "Please wait a moment and try again."
            )
        else:
            st.error(f"API Error: {e.response.status_code} — {e.response.text}")
        return None
    except requests.exceptions.ReadTimeout:
        st.warning(
            "⏳ The query is taking longer than expected (rate limiting may be active). "
            "Please try again in a moment."
        )
        return None
    except Exception as e:
        st.error(f"Unexpected error: {str(e)}")
        return None


# ── Render Functions ─────────────────────────────────────────────────

def render_insight_card(insight: dict) -> None:
    """Render the AI business insight card."""
    trend_class = {
        "up": "metric-up",
        "down": "metric-down",
        "neutral": "metric-neutral",
    }
    trend_icon = {"up": "↑", "down": "↓", "neutral": "→"}

    metric_pills = ""
    for m in insight.get("key_metrics", []):
        trend = m.get("trend", "neutral")
        icon = trend_icon.get(trend, "")
        cls = trend_class.get(trend, "metric-neutral")
        metric_pills += f'<span class="metric-pill {cls}">{icon} {m["label"]}: {m["value"]}</span>'

    recs_html = ""
    for rec in insight.get("recommendations", []):
        recs_html += f'<div class="rec-item">{rec}</div>'

    st.markdown(f"""
    <div class="insight-card">
        <div class="insight-headline">🔍 {insight.get('headline', '')}</div>
        <div class="insight-narrative">{insight.get('narrative', '')}</div>
        <div style="margin-top:12px">{metric_pills}</div>
        {"<div style='margin-top:12px'>" + recs_html + "</div>" if recs_html else ""}
    </div>
    """, unsafe_allow_html=True)


def render_validation_badge(validation: dict) -> None:
    """Show a compact validation status badge."""
    status = validation.get("status", "UNKNOWN")
    issues = validation.get("issues", [])
    warnings = validation.get("warnings", [])

    if status == "PASSED":
        st.markdown('<span class="badge-safe">✓ SQL Validated — Safe to Execute</span>', unsafe_allow_html=True)
    elif status == "WARNING":
        st.markdown(f'<span class="badge-warning">⚠ Validated with Warnings</span>', unsafe_allow_html=True)
        for w in warnings:
            st.caption(f"⚠ {w}")
    else:
        st.markdown('<span class="badge-blocked">✗ SQL Blocked by Safety Validator</span>', unsafe_allow_html=True)
        for issue in issues:
            st.error(f"🚫 {issue}")


def render_chart(chart_data: dict) -> None:
    """Render a Plotly chart from the figure dict."""
    try:
        fig = go.Figure(chart_data)
        fig.update_layout(
            height=380,
            margin=dict(t=50, b=40, l=40, r=20),
            font=dict(family="Inter, sans-serif", size=12),
        )
        st.plotly_chart(fig, use_container_width=True)
    except Exception as e:
        st.caption(f"Chart rendering error: {e}")


def render_result(response: dict) -> None:
    """Render the full query response in tabs."""
    if not response:
        return

    has_error = response.get("error")
    has_result = response.get("result") and response["result"]["row_count"] > 0
    has_insight = response.get("insight")
    has_chart = response.get("chart")
    validation = response.get("validation", {})

    # ── Insight card at top ──────────────────────────────────────
    if has_insight and not has_error:
        render_insight_card(response["insight"])

    # ── Tabs ─────────────────────────────────────────────────────
    tab_labels = ["📊 Results", "⚙️ SQL", "🔒 Validation"]
    if has_chart:
        tab_labels.insert(0, "📈 Chart")

    tabs = st.tabs(tab_labels)
    tab_index = 0

    # Chart tab
    if has_chart:
        with tabs[tab_index]:
            render_chart(response["chart"])
        tab_index += 1

    # Results tab
    with tabs[tab_index]:
        if has_error and not has_result:
            error_msg = response['error']
            # Show user-friendly messages for common API errors
            if '429' in str(error_msg) or 'quota' in str(error_msg).lower():
                st.warning(
                    "⏳ The AI service is temporarily rate-limited. "
                    "Please wait a moment and try again."
                )
            elif 'rate' in str(error_msg).lower() and 'limit' in str(error_msg).lower():
                st.warning(
                    "⏳ Too many requests. Please wait a moment and try again."
                )
            else:
                st.error(f"Query failed: {error_msg}")
        elif has_result:
            result = response["result"]
            col1, col2, col3 = st.columns(3)
            col1.metric("Rows Returned", f"{result['row_count']:,}")
            col2.metric("Columns", len(result["columns"]))
            col3.metric("Execution Time", f"{result['execution_ms']:.0f}ms")

            if result.get("truncated"):
                st.warning(f"Results limited to {result['row_count']:,} rows.")

            df = pd.DataFrame(result["rows"])
            st.dataframe(df, use_container_width=True, height=320)

            # Download button
            csv = df.to_csv(index=False)
            st.download_button(
                "⬇ Download CSV",
                data=csv,
                file_name="query_results.csv",
                mime="text/csv",
            )
        else:
            st.info("No data returned for this query.")
    tab_index += 1

    # SQL tab
    with tabs[tab_index]:
        sql = response.get("generated_sql", "")
        st.markdown('<div class="section-header">Generated SQL</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="sql-block">{sql}</div>', unsafe_allow_html=True)

        tables = response.get("tables_used", [])
        if tables:
            st.caption(f"📋 Tables considered: {', '.join(tables)}")

        st.markdown("")
        st.code(sql, language="sql")  # also show copyable version

    tab_index += 1

    # Validation tab
    with tabs[tab_index]:
        render_validation_badge(validation)
        st.json(validation)


# ── Sidebar ───────────────────────────────────────────────────────────

with st.sidebar:
    st.markdown("""
    <div style="text-align:center; padding: 16px 0 8px">
        <span style="font-size:32px">🛡️</span>
        <div style="color:white; font-weight:700; font-size:16px; margin-top:4px">
            Insurance Analytics
        </div>
        <div style="color:#64748b; font-size:12px">Copilot v1.0</div>
    </div>
    """, unsafe_allow_html=True)

    st.divider()

    # ── Sample Questions ─────────────────────────────────────────
    st.markdown('<div class="section-header" style="color:#475569; font-size:11px">✨ Sample Questions</div>', unsafe_allow_html=True)

    for q in SAMPLE_QUESTIONS:
        if st.button(q, key=f"sample_{q[:20]}", use_container_width=True):
            st.session_state.question_input = q
            st.rerun()

    st.divider()

    # ── Conversation History ──────────────────────────────────────
    if st.session_state.conversation:
        st.markdown('<div class="section-header" style="color:#475569; font-size:11px">🕐 Recent Queries</div>', unsafe_allow_html=True)
        for i, turn in enumerate(reversed(st.session_state.conversation[-5:])):
            st.markdown(
                f'<div class="history-item">{turn["question"][:60]}{"…" if len(turn["question"]) > 60 else ""}</div>',
                unsafe_allow_html=True,
            )

        if st.button("🗑 Clear History", use_container_width=True):
            st.session_state.conversation = []
            st.rerun()

    st.divider()

    # ── Settings ─────────────────────────────────────────────────
    st.markdown('<div class="section-header" style="color:#475569; font-size:11px">⚙️ Settings</div>', unsafe_allow_html=True)
    use_history = st.toggle("Multi-turn (use conversation history)", value=True)
    show_sql = st.toggle("Show SQL tab", value=True)
    generate_ai_insights = st.toggle("Generate AI Insights", value=True, help="Turn off to speed up queries by skipping the second LLM call for insights.")

    st.session_state.include_insights = generate_ai_insights

    st.caption(f"API: `{API_BASE}`")


# ── Main Content ──────────────────────────────────────────────────────

# Welcome header
st.markdown("""
<div class="welcome-box">
    <div class="welcome-title">🛡️ Insurance Analytics Copilot</div>
    <div class="welcome-sub">
        Ask anything about your insurance data in plain English.<br>
        Get SQL · Results · AI Insights · Charts — in seconds.
    </div>
</div>
""", unsafe_allow_html=True)

# ── Query Input ───────────────────────────────────────────────────────

col_input, col_btn = st.columns([5, 1])

with col_input:
    question = st.text_input(
        label="Ask a question",
        value=st.session_state.question_input,
        placeholder="e.g. Show premium collected by product in the last quarter",
        label_visibility="collapsed",
        key="main_input",
    )

with col_btn:
    run_clicked = st.button("▶ Run", type="primary", use_container_width=True)

# ── Also allow pressing Enter ─────────────────────────────────────────

if run_clicked or (question and question != st.session_state.get("last_question", "")):
    if question.strip():
        st.session_state.last_question = question
        st.session_state.question_input = ""  # clear for next time

        # Build conversation history for multi-turn
        history = None
        if use_history and st.session_state.conversation:
            history = []
            for turn in st.session_state.conversation[-3:]:  # last 3 turns
                history.append({"role": "user", "content": turn["question"]})
                if turn.get("sql"):
                    history.append({"role": "assistant", "content": turn["sql"]})

        # ── Run the pipeline ──────────────────────────────────────
        with st.spinner("🔍 Analysing your question..."):
            t_start = time.time()
            response = call_query_api(question, history)
            elapsed = time.time() - t_start

        if response:
            st.session_state.last_result = response
            # Add to conversation history
            st.session_state.conversation.append({
                "question": question,
                "sql": response.get("generated_sql", ""),
                "row_count": response.get("result", {}).get("row_count", 0) if response.get("result") else 0,
            })
            st.caption(f"⚡ Pipeline completed in {elapsed:.1f}s")

# ── Render Last Result ────────────────────────────────────────────────

if st.session_state.last_result:
    render_result(st.session_state.last_result)

elif not question:
    # Empty state — show example card
    st.markdown("---")
    st.markdown("### 💡 What you can ask")

    eg_col1, eg_col2 = st.columns(2)
    with eg_col1:
        st.markdown("""
        **📊 Premium Analytics**
        - Total GWP by product this quarter
        - Month-over-month premium trend
        - Premium leakage for renewals

        **🔄 Policy Insights**
        - Renewal ratio by branch
        - Active policies issued last 30 days
        - Lapsed policies by state
        """)
    with eg_col2:
        st.markdown("""
        **⚖️ Claims Intelligence**
        - Loss ratio by product
        - Pending claims > 30 days
        - Settlement turnaround time

        **🏆 Agent Performance**
        - Top agents by GWP
        - Branch-wise production
        - Agent channel analysis
        """)
