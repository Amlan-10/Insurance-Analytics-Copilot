"""
SQL Generator — Natural Language → SQL.

Pipeline:
  1. Schema RAG → retrieve top-K relevant tables
  2. Glossary RAG → retrieve business term definitions
  3. Build prompt with schema context + glossary + conversation history
  4. Call LLM to generate SQL
  5. Post-process and return clean SQL

Supports: OpenAI (default), Anthropic, NVIDIA NIM
"""
import re

from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception

from backend.utils.llm_cache import llm_cache, rate_limiter
from dataclasses import dataclass

from backend.db.schema_loader import get_schema_context
from backend.rag.glossary_rag import retrieve_business_context
from backend.rag.schema_rag import retrieve_relevant_tables
from backend.utils.config import get_settings
from backend.utils.logger import get_logger

logger = get_logger(__name__)

SYSTEM_PROMPT = """You are an expert SQL analyst for an Indian insurance company.
Your job is to convert natural language questions into accurate PostgreSQL queries.

STRICT RULES:
1. Generate ONLY valid PostgreSQL SELECT statements (no DDL, no DML).
2. The response MUST start with SELECT or WITH. Never start with anything else.
3. Output exactly one complete, executable PostgreSQL query.
4. Never return explanations, notes, headings, labels, or markdown.
5. NO INLINE SQL COMMENTS ALLOWED. Do not use `--` comments inside the query.
6. Never use ``` fences or include non-SQL text.
6. Always use table aliases for readability.
7. Every table alias used in SELECT, WHERE, JOIN, GROUP BY, or ORDER BY MUST be defined in the FROM or JOIN clause.
8. For date arithmetic, use PostgreSQL syntax: CURRENT_DATE, INTERVAL, DATE_TRUNC, EXTRACT.
9. Indian financial year runs April 1 to March 31.
10. Insurance quarters: Q1=Apr-Jun, Q2=Jul-Sep, Q3=Oct-Dec, Q4=Jan-Mar.
11. Always add meaningful column aliases for aggregate functions.
12. For currency, values are in Indian Rupees (₹).
13. Add LIMIT 1000 unless the user asks for "all" or a specific count.
14. Ensure all parentheses are balanced and the query is syntactically complete.

PREFER VIEWS FOR COMMON QUERIES (these already have correct JOINs):
- v_policy_summary: policy + product + customer + agent + branch + premium totals
- v_claims_summary: claim + policy + product + customer with days_to_settle
- v_premium_leakage: renewal policies where premium dropped vs previous term

TABLE RELATIONSHIPS (use these exact foreign keys for JOINs):
- policy.product_id → product.product_id
- policy.customer_id → customer.customer_id
- policy.agent_id → agent.agent_id
- policy.branch_id → branch.branch_id
- policy.parent_policy_id → policy.policy_id  (self-join for renewals)
- policy_premium.policy_id → policy.policy_id
- claim.policy_id → policy.policy_id
- claim.customer_id → customer.customer_id
- claim_payment.claim_id → claim.claim_id
- renewal_notice.policy_id → policy.policy_id
- endorsement.policy_id → policy.policy_id
- reinsurance.policy_id → policy.policy_id
- agent.branch_id → branch.branch_id

EXAMPLE JOIN PATTERNS:
-- Policy with product and customer:
  SELECT p.*, pr.product_name, c.full_name
  FROM policy p
  JOIN product pr ON p.product_id = pr.product_id
  JOIN customer c ON p.customer_id = c.customer_id

-- Renewal self-join (current vs previous policy):
  SELECT curr.policy_number, prev.policy_number AS previous_policy
  FROM policy curr
  JOIN policy prev ON curr.parent_policy_id = prev.policy_id
  WHERE curr.is_renewal = TRUE

-- Premium by product:
  SELECT pr.product_name, SUM(pp.premium_amount) AS total_premium
  FROM policy_premium pp
  JOIN policy p ON pp.policy_id = p.policy_id
  JOIN product pr ON p.product_id = pr.product_id
  GROUP BY pr.product_name

AVAILABLE TABLES:
{schema_context}

{glossary_context}

IMPORTANT: Respond with ONLY the SQL query. No explanations.
"""

CONVERSATION_PROMPT = """Previous conversation context:
{history}

Current question: {question}

Generate the SQL query:"""

SIMPLE_PROMPT = """Question: {question}

Generate the SQL query:"""


@dataclass
class GeneratedSQL:
    sql: str
    tables_used: list[str]
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: str | None = None

    @property
    def success(self) -> bool:
        return self.error is None


