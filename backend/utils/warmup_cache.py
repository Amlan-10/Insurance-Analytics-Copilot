"""
Demo Cache Warm-Up Script.

Run this BEFORE your project demonstration to pre-cache LLM responses
for common demo questions. This ensures zero API calls during the demo
itself, completely eliminating 429 rate-limit errors.

Usage:
    python -m backend.utils.warmup_cache

The script sends each demo question through the full pipeline once,
caching the LLM responses. Subsequent identical questions will be
served from cache with zero latency.
"""
import asyncio
import sys
import time

# ── Demo questions to pre-cache ──────────────────────────────────────
# Add your planned demo questions here. Each one will make 2 API calls
# (SQL generation + insight generation) on first run, then be cached.

DEMO_QUESTIONS = [
    "Show total premium collected by product type",
    "What is the claim settlement ratio by branch?",
    "Show me the top 10 agents by premium collected",
    "What is the premium leakage trend over the last 6 months?",
    "Compare motor and health insurance claims this quarter",
    "Show lapsed policies by region",
    "What is the average claim amount by policy type?",
    "Show monthly premium collection trend for the current financial year",
    "Which branches have the highest claim rejection rate?",
    "Show me policy renewal rate by product category",
]


async def warmup():
    """Run each demo question through the pipeline to populate cache."""
    from backend.utils.llm_cache import llm_cache

    print("\n" + "=" * 60)
    print("  🔥 Insurance Copilot — Demo Cache Warm-Up")
    print("=" * 60)
    print(f"\n  Questions to warm up: {len(DEMO_QUESTIONS)}")
    print(f"  Current cache entries: {llm_cache.stats['entries']}")
    print()

    for i, question in enumerate(DEMO_QUESTIONS, 1):
        print(f"  [{i}/{len(DEMO_QUESTIONS)}] {question[:60]}...")
        start = time.time()

        try:
            # Import here to avoid circular imports at module level
            from backend.core.sql_generator import generate_sql
            result = await generate_sql(question=question)

            if result.success:
                print(f"    ✅ SQL generated ({time.time() - start:.1f}s)")

                # Also warm up insight generation if we can execute
                try:
                    from backend.db.executor import execute_query
                    from backend.core.insight_generator import generate_insights

                    query_result = await execute_query(result.sql)
                    if query_result.success:
                        await generate_insights(
                            question=question,
                            sql=result.sql,
                            result=query_result,
                        )
                        print(f"    ✅ Insights cached ({time.time() - start:.1f}s)")
                    else:
                        print(f"    ⚠️  Query execution failed (SQL cached, insights skipped)")
                except Exception as exc:
                    print(f"    ⚠️  Insight caching skipped: {str(exc)[:60]}")
            else:
                print(f"    ❌ Failed: {result.error[:60] if result.error else 'Unknown'}")

        except Exception as exc:
            print(f"    ❌ Error: {str(exc)[:80]}")

        # Small delay between questions to respect rate limits
        if i < len(DEMO_QUESTIONS):
            await asyncio.sleep(3)

    print(f"\n  Cache stats after warm-up: {llm_cache.stats}")
    print("  ✅ Warm-up complete! Demo questions will now be served from cache.")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    asyncio.run(warmup())
