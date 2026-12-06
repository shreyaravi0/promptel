"""Tests for prompt strategies."""
from backend.models import Complexity, ComplexityResult, QueryFeatures, Strategy
from backend.prompting.base_strategy import PromptContext
from backend.prompting.strategies import get_strategy, STRATEGY_MAP, RESPONSE_SCHEMA


def _dummy_context() -> PromptContext:
    features = QueryFeatures(
        tables=["orders"], columns=["total"], n_joins=0, n_subqueries=0,
        aggregates=False, group_by=False, having=False, distinct=False,
        order_by=False, limit=False, window_functions=False, cte=False,
        union_or_set_op=False, case_expression=False,
        exists_clause=False, in_subquery=False, correlated_subquery=False,
    )
    complexity = ComplexityResult(
        level=Complexity.SIMPLE, score=1.0,
        breakdown=["tables(1)=0"], reasons=["straightforward query"],
        features=features,
    )
    return PromptContext(
        original_sql="SELECT * FROM orders WHERE total > 100",
        schema_text="TABLE orders (~50000 rows)\n  total numeric",
        plan_text="Estimated cost: 1200.0\nSequential scans: orders",
        complexity=complexity,
    )


def test_all_strategies_build():
    ctx = _dummy_context()
    for strategy_enum in STRATEGY_MAP:
        strat = get_strategy(strategy_enum)
        prompt = strat.build(ctx)
        assert prompt.system_message
        assert prompt.user_message
        assert prompt.strategy == strategy_enum
        assert RESPONSE_SCHEMA[:20] in prompt.user_message or strategy_enum == Strategy.CORRECTION


def test_few_shot_has_examples():
    strat = get_strategy(Strategy.FEW_SHOT)
    prompt = strat.build(_dummy_context())
    assert "Example 1" in prompt.system_message


def test_constraint_generates_constraints():
    features = QueryFeatures(
        tables=["a", "b"], columns=["x"], n_joins=1, n_subqueries=1,
        aggregates=False, group_by=False, having=True, distinct=True,
        order_by=False, limit=False, window_functions=False, cte=False,
        union_or_set_op=False, case_expression=False,
        exists_clause=False, in_subquery=True, correlated_subquery=True,
    )
    complexity = ComplexityResult(
        level=Complexity.COMPLEX, score=15, breakdown=[], reasons=["complex"],
        features=features,
    )
    ctx = PromptContext(
        original_sql="SELECT ...",
        schema_text="...",
        plan_text="...",
        complexity=complexity,
    )
    strat = get_strategy(Strategy.CONSTRAINT_BASED)
    prompt = strat.build(ctx)
    assert "decorrelate" in prompt.system_message.lower() or "constraint" in prompt.system_message.lower()


def test_execution_feedback_includes_feedback():
    ctx = _dummy_context()
    ctx.previous_sql = "SELECT * FROM orders WHERE total > 100"
    ctx.execution_feedback = "Seq Scan on orders, actual time=50ms"
    strat = get_strategy(Strategy.EXECUTION_FEEDBACK)
    prompt = strat.build(ctx)
    assert "Seq Scan" in prompt.user_message
