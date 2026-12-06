"""SQL generation: strategy → prompt → LLM → parsed response.

Ties together the prompting strategies and the LLM provider, returning a
structured ``GenerationResult`` with the optimised SQL, reasoning, and usage.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.llm.provider import LLMConfig, LLMResponse, call_llm
from backend.models import Strategy, UsageStats
from backend.prompting.base_strategy import BuiltPrompt, PromptContext
from backend.prompting.strategies import get_strategy
from backend.utils.logger import get_logger
from backend.utils.sql_utils import extract_json_object

log = get_logger("generator")


@dataclass
class GenerationResult:
    optimized_sql: str
    reasoning: str = ""
    changes: List[str] = field(default_factory=list)
    strategy: Strategy = Strategy.ZERO_SHOT
    llm_response: Optional[LLMResponse] = None
    parse_error: Optional[str] = None
    usage: UsageStats = field(default_factory=UsageStats)


def generate_candidate(
    llm_cfg: LLMConfig,
    ctx: PromptContext,
    strategy: Strategy,
) -> GenerationResult:
    """Build the prompt via the strategy, call the LLM, parse the JSON response."""
    strat = get_strategy(strategy)
    prompt: BuiltPrompt = strat.build(ctx)

    result = GenerationResult(optimized_sql="", strategy=strategy)

    try:
        resp = call_llm(llm_cfg, prompt.system_message, prompt.user_message)
    except Exception as exc:
        log.error("LLM call failed: %s", exc)
        result.parse_error = f"LLM call failed: {type(exc).__name__}: {str(exc)[:200]}"
        result.usage = UsageStats(llm_calls=1, failed_calls=1)
        return result

    result.llm_response = resp
    result.usage = UsageStats(
        llm_calls=1,
        prompt_tokens=resp.prompt_tokens,
        completion_tokens=resp.completion_tokens,
        total_tokens=resp.prompt_tokens + resp.completion_tokens,
    )

    # Parse the JSON response
    content = resp.content.strip()
    parsed = extract_json_object(content)
    if parsed is None:
        log.warning("Could not extract JSON from LLM response (len=%d)", len(content))
        # Try to use the raw content as SQL if it looks like a query
        if content.upper().lstrip().startswith("SELECT"):
            result.optimized_sql = content
            result.reasoning = "(raw SQL returned — no JSON wrapper)"
            result.parse_error = "Response was raw SQL, not JSON"
        else:
            result.parse_error = "Could not parse JSON from LLM response"
        return result

    result.optimized_sql = parsed.get("optimized_sql", "").strip()
    result.reasoning = parsed.get("reasoning", "")
    result.changes = parsed.get("changes", [])

    if not result.optimized_sql:
        result.parse_error = "JSON parsed but 'optimized_sql' was empty"

    return result
