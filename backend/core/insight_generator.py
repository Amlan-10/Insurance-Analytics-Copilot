"""
Insight Generator — Converts raw query results into business narratives.

Instead of showing 500 rows of data, this module:
  1. Computes statistical summary of the result set
  2. Builds a prompt with the question, SQL, and data summary
  3. Calls LLM to generate a concise, business-friendly insight
  4. Returns structured insights with key findings and recommendations

This is what separates the product from a simple SQL tool.
"""
import json
from dataclasses import dataclass
from typing import Any

from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception

from backend.utils.llm_cache import llm_cache, rate_limiter

from backend.db.executor import QueryResult
from backend.utils.config import get_settings
from backend.utils.logger import get_logger

logger = get_logger(__name__)


class _DailyQuotaExhaustedError(Exception):
    """Raised when the Gemini free-tier daily quota is exhausted. Do NOT retry."""
    pass

INSIGHT_SYSTEM_PROMPT = """You are an expert insurance analytics consultant at an Indian insurance company.
Your job is to analyze query results and provide concise, business-relevant insights.

GUIDELINES:
1. Lead with the most important finding (the "so what").
2. Use specific numbers from the data.
3. Use Indian number formatting: ₹12.3L (lakhs), ₹1.2Cr (crores), not ₹1,200,000.
4. Mention trends, anomalies, or concerns if visible.
5. Keep it to 3-5 sentences unless the data warrants more.
6. Be direct — business users want conclusions, not summaries.
7. If data shows a problem (high claims, premium leakage, lapsed policies), flag it clearly.

Respond with a JSON object:
{
  "headline": "One-line key finding",
  "narrative": "2-4 sentences of business insight",
  "key_metrics": [
    {"label": "metric name", "value": "formatted value", "trend": "up/down/neutral"}
  ],
  "recommendations": ["actionable recommendation 1", "actionable recommendation 2"]
}"""

INSIGHT_USER_PROMPT = """User asked: {question}

SQL executed:
{sql}

Query results summary:
{data_summary}

Sample data (first 10 rows):
{sample_data}

Generate business insights:"""


@dataclass
class BusinessInsight:
    headline: str
    narrative: str
    key_metrics: list[dict[str, str]]
    recommendations: list[str]
    error: str | None = None

    @property
    def success(self) -> bool:
        return self.error is None

    def to_dict(self) -> dict:
        return {
            "headline": self.headline,
            "narrative": self.narrative,
            "key_metrics": self.key_metrics,
            "recommendations": self.recommendations,
        }


def _build_data_summary(result: QueryResult) -> str:
    """Compute a statistical summary of the result set for the LLM prompt."""
    if not result.rows:
        return "No data returned."

    lines = [f"Total rows: {result.row_count}"]
    if result.truncated:
        lines.append(f"(Results truncated to {result.row_count} rows)")

    # Per-column summary
    for col in result.columns:
        values = [row.get(col) for row in result.rows if row.get(col) is not None]
        if not values:
            continue

        # Numeric column
        if all(isinstance(v, (int, float)) for v in values):
            nums = [float(v) for v in values]
            total = sum(nums)
            avg = total / len(nums)
            lines.append(
                f"  {col}: "
                f"sum={_fmt_number(total)}, "
                f"avg={_fmt_number(avg)}, "
                f"min={_fmt_number(min(nums))}, "
                f"max={_fmt_number(max(nums))}"
            )
        # Categorical column — top values
        elif all(isinstance(v, str) for v in values):
            from collections import Counter
            top = Counter(values).most_common(5)
            top_str = ", ".join(f"{k}({n})" for k, n in top)
            lines.append(f"  {col}: top values = {top_str}")

    return "\n".join(lines)


def _fmt_number(n: float) -> str:
    """Format numbers in Indian style (lakhs/crores)."""
    if abs(n) >= 1_00_00_000:  # 1 crore
        return f"₹{n/1_00_00_000:.2f}Cr"
    if abs(n) >= 1_00_000:     # 1 lakh
        return f"₹{n/1_00_000:.2f}L"
    if abs(n) >= 1000:
        return f"₹{n:,.0f}"
    return f"{n:.2f}"


