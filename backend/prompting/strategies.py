"""Concrete prompt strategies.

Each class constructs a prompt tailored to a different level of guidance,
from zero-shot (maximum LLM freedom) to execution-feedback (maximum context).

The JSON response schema is defined once and shared across strategies.
"""
from __future__ import annotations

from typing import List

from backend.models import Strategy
from backend.prompting.base_strategy import BaseStrategy, BuiltPrompt, PromptContext

# ---------------------------------------------------------------------------
# Shared fragments
# ---------------------------------------------------------------------------

RESPONSE_SCHEMA = """\
Respond with a JSON object containing EXACTLY these keys:
{
  "optimized_sql": "<your optimised SQL query>",
  "reasoning": "<brief explanation of changes and why they help>",
  "changes": ["<change 1>", "<change 2>", ...]
}
Return ONLY the JSON object, no markdown fences, no extra text."""

SYSTEM_BASE = """\
You are an expert PostgreSQL performance engineer.
Your task is to rewrite a SQL query so it runs faster while returning EXACTLY the same result set.

RULES:
- The optimised query MUST be semantically equivalent (same rows, same columns, same order if ORDER BY present).
- Do NOT add, remove, or reorder output columns.
- Do NOT change the result set cardinality.
- You may restructure JOINs, rewrite subqueries, add or remove CTEs, change join order, etc.
- Do NOT use PostgreSQL-specific hints that do not exist (e.g., /*+ ... */). PostgreSQL has no hint syntax.
- If you believe the query is already optimal, return it unchanged and explain why.
"""

FEW_SHOT_EXAMPLES = [
    {
        "original": "SELECT * FROM orders WHERE customer_id IN (SELECT customer_id FROM customer WHERE c_segment = 'BUILDING')",
        "optimized": "SELECT o.* FROM orders o JOIN customer c ON o.customer_id = c.c_custkey WHERE c.c_segment = 'BUILDING'",
        "reasoning": "Replaced IN-subquery with an explicit JOIN. The planner often handles a JOIN more efficiently because it can choose hash/merge join strategies, whereas IN may force a semi-join or repeated subplan evaluation.",
    },
    {
        "original": "SELECT DISTINCT p_name FROM product WHERE p_partkey IN (SELECT l_partkey FROM lineitem WHERE l_quantity > 30) ORDER BY p_name",
        "optimized": "SELECT p.p_name FROM product p WHERE EXISTS (SELECT 1 FROM lineitem l WHERE l.l_partkey = p.p_partkey AND l.l_quantity > 30) ORDER BY p.p_name",
        "reasoning": "Converted IN to EXISTS with a correlated subquery. EXISTS can short-circuit after finding the first match, and DISTINCT is no longer needed since EXISTS naturally de-duplicates.",
    },
]


def _fmt_examples() -> str:
    parts: List[str] = []
    for i, ex in enumerate(FEW_SHOT_EXAMPLES, 1):
        parts.append(
            f"Example {i}:\n"
            f"Original:  {ex['original']}\n"
            f"Optimised: {ex['optimized']}\n"
            f"Reasoning: {ex['reasoning']}"
        )
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# 1. Zero-shot
# ---------------------------------------------------------------------------


class ZeroShotStrategy(BaseStrategy):
    name = Strategy.ZERO_SHOT

    def build(self, ctx: PromptContext) -> BuiltPrompt:
        user = (
            f"Original SQL:\n{ctx.original_sql}\n\n"
            f"Database schema:\n{ctx.schema_text}\n\n"
            f"Current execution plan:\n{ctx.plan_text}\n\n"
            f"{RESPONSE_SCHEMA}"
        )
        return BuiltPrompt(
            strategy=self.name,
            system_message=SYSTEM_BASE,
            user_message=user,
        )


# ---------------------------------------------------------------------------
# 2. Few-shot
# ---------------------------------------------------------------------------


class FewShotStrategy(BaseStrategy):
    name = Strategy.FEW_SHOT

    def build(self, ctx: PromptContext) -> BuiltPrompt:
        system = (
            f"{SYSTEM_BASE}\n"
            f"Here are examples of successful optimisations:\n\n{_fmt_examples()}"
        )
        user = (
            f"Original SQL:\n{ctx.original_sql}\n\n"
            f"Database schema:\n{ctx.schema_text}\n\n"
            f"Current execution plan:\n{ctx.plan_text}\n\n"
            f"{RESPONSE_SCHEMA}"
        )
        return BuiltPrompt(strategy=self.name, system_message=system, user_message=user)