def _clean_sql(raw: str) -> str:
    """Strip markdown fences and whitespace from LLM output."""
    sql = raw.strip()
    
    # Try to extract from a markdown code block first
    match = re.search(r"```(?:sql)?(.*?)```", sql, flags=re.IGNORECASE | re.DOTALL)
    if match:
        sql = match.group(1).strip()
    else:
        # Fallback: remove any leading/trailing single backticks
        sql = re.sub(r"^`+\s*", "", sql)
        sql = re.sub(r"\s*`+$", "", sql)
    
    # Remove stray backticks that Gemini sometimes inserts within SQL
    sql = sql.replace("`", "")
    
    # Strip inline SQL comments (-- comment) to save tokens and prevent parsing issues
    sql = re.sub(r"--[^\n]*", "", sql)

    # Remove any leading/trailing non-SQL lines if we didn't use a code block
    if not match:
        lines = [l for l in sql.split("\n") if l.strip()]
        for i, line in enumerate(lines):
            if line.strip().upper().startswith(("SELECT", "WITH")):
                lines = lines[i:]
                break
        sql = "\n".join(lines).strip()
    else:
        # Just remove empty lines
        sql = "\n".join(l for l in sql.split("\n") if l.strip()).strip()

    # ── Fix missing SELECT keyword (common LLM omission) ─────────
    # The LLM sometimes emits the column list directly, e.g.
    #   DATE_TRUNC('month', ...) AS month, COUNT(*) FROM ...
    # instead of:
    #   SELECT DATE_TRUNC('month', ...) AS month, COUNT(*) FROM ...
    sql_upper = sql.upper().lstrip()
    if not sql_upper.startswith(("SELECT", "WITH")):
        # Only prepend SELECT if the query has a FROM clause
        # (i.e., it looks like a real query, not random text).
        if re.search(r'\bFROM\b', sql_upper):
            sql = "SELECT " + sql

    # ── Fix unbalanced parentheses (common LLM truncation) ───────
    # Count open vs close parens (outside string literals).
    stripped_strings = re.sub(r"'[^']*'", "''", sql)
    depth = 0
    for ch in stripped_strings:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
    # If there are unclosed parens, append the missing closing ones.
    # Only attempt this simple repair; the validator will catch
    # anything more seriously broken.
    if depth > 0:
        sql = sql.rstrip(";").rstrip() + (")" * depth)

    return sql


async def generate_sql(
    question: str,
    conversation_history: list[dict] | None = None,
) -> GeneratedSQL:
    """
    Convert a natural-language question to a PostgreSQL SELECT query.

    Args:
        question: The user's natural-language question.
        conversation_history: Optional list of prior {role, content} turns
                              for multi-turn conversational analytics.

    Returns:
        GeneratedSQL with the SQL string and metadata.
    """
    settings = get_settings()

    # ── Step 1: Schema RAG ───────────────────────────────────────
    relevant_tables = retrieve_relevant_tables(question)
    schema_context = await get_schema_context(relevant_tables)

    # ── Step 2: Glossary RAG ─────────────────────────────────────
    glossary_context = retrieve_business_context(question)

    # ── Step 3: Build system prompt ──────────────────────────────
    system = SYSTEM_PROMPT.format(
        schema_context=schema_context or "Schema not available",
        glossary_context=glossary_context,
    )

    # ── Step 4: Build user message ───────────────────────────────
    if conversation_history:
        history_text = "\n".join(
            f"{msg['role'].upper()}: {msg['content']}"
            for msg in conversation_history[-6:]  # last 3 turns
        )
        user_message = CONVERSATION_PROMPT.format(
            history=history_text,
            question=question,
        )
    else:
        user_message = SIMPLE_PROMPT.format(question=question)

    # ── Step 5: Call LLM ─────────────────────────────────────────
    try:
        raw_sql, model, p_tokens, c_tokens = await _call_llm(
            system=system,
            user_message=user_message,
        )
        sql = _clean_sql(raw_sql)
        logger.info(
            "SQL generated",
            tables=relevant_tables,
            sql_length=len(sql),
            tokens=p_tokens + c_tokens,
        )
        return GeneratedSQL(
            sql=sql,
            tables_used=relevant_tables,
            model=model,
            prompt_tokens=p_tokens,
            completion_tokens=c_tokens,
        )

    except Exception as exc:
        error_msg = str(exc)
        # Sanitize rate-limit errors for user-facing display
        if isinstance(exc, DailyQuotaExhaustedError):
            friendly_error = error_msg  # Already has a friendly message
            logger.warning("SQL generation — daily quota exhausted")
        elif "429" in error_msg or "quota" in error_msg.lower() or re.search(r'\brate[\s_-]?limit', error_msg, re.IGNORECASE):
            friendly_error = (
                "The AI service is temporarily rate-limited. "
                "Please wait a moment and try again."
            )
            logger.warning("SQL generation rate-limited", raw_error=error_msg)
        else:
            friendly_error = error_msg
            logger.error("SQL generation failed", error=error_msg)
        return GeneratedSQL(
            sql="",
            tables_used=relevant_tables,
            model=settings.llm_model,
            error=friendly_error,
        )


