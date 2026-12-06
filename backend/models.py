"""Shared data models used across the PromptOpt backend.

Plain dataclasses are used for internal results (cheap, easy to serialise);
Pydantic is used where external data is validated (LLM output, DB config).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class Strategy(str, Enum):
    """Prompt engineering strategies. ``FEW_SHOT_CONSTRAINT`` is the combination of B + C."""

    ZERO_SHOT = "zero_shot"
    FEW_SHOT = "few_shot"
    CONSTRAINT_BASED = "constraint_based"
    FEW_SHOT_CONSTRAINT = "few_shot_constraint"
    SELF_REFINEMENT = "self_refinement"
    EXECUTION_FEEDBACK = "execution_feedback"
    CORRECTION = "correction"


# Run modes shown to users: the five fixed strategies plus the adaptive selector.
ADAPTIVE_MODE = "adaptive"
FIXED_MODES: List[str] = [
    Strategy.ZERO_SHOT.value,
    Strategy.FEW_SHOT.value,
    Strategy.CONSTRAINT_BASED.value,
    Strategy.SELF_REFINEMENT.value,
    Strategy.EXECUTION_FEEDBACK.value,
]
ALL_MODES: List[str] = FIXED_MODES + [ADAPTIVE_MODE]

MODE_LABELS: Dict[str, str] = {
    "zero_shot": "A. Zero-shot",
    "few_shot": "B. Few-shot",
    "constraint_based": "C. Constraint-based",
    "self_refinement": "D. Self-refinement",
    "execution_feedback": "E. Execution-feedback",
    "adaptive": "Adaptive (rule-based selector)",
    "few_shot_constraint": "B+C. Few-shot + constraints",
    "correction": "Correction",
}


class Complexity(str, Enum):
    SIMPLE = "SIMPLE"
    MODERATE = "MODERATE"
    COMPLEX = "COMPLEX"


class Status(str, Enum):
    """Validation status vocabulary shared by safety, syntax, semantic and benchmark checks."""

    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    INCONCLUSIVE = "INCONCLUSIVE"
    SKIPPED = "SKIPPED"


@dataclass
class QueryFeatures:
    """Deterministic structural features extracted from the SQL AST."""

    tables: List[str] = field(default_factory=list)
    columns: List[str] = field(default_factory=list)
    n_joins: int = 0
    join_types: List[str] = field(default_factory=list)
    n_subqueries: int = 0
    subquery_kinds: List[str] = field(default_factory=list)
    aggregates: bool = False
    aggregate_names: List[str] = field(default_factory=list)
    group_by: bool = False
    having: bool = False
    distinct: bool = False
    order_by: bool = False
    limit: bool = False
    window_functions: bool = False
    cte: bool = False
    union_or_set_op: bool = False
    case_expression: bool = False
    exists_clause: bool = False
    in_subquery: bool = False
    correlated_subquery: bool = False
    select_star: bool = False

    # Aliases for backward compatibility
    @property
    def joins(self) -> int:
        return self.n_joins

    @property
    def subqueries(self) -> int:
        return self.n_subqueries

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ComplexityResult:
    """Explainable complexity classification."""

    level: Complexity
    score: float
    breakdown: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    features: QueryFeatures = field(default_factory=QueryFeatures)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "level": self.level.value,
            "score": self.score,
            "breakdown": self.breakdown,
            "reasons": self.reasons,
            "features": self.features.to_dict(),
        }


@dataclass
class StrategyDecision:
    """One logged strategy-selection decision."""

    iteration: int
    strategy: Strategy
    rule: str
    reason: str
    influencing_features: List[str] = field(default_factory=list)
    produced_valid: Optional[bool] = None
    improved: Optional[bool] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["strategy"] = self.strategy.value if isinstance(self.strategy, Strategy) else self.strategy
        return d


@dataclass
class BenchmarkResult:
    """Execution measurements for one query.

    ``estimated_cost`` is the planner's abstract cost unit and is **not** a time.
    ``median_ms`` / ``times_ms`` are real measured execution times.
    """

    times_ms: List[float] = field(default_factory=list)
    planning_ms: List[float] = field(default_factory=list)
    median_ms: float = 0.0
    mean_ms: float = 0.0
    stdev_ms: float = 0.0
    cv: float = 0.0  # coefficient of variation = stdev / mean
    estimated_cost: float = 0.0
    shared_hit: int = 0
    shared_read: int = 0
    plan_json: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def buffers_total(self) -> int:
        return self.shared_hit + self.shared_read


@dataclass
class CandidateRecord:
    """A generated candidate and everything learned about it."""

    iteration: int
    strategy: Strategy
    sql: str = ""
    reasoning: str = ""
    changes: List[str] = field(default_factory=list)
    safety_status: Status = Status.SKIPPED
    syntax_status: Status = Status.SKIPPED
    semantic_status: Status = Status.SKIPPED
    semantic_message: Optional[str] = None
    benchmark: Optional[BenchmarkResult] = None
    eligible: bool = False
    selected: bool = False
    notes: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["strategy"] = self.strategy.value if isinstance(self.strategy, Strategy) else self.strategy
        d["safety_status"] = self.safety_status.value if isinstance(self.safety_status, Status) else self.safety_status
        d["syntax_status"] = self.syntax_status.value if isinstance(self.syntax_status, Status) else self.syntax_status
        d["semantic_status"] = self.semantic_status.value if isinstance(self.semantic_status, Status) else self.semantic_status
        return d


@dataclass
class UsageStats:
    """Accumulated LLM usage for one experiment."""

    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    failed_calls: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class OptimizationResult:
    """Outcome of one optimisation run (one query, one mode)."""

    query_hash: str = ""
    original_sql: str = ""
    mode: str = "adaptive"
    complexity: Optional[ComplexityResult] = None
    candidates: List[CandidateRecord] = field(default_factory=list)
    decisions: List[StrategyDecision] = field(default_factory=list)
    selected: Optional[CandidateRecord] = None
    original_benchmark: Optional[BenchmarkResult] = None
    usage: UsageStats = field(default_factory=UsageStats)
    history: List[Dict[str, Any]] = field(default_factory=list)
    experiment_id: Optional[int] = None