# ---------------------------------------------------------------------------
# 3. Constraint-based
# ---------------------------------------------------------------------------


class ConstraintBasedStrategy(BaseStrategy):
    name = Strategy.CONSTRAINT_BASED

    def build(self, ctx: PromptContext) -> BuiltPrompt:
        constraints = self._derive_constraints(ctx)
        system = (
            f"{SYSTEM_BASE}\n"
            "ADDITIONAL CONSTRAINTS for this query:\n" + "\n".join(f"- {c}" for c in constraints)
        )
        user = (
            f"Original SQL:\n{ctx.original_sql}\n\n"
            f"Database schema:\n{ctx.schema_text}\n\n"
            f"Current execution plan:\n{ctx.plan_text}\n\n"
            f"Complexity: {ctx.complexity.level.value} (score {ctx.complexity.score})\n"
            f"Reasons: {', '.join(ctx.complexity.reasons)}\n\n"
            f"{RESPONSE_SCHEMA}"
        )
        return BuiltPrompt(strategy=self.name, system_message=system, user_message=user, metadata={"constraints": constraints})

    @staticmethod
    def _derive_constraints(ctx: PromptContext) -> List[str]:
        f = ctx.complexity.features
        c: List[str] = []
        if f.correlated_subquery:
            c.append("Try to decorrelate correlated subqueries into JOINs or lateral subqueries.")
        if f.subqueries > 1:
            c.append("Consider merging nested subqueries or converting to CTEs for clarity and plan reuse.")
        if f.joins >= 3:
            c.append("Re-evaluate join order. Place the most selective join first if possible.")
        if f.having:
            c.append("Check if HAVING conditions can be moved to WHERE (before aggregation) for early filtering.")
        if f.distinct and f.joins > 0:
            c.append("DISTINCT with joins may indicate a semi-join pattern — consider EXISTS or IN instead.")
        if f.window_functions:
            c.append("Window functions are expensive; ensure partitioning columns are indexed.")
        if f.in_subquery:
            c.append("IN-subqueries may benefit from conversion to EXISTS (short-circuit) or JOIN (hash/merge).")
        if "Sequential scan" in (ctx.plan_text or "").lower() or "seq scan" in (ctx.plan_text or "").lower():
            c.append("Sequential scans detected — consider rewriting predicates to enable index usage.")
        if not c:
            c.append("General: look for redundant sorts, unnecessary columns, or predicate push-down opportunities.")
        return c


# ---------------------------------------------------------------------------
# 4. Few-shot + Constraint (combined)
# ---------------------------------------------------------------------------


class FewShotConstraintStrategy(BaseStrategy):
    name = Strategy.FEW_SHOT_CONSTRAINT

    def build(self, ctx: PromptContext) -> BuiltPrompt:
        constraints = ConstraintBasedStrategy._derive_constraints(ctx)
        system = (
            f"{SYSTEM_BASE}\n"
            f"Here are examples of successful optimisations:\n\n{_fmt_examples()}\n\n"
            "ADDITIONAL CONSTRAINTS for this query:\n" + "\n".join(f"- {c}" for c in constraints)
        )
        user = (
            f"Original SQL:\n{ctx.original_sql}\n\n"
            f"Database schema:\n{ctx.schema_text}\n\n"
            f"Current execution plan:\n{ctx.plan_text}\n\n"
            f"Complexity: {ctx.complexity.level.value} (score {ctx.complexity.score})\n\n"
            f"{RESPONSE_SCHEMA}"
        )
        return BuiltPrompt(strategy=self.name, system_message=system, user_message=user, metadata={"constraints": constraints})


# ---------------------------------------------------------------------------
# 5. Self-refinement
# ---------------------------------------------------------------------------