async def _call_llm(
    system: str, user_message: str
) -> tuple[str, str, int, int]:
    """
    Dispatch to the configured LLM provider.
    Returns (response_text, model_name, prompt_tokens, completion_tokens).
    """
    settings = get_settings()

    if settings.llm_provider == "openai":
        return await _call_openai(system, user_message)
    elif settings.llm_provider == "anthropic":
        return await _call_anthropic(system, user_message)
    elif settings.llm_provider == "nvidia_nim":
        return await _call_nvidia_nim(system, user_message)
    elif settings.llm_provider == "gemini":
        return await _call_gemini(system, user_message)
    else:
        raise ValueError(f"Unknown LLM provider: {settings.llm_provider}")


async def _call_openai(system: str, user: str) -> tuple[str, str, int, int]:
    from openai import AsyncOpenAI
    settings = get_settings()
    client = AsyncOpenAI(api_key=settings.openai_api_key)

    response = await client.chat.completions.create(
        model=settings.llm_model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0,          # deterministic SQL
        max_tokens=2048,
    )
    text = response.choices[0].message.content or ""
    return (
        text,
        response.model,
        response.usage.prompt_tokens,
        response.usage.completion_tokens,
    )


async def _call_anthropic(system: str, user: str) -> tuple[str, str, int, int]:
    import anthropic
    settings = get_settings()
    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

    response = await client.messages.create(
        model=settings.llm_model or "claude-sonnet-4-20250514",
        system=system,
        messages=[{"role": "user", "content": user}],
        temperature=0,
        max_tokens=2048,
    )
    text = response.content[0].text
    return (
        text,
        response.model,
        response.usage.input_tokens,
        response.usage.output_tokens,
    )


async def _call_nvidia_nim(system: str, user: str) -> tuple[str, str, int, int]:
    from openai import AsyncOpenAI
    settings = get_settings()
    client = AsyncOpenAI(
        api_key=settings.nvidia_api_key,
        base_url=settings.nvidia_base_url,
    )

    response = await client.chat.completions.create(
        model=settings.llm_model or "meta/llama-3.1-70b-instruct",
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0,
        max_tokens=2048,
    )
    text = response.choices[0].message.content or ""
    return (
        text,
        response.model,
        response.usage.prompt_tokens if response.usage else 0,
        response.usage.completion_tokens if response.usage else 0,
    )


class DailyQuotaExhaustedError(Exception):
    """Raised when the Gemini free-tier daily quota is exhausted. Do NOT retry."""
    pass


def _should_retry_gemini(retry_state):
    """Retry on all exceptions EXCEPT DailyQuotaExhaustedError."""
    exc = retry_state.outcome.exception()
    if exc is None:
        return False
    return not isinstance(exc, DailyQuotaExhaustedError)


@retry(
    retry=_should_retry_gemini,
    wait=wait_exponential(multiplier=1, min=4, max=30),
    stop=stop_after_attempt(2),
    reraise=True,
)
async def _call_gemini(system: str, user: str) -> tuple[str, str, int, int]:
    import google.generativeai as genai
    settings = get_settings()

    # ── Check cache first ────────────────────────────────────
    cached = llm_cache.get(system, user)
    if cached is not None:
        logger.info("SQL generation served from cache")
        return tuple(cached)

    # ── Rate limit before calling API ────────────────────────
    await rate_limiter.acquire()

    genai.configure(api_key=settings.gemini_api_key)

    model = genai.GenerativeModel(
        model_name=settings.llm_model or "gemini-3.5-flash",
        system_instruction=system,
        generation_config=genai.GenerationConfig(
            temperature=0,
            max_output_tokens=2048,
        ),
    )

    try:
        response = model.generate_content(user)
    except Exception as exc:
        exc_str = str(exc)
        if "429" in exc_str or "quota" in exc_str.lower():
            # Daily quota exhausted → fail immediately, don't retry
            if "free_tier" in exc_str.lower() or "per" in exc_str.lower() and "day" in exc_str.lower():
                logger.error("Gemini daily quota exhausted — not retrying")
                raise DailyQuotaExhaustedError(
                    "The AI service's daily free-tier quota has been exhausted. "
                    "Please try again tomorrow or upgrade your API plan."
                )
            # Transient per-minute rate limit → let tenacity retry
            logger.warning("Gemini transient rate limit, will retry")
        raise

    text = response.text or ""

    # Gemini returns token counts in usage_metadata
    p_tokens = getattr(response.usage_metadata, "prompt_token_count", 0)
    c_tokens = getattr(response.usage_metadata, "candidates_token_count", 0)

    result = (text, settings.llm_model or "gemini-3.5-flash", p_tokens, c_tokens)

    # ── Store in cache ───────────────────────────────────────
    llm_cache.put(system, user, list(result))

    return result