"""Rule-based complexity classification: SIMPLE / MODERATE / COMPLEX.

Each feature contributes a score. Boundaries and weights are configurable
for ablation studies. The breakdown is stored in ``ComplexityResult`` for
the experiment log and the dashboard.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from backend.models import Complexity, ComplexityResult, QueryFeatures
from backend.utils.logger import get_logger

log = get_logger("complexity")

# Default scoring weights
DEFAULT_WEIGHTS: Dict[str, float] = {
    "tables_2":          0,    # 1 table
    "tables_3_4":        2,    # 2–3 tables
    "tables_5_plus":     4,    # 4+ tables
    "joins":             1.5,  # per join
    "subqueries":        2.5,  # per subquery
    "aggregates":        1,
    "group_by":          1,
    "having":            2,
    "distinct":          0.5,
    "window_functions":  3,
    "cte":               2,
    "union_or_set_op":   2,
    "case_expression":   1,
    "exists_clause":     2,
    "in_subquery":       1.5,
    "correlated_subquery": 4,
}

DEFAULT_THRESHOLDS: Tuple[float, float] = (3.0, 8.0)  # SIMPLE < 3, MODERATE 3–8, COMPLEX > 8


def compute_complexity(
    features: QueryFeatures,
    weights: Dict[str, float] | None = None,
    thresholds: Tuple[float, float] | None = None,
) -> ComplexityResult:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    lo, hi = thresholds or DEFAULT_THRESHOLDS

    score = 0.0
    breakdown: List[str] = []
    reasons: List[str] = []

    # Table count tiers
    n_tables = len(features.tables)
    if n_tables <= 1:
        pass  # no contribution
    elif n_tables <= 3:
        s = w["tables_3_4"]
        score += s
        breakdown.append(f"tables({n_tables})={s}")
    else:
        s = w["tables_5_plus"]
        score += s
        breakdown.append(f"tables({n_tables})={s}")

    # Joins
    if features.n_joins > 0:
        s = features.n_joins * w["joins"]
        score += s
        breakdown.append(f"joins({features.n_joins})={s}")
        if features.n_joins >= 3:
            reasons.append(f"{features.n_joins} joins")

    # Subqueries
    if features.n_subqueries > 0:
        s = features.n_subqueries * w["subqueries"]
        score += s
        breakdown.append(f"subqueries({features.n_subqueries})={s}")
        reasons.append(f"{features.n_subqueries} subquer{'y' if features.n_subqueries == 1 else 'ies'}")

    # Boolean features
    for attr in (
        "aggregates", "group_by", "having", "distinct",
        "window_functions", "cte", "union_or_set_op",
        "case_expression", "exists_clause", "in_subquery",
        "correlated_subquery",
    ):
        val = getattr(features, attr)
        if val:
            s = w[attr]
            score += s
            breakdown.append(f"{attr}={s}")
            if s >= 2:
                reasons.append(attr.replace("_", " "))

    # Classify
    if score < lo:
        level = Complexity.SIMPLE
    elif score <= hi:
        level = Complexity.MODERATE
    else:
        level = Complexity.COMPLEX

    if not reasons:
        reasons.append("straightforward query" if level == Complexity.SIMPLE else "moderate feature set")

    return ComplexityResult(
        level=level,
        score=round(score, 2),
        breakdown=breakdown,
        reasons=reasons,
        features=features,
    )