class SelfRefinementStrategy(BaseStrategy):
    name = Strategy.SELF_REFINEMENT

    def build(self, ctx: PromptContext) -> BuiltPrompt:
        system = (
            f"{SYSTEM_BASE}\n"
            "After producing your optimised query, critically review it:\n"
            "1. Verify semantic equivalence (same columns, same rows, same order).\n"
            "2. Check for missing predicates or join conditions.\n"
            "3. Consider whether the planner can use indexes with your rewrite.\n"
            "4. If you find issues, correct them before responding.\n"
        )
        user_parts = [
            f"Original SQL:\n{ctx.original_sql}\n",
            f"Database schema:\n{ctx.schema_text}\n",
            f"Current execution plan:\n{ctx.plan_text}\n",
        ]
        if ctx.previous_sql and ctx.previous_errors:
            user_parts.append(
                f"Your previous attempt:\n{ctx.previous_sql}\n"
                f"Issues found: {'; '.join(ctx.previous_errors)}\n"
                "Please fix these issues in your new attempt.\n"
            )
        user_parts.append(RESPONSE_SCHEMA)
        return BuiltPrompt(strategy=self.name, system_message=system, user_message="\n".join(user_parts))


# ---------------------------------------------------------------------------
# 6. Execution-feedback
# ---------------------------------------------------------------------------


class ExecutionFeedbackStrategy(BaseStrategy):
    name = Strategy.EXECUTION_FEEDBACK

    def build(self, ctx: PromptContext) -> BuiltPrompt:
        system = (
            f"{SYSTEM_BASE}\n"
            "You are receiving execution feedback (actual benchmark results) from a previous "
            "optimisation attempt. Use this data to make a BETTER optimisation.\n"
            "Focus on:\n"
            "- Nodes with high actual time vs estimated time\n"
            "- Sequential scans that could become index scans\n"
            "- Join strategies that could be improved\n"
            "- Buffer usage patterns (high shared read = cold cache)\n"
        )
        user_parts = [
            f"Original SQL:\n{ctx.original_sql}\n",
            f"Database schema:\n{ctx.schema_text}\n",
            f"Original execution plan:\n{ctx.plan_text}\n",
        ]
        if ctx.previous_sql:
            user_parts.append(f"Previous optimised SQL:\n{ctx.previous_sql}\n")
        if ctx.execution_feedback:
            user_parts.append(f"Execution feedback from previous attempt:\n{ctx.execution_feedback}\n")
        if ctx.previous_errors:
            user_parts.append(f"Issues found in previous attempt: {'; '.join(ctx.previous_errors)}\n")
        user_parts.append(RESPONSE_SCHEMA)
        return BuiltPrompt(strategy=self.name, system_message=system, user_message="\n".join(user_parts))


# ---------------------------------------------------------------------------
# 7. Correction (used by the feedback loop for syntax/safety fixes)
# ---------------------------------------------------------------------------


class CorrectionStrategy(BaseStrategy):
    """Lightweight prompt focused on fixing a specific error, not re-optimising."""

    name = Strategy.CORRECTION

    def build(self, ctx: PromptContext) -> BuiltPrompt:
        system = (
            "You are a PostgreSQL expert. A previously generated SQL query has errors.\n"
            "Fix ONLY the errors described below. Do NOT change the optimisation approach.\n"
            "The fixed query must still be semantically equivalent to the original.\n"
        )
        user = (
            f"Original SQL:\n{ctx.original_sql}\n\n"
            f"Broken optimised SQL:\n{ctx.previous_sql}\n\n"
            f"Errors:\n{chr(10).join('- ' + e for e in ctx.previous_errors)}\n\n"
            f"Database schema:\n{ctx.schema_text}\n\n"
            f"{RESPONSE_SCHEMA}"
        )
        return BuiltPrompt(strategy=self.name, system_message=system, user_message=user)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

STRATEGY_MAP = {
    Strategy.ZERO_SHOT: ZeroShotStrategy,
    Strategy.FEW_SHOT: FewShotStrategy,
    Strategy.CONSTRAINT_BASED: ConstraintBasedStrategy,
    Strategy.FEW_SHOT_CONSTRAINT: FewShotConstraintStrategy,
    Strategy.SELF_REFINEMENT: SelfRefinementStrategy,
    Strategy.EXECUTION_FEEDBACK: ExecutionFeedbackStrategy,
    Strategy.CORRECTION: CorrectionStrategy,
}


def get_strategy(name: Strategy) -> BaseStrategy:
    cls = STRATEGY_MAP.get(name)
    if cls is None:
        raise ValueError(f"Unknown strategy: {name}")
    return cls()
