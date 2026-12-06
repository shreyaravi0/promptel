"""Tests for the adaptive strategy selector."""
from backend.models import Complexity, ComplexityResult, QueryFeatures, Strategy
from backend.prompting.adaptive_selector import select_strategy
from config import AdaptiveConfig


def _complexity(level: Complexity, score: float = 5.0, **feat_kw) -> ComplexityResult:
    defaults = dict(
        tables=["t"], columns=[], n_joins=0, n_subqueries=0,
        aggregates=False, group_by=False, having=False, distinct=False,
        order_by=False, limit=False, window_functions=False, cte=False,
        union_or_set_op=False, case_expression=False,
        exists_clause=False, in_subquery=False, correlated_subquery=False,
    )
    defaults.update(feat_kw)
    features = QueryFeatures(**defaults)
    return ComplexityResult(level=level, score=score, breakdown=[], reasons=["test"], features=features)


def test_simple_maps_to_zero_shot():
    cfg = AdaptiveConfig()
    cx = _complexity(Complexity.SIMPLE, 1.0)
    d = select_strategy(cx, iteration=0, cfg=cfg)
    assert d.strategy == Strategy.ZERO_SHOT


def test_moderate_maps_to_few_shot():
    cfg = AdaptiveConfig()
    cx = _complexity(Complexity.MODERATE, 5.0)
    d = select_strategy(cx, iteration=0, cfg=cfg)
    assert d.strategy == Strategy.FEW_SHOT


def test_complex_maps_to_few_shot_constraint():
    cfg = AdaptiveConfig()
    cx = _complexity(Complexity.COMPLEX, 12.0)
    d = select_strategy(cx, iteration=0, cfg=cfg)
    assert d.strategy == Strategy.FEW_SHOT_CONSTRAINT


def test_correlated_upgrades_to_constraint():
    cfg = AdaptiveConfig()
    cx = _complexity(Complexity.MODERATE, 5.0, correlated_subquery=True)
    d = select_strategy(cx, iteration=0, cfg=cfg)
    assert d.strategy == Strategy.FEW_SHOT_CONSTRAINT


def test_iteration_1_with_benchmark_uses_execution_feedback():
    cfg = AdaptiveConfig()
    cx = _complexity(Complexity.MODERATE, 5.0)
    d = select_strategy(cx, iteration=1, cfg=cfg, had_benchmark=True)
    assert d.strategy == Strategy.EXECUTION_FEEDBACK


def test_iteration_1_with_errors_uses_self_refinement():
    cfg = AdaptiveConfig()
    cx = _complexity(Complexity.MODERATE, 5.0)
    d = select_strategy(cx, iteration=1, cfg=cfg, had_errors=True)
    assert d.strategy == Strategy.SELF_REFINEMENT


def test_ablation_disable_execution_feedback():
    cfg = AdaptiveConfig(use_execution_feedback=False)
    cx = _complexity(Complexity.MODERATE, 5.0)
    d = select_strategy(cx, iteration=1, cfg=cfg, had_benchmark=True)
    assert d.strategy != Strategy.EXECUTION_FEEDBACK
