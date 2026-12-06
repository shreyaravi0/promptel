"""Tests for complexity analyser."""
from backend.models import Complexity, QueryFeatures
from backend.analyzer.complexity_analyzer import compute_complexity


def _features(**kw) -> QueryFeatures:
    defaults = dict(
        tables=["t"], columns=["a"], n_joins=0, n_subqueries=0,
        aggregates=False, group_by=False, having=False, distinct=False,
        order_by=False, limit=False, window_functions=False, cte=False,
        union_or_set_op=False, case_expression=False,
        exists_clause=False, in_subquery=False, correlated_subquery=False,
    )
    defaults.update(kw)
    return QueryFeatures(**defaults)


def test_simple_query():
    f = _features(tables=["orders"])
    result = compute_complexity(f)
    assert result.level == Complexity.SIMPLE
    assert result.score < 3


def test_moderate_query():
    f = _features(tables=["orders", "customer"], n_joins=2, aggregates=True, group_by=True)
    result = compute_complexity(f)
    assert result.level == Complexity.MODERATE


def test_complex_query():
    f = _features(
        tables=["a", "b", "c", "d", "e"],
        n_joins=4, n_subqueries=2, having=True,
        window_functions=True, correlated_subquery=True,
    )
    result = compute_complexity(f)
    assert result.level == Complexity.COMPLEX
    assert result.score > 8


def test_breakdown_not_empty():
    f = _features(tables=["orders", "customer"], n_joins=1)
    result = compute_complexity(f)
    assert len(result.breakdown) > 0