async def generate_insights(
    question: str,
    sql: str,
    result: QueryResult,
) -> BusinessInsight:
    """
    Generate business insights from query results.

    Args:
        question: Original natural-language question.
        sql: The SQL that was executed.
        result: The QueryResult from execution.

    Returns:
        BusinessInsight with headline, narrative, metrics, recommendations.
    """
    if not result.success:
        return BusinessInsight(
            headline="Query Failed",
            narrative=f"The query could not be executed: {result.error}",
            key_metrics=[],
            recommendations=["Check the SQL syntax and try again."],
            error=result.error,
        )

    if result.row_count == 0:
        return BusinessInsight(
            headline="No Data Found",
            narrative="The query returned no results for the specified criteria.",
            key_metrics=[],
            recommendations=["Try broadening the date range or filter criteria."],
        )

    data_summary = _build_data_summary(result)
    sample_data = json.dumps(result.rows[:10], indent=2, default=str)

    user_message = INSIGHT_USER_PROMPT.format(
        question=question,
        sql=sql,
        data_summary=data_summary,
        sample_data=sample_data,
    )

    try:
        raw_response = await _call_llm_for_insights(
            system=INSIGHT_SYSTEM_PROMPT,
            user=user_message,
        )

        # Parse JSON response — strip markdown fences if present
        raw_response = raw_response.strip()
        if raw_response.startswith("```"):
            import re
            raw_response = re.sub(r"^```(?:json)?\s*", "", raw_response)
            raw_response = re.sub(r"\s*```$", "", raw_response)

        data = json.loads(raw_response)
        return BusinessInsight(
            headline=data.get("headline", "Analysis Complete"),
            narrative=data.get("narrative", ""),
            key_metrics=data.get("key_metrics", []),
            recommendations=data.get("recommendations", []),
        )

    except json.JSONDecodeError as exc:
        logger.warning("Insight JSON parse failed, using raw text", error=str(exc))
        return BusinessInsight(
            headline="Analysis Complete",
            narrative=raw_response[:500],
            key_metrics=[{"label": "Rows Returned", "value": str(result.row_count), "trend": "neutral"}],
            recommendations=[],
        )
    except Exception as exc:
        error_msg = str(exc)
        # Sanitize rate-limit errors for user-facing display
        if "429" in error_msg or "quota" in error_msg.lower() or "rate" in error_msg.lower():
            logger.warning("Insight generation rate-limited", raw_error=error_msg)
            return BusinessInsight(
                headline="Analysis Complete",
                narrative=f"Query returned {result.row_count} rows in {result.execution_ms:.0f}ms. AI insights are temporarily unavailable due to rate limiting.",
                key_metrics=[{"label": "Rows Returned", "value": str(result.row_count), "trend": "neutral"}],
                recommendations=["Try again in a moment for full AI-powered insights."],
            )
        logger.error("Insight generation failed", error=error_msg)
        return BusinessInsight(
            headline="Analysis Complete",
            narrative=f"Query returned {result.row_count} rows in {result.execution_ms:.0f}ms.",
            key_metrics=[{"label": "Rows Returned", "value": str(result.row_count), "trend": "neutral"}],
            recommendations=[],
            error=error_msg,
        )


async def _call_llm_for_insights(system: str, user: str) -> str:
    """Dispatch to the configured LLM provider for insight generation."""
    settings = get_settings()

    if settings.llm_provider == "openai":
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        response = await client.chat.completions.create(
            model=settings.llm_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.3,
            max_tokens=800,
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content or "{}"

    elif settings.llm_provider == "anthropic":
        import anthropic
        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        response = await client.messages.create(
            model=settings.llm_model or "claude-sonnet-4-20250514",
            system=system + "\n\nIMPORTANT: Respond ONLY with valid JSON. No markdown.",
            messages=[{"role": "user", "content": user}],
            temperature=0.3,
            max_tokens=800,
        )
        return response.content[0].text

    elif settings.llm_provider == "gemini":
        return await _call_gemini_for_insights(system, user)

    else:  # NVIDIA NIM — OpenAI-compatible
        from openai import AsyncOpenAI
        client = AsyncOpenAI(
            api_key=settings.nvidia_api_key,
            base_url=settings.nvidia_base_url,
        )
        response = await client.chat.completions.create(
            model=settings.llm_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.3,
            max_tokens=800,
        )
        return response.choices[0].message.content or "{}"


def _should_retry_gemini_insights(retry_state):
    """Retry on all exceptions EXCEPT _DailyQuotaExhaustedError."""
    exc = retry_state.outcome.exception()
    if exc is None:
        return False
    return not isinstance(exc, _DailyQuotaExhaustedError)


@retry(
    retry=_should_retry_gemini_insights,
    wait=wait_exponential(multiplier=1, min=4, max=30),
    stop=stop_after_attempt(2),
    reraise=True,
)
async def _call_gemini_for_insights(system: str, user: str) -> str:
    """Call Gemini API for insight generation with caching & rate limiting."""
    import google.generativeai as genai
    settings = get_settings()

    # ── Check cache first ────────────────────────────────────
    cached = llm_cache.get(system, user)
    if cached is not None:
        logger.info("Insight generation served from cache")
        return cached

    # ── Rate limit before calling API ────────────────────────
    await rate_limiter.acquire()

    genai.configure(api_key=settings.gemini_api_key)

    model = genai.GenerativeModel(
        model_name=settings.llm_model or "gemini-3.5-flash",
        system_instruction=system + "\n\nIMPORTANT: Respond ONLY with valid JSON. No markdown fences.",
        generation_config=genai.GenerationConfig(
            temperature=0.3,
            max_output_tokens=800,
        ),
    )

    try:
        response = model.generate_content(user)
    except Exception as exc:
        exc_str = str(exc)
        if "429" in exc_str or "quota" in exc_str.lower():
            # Daily quota exhausted → fail immediately, don't retry
            if "free_tier" in exc_str.lower() or "per" in exc_str.lower() and "day" in exc_str.lower():
                logger.error("Gemini daily quota exhausted (insights) — not retrying")
                raise _DailyQuotaExhaustedError(
                    "The AI service's daily free-tier quota has been exhausted. "
                    "Please try again tomorrow or upgrade your API plan."
                )
            # Transient per-minute rate limit → let tenacity retry
            logger.warning("Gemini transient rate limit (insights), will retry")
        raise

    result = response.text or "{}"

    # ── Store in cache ───────────────────────────────────────
    llm_cache.put(system, user, result)

    return result