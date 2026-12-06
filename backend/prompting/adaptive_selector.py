"""Adaptive strategy selector — rule-based, deterministic, and ablation-friendly.

The selector maps (complexity, iteration, features) → Strategy using rules
configured in ``AdaptiveConfig``. Every decision is logged as a
``StrategyDecision`` for the experiment record and the dashboard.
"""
from __future__ import annotations

from typing import List, Optional

from backend.models import (
    Complexity,
    ComplexityResult,
    QueryFeatures,
    Strategy,
    StrategyDecision,
)
from config import AdaptiveConfig


def select_strategy(
    complexity: ComplexityResult,
    iteration: int,
    cfg: AdaptiveConfig,
    had_errors: bool = False,
    had_benchmark: bool = False,
) -> StrategyDecision:
    """Choose the strategy for this iteration.

    Decision cascade (first matching rule wins):
    1. ``iteration == 0`` and there are errors from a previous LLM reply → CORRECTION
    2. ``iteration > 0`` and benchmark data available and ``use_execution_feedback`` → EXECUTION_FEEDBACK
    3. ``iteration > 0`` and previous errors exist and ``use_self_refinement`` → SELF_REFINEMENT
    4. ``iteration == 0`` → lookup ``complexity_strategy[complexity.level]``
    5. Fallback → FEW_SHOT (safe default)
    """
    features = complexity.features
    rules_tried: List[str] = []

    # Rule 1: correction path
    if had_errors and iteration == 0:
        return StrategyDecision(
            iteration=iteration,
            strategy=Strategy.CORRECTION,
            rule="correction_on_error",
            reason="Previous LLM output had errors; asking for a targeted fix.",
            influencing_features=[],
        )

    # Rule 2: execution-feedback refinement
    if iteration > 0 and had_benchmark and cfg.use_execution_feedback:
        rules_tried.append("execution_feedback")
        return StrategyDecision(
            iteration=iteration,
            strategy=Strategy.EXECUTION_FEEDBACK,
            rule="execution_feedback_refinement",
            reason=f"Iteration {iteration}: benchmark data available; using execution feedback.",
            influencing_features=["benchmark_available"],
        )

    # Rule 3: self-refinement on errors
    if iteration > 0 and had_errors and cfg.use_self_refinement:
        rules_tried.append("self_refinement")
        return StrategyDecision(
            iteration=iteration,
            strategy=Strategy.SELF_REFINEMENT,
            rule="self_refinement_on_error",
            reason=f"Iteration {iteration}: previous candidate had errors; self-refining.",
            influencing_features=["previous_errors"],
        )

    # Rule 4: first-attempt strategy from complexity mapping
    if iteration == 0:
        level = complexity.level
        strategy_name = cfg.complexity_strategy.get(level.value)
        if strategy_name:
            try:
                strat = Strategy(strategy_name)
            except ValueError:
                strat = Strategy.FEW_SHOT
            reason_parts = [f"Complexity={level.value} (score {complexity.score})"]
            inf_features: List[str] = []

            # Feature-based upgrades
            if features.correlated_subquery and cfg.correlated_to_constraint:
                if strat in (Strategy.ZERO_SHOT, Strategy.FEW_SHOT):
                    strat = Strategy.FEW_SHOT_CONSTRAINT
                    reason_parts.append("Upgraded: correlated subquery detected")
                    inf_features.append("correlated_subquery")
            if features.window_functions and cfg.window_to_constraint:
                if strat in (Strategy.ZERO_SHOT, Strategy.FEW_SHOT):
                    strat = Strategy.CONSTRAINT_BASED
                    reason_parts.append("Upgraded: window functions detected")
                    inf_features.append("window_functions")

            return StrategyDecision(
                iteration=iteration,
                strategy=strat,
                rule=f"complexity_map_{level.value}",
                reason="; ".join(reason_parts),
                influencing_features=inf_features,
            )

    # Rule 5: later iterations without specific triggers → self-refinement or few-shot
    if iteration > 0:
        if cfg.use_self_refinement:
            return StrategyDecision(
                iteration=iteration,
                strategy=Strategy.SELF_REFINEMENT,
                rule="default_refinement",
                reason=f"Iteration {iteration}: default to self-refinement.",
                influencing_features=[],
            )

    # Fallback
    return StrategyDecision(
        iteration=iteration,
        strategy=Strategy.FEW_SHOT,
        rule="fallback",
        reason="No specific rule matched; falling back to few-shot.",
        influencing_features=[],
    )
