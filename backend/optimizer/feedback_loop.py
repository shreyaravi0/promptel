"""Bounded execution-feedback refinement loop.

Orchestrates the generate → validate → benchmark → refine cycle.
Default: at most 3 iterations (configurable). Each iteration:

1. Select strategy (adaptive or fixed).
2. Generate candidate SQL via LLM.
3. Safety + syntax validation.
4. Semantic equivalence check.
5. Benchmark eligible candidates.
6. Decide whether to refine or stop.

The loop produces a list of ``CandidateRecord``s and aggregated ``UsageStats``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.analyzer.complexity_analyzer import compute_complexity
from backend.analyzer.plan_analyzer import PlanSummary, analyze_plan
from backend.analyzer.sql_parser import extract_features, extract_tables, extract_columns, parse_query
from backend.benchmarking.runner import benchmark_pair, improvement_pct, run_benchmark
from backend.database.query_executor import explain_plan
from backend.database.schema_extractor import SchemaContext, extract_schema
from backend.database.statistics import attach_statistics
from backend.llm.generator import GenerationResult, generate_candidate
from backend.llm.provider import LLMConfig
from backend.models import (
    BenchmarkResult,
    CandidateRecord,
    Complexity,
    ComplexityResult,
    OptimizationResult,
    Status,
    Strategy,
    StrategyDecision,
    UsageStats,
)
from backend.prompting.adaptive_selector import select_strategy
from backend.prompting.base_strategy import PromptContext
from backend.validation.safety_validator import UnsafeSQLError, assert_safe, is_safe, validate_safety
from backend.validation.semantic_validator import SemanticResult, validate_semantic
from backend.validation.syntax_validator import SyntaxResult, validate_syntax
from backend.utils.logger import get_logger
from backend.utils.sql_utils import normalize_sql_text, query_hash
from config import AdaptiveConfig, Settings

log = get_logger("optimizer")


@dataclass
class LoopConfig:
    max_iterations: int = 3
    benchmark_runs: int = 5
    semantic_max_rows: int = 10000
    strategy_mode: str = "adaptive"  # or a specific Strategy value
    adaptive_cfg: AdaptiveConfig = field(default_factory=AdaptiveConfig)


def _merge_usage(total: UsageStats, add: UsageStats) -> UsageStats:
    return UsageStats(
        llm_calls=total.llm_calls + add.llm_calls,
        prompt_tokens=total.prompt_tokens + add.prompt_tokens,
        completion_tokens=total.completion_tokens + add.completion_tokens,
        total_tokens=total.total_tokens + add.total_tokens,
        failed_calls=total.failed_calls + add.failed_calls,
    )


def run_optimization(
    conn: Any,
    original_sql: str,
    llm_cfg: LLMConfig,
    loop_cfg: LoopConfig,
    progress_callback: Any = None,
    precomputed_orig_benchmark: Optional[BenchmarkResult] = None,
) -> OptimizationResult:
    """Main optimisation entry point."""
    assert_safe(original_sql)
    sql_norm = normalize_sql_text(original_sql)
    q_hash = query_hash(sql_norm)

    # --- Static analysis ---
    if progress_callback:
        progress_callback("Analysing query structure...")

    features = extract_features(sql_norm)
    complexity = compute_complexity(features)
    tree = parse_query(sql_norm)
    tables = extract_tables(tree)
    columns = extract_columns(tree)

    # --- Schema context ---
    if progress_callback:
        progress_callback("Extracting schema context...")
    schema_ctx = extract_schema(conn, tables)
    schema_ctx = attach_statistics(conn, schema_ctx, columns)
    schema_text = schema_ctx.to_prompt_text()

    # --- Original plan ---
    if progress_callback:
        progress_callback("Getting original execution plan...")
    orig_plan_json = explain_plan(conn, sql_norm, analyze=False, enforce_safety=False)
    orig_plan = analyze_plan(orig_plan_json)
    plan_text = orig_plan.to_prompt_text()

    # --- Original benchmark ---
    if precomputed_orig_benchmark is not None:
        orig_benchmark = precomputed_orig_benchmark
    else:
        if progress_callback:
            progress_callback("Benchmarking original query...")
        orig_benchmark = run_benchmark(conn, sql_norm, runs=loop_cfg.benchmark_runs, enforce_safety=False)

    # --- Feedback loop ---
    candidates: List[CandidateRecord] = []
    decisions: List[StrategyDecision] = []
    total_usage = UsageStats()
    history: List[Dict] = []

    previous_sql: Optional[str] = None
    previous_errors: List[str] = []
    previous_benchmark: Optional[BenchmarkResult] = None
    had_benchmark = False

    check_order = features.order_by  # only check order if original has ORDER BY

    for iteration in range(loop_cfg.max_iterations):
        if progress_callback:
            progress_callback(f"Iteration {iteration + 1}/{loop_cfg.max_iterations}...")

        # Strategy selection
        if loop_cfg.strategy_mode == "adaptive":
            decision = select_strategy(
                complexity, iteration,
                loop_cfg.adaptive_cfg,
                had_errors=bool(previous_errors),
                had_benchmark=had_benchmark,
            )
        else:
            try:
                fixed_strat = Strategy(loop_cfg.strategy_mode)
            except ValueError:
                fixed_strat = Strategy.FEW_SHOT
            decision = StrategyDecision(
                iteration=iteration, strategy=fixed_strat,
                rule="fixed_mode", reason=f"Fixed strategy: {fixed_strat.value}",
                influencing_features=[],
            )
        decisions.append(decision)

        # Build prompt context
        exec_feedback = None
        if previous_benchmark and previous_benchmark.plan_json:
            prev_summary = analyze_plan(previous_benchmark.plan_json)
            exec_feedback = prev_summary.to_prompt_text()

        ctx = PromptContext(
            original_sql=sql_norm,
            schema_text=schema_text,
            plan_text=plan_text,
            complexity=complexity,
            iteration=iteration,
            previous_sql=previous_sql,
            previous_errors=previous_errors,
            execution_feedback=exec_feedback,
        )

        # Generate
        gen = generate_candidate(llm_cfg, ctx, decision.strategy)
        total_usage = _merge_usage(total_usage, gen.usage)

        candidate = CandidateRecord(
            iteration=iteration,
            strategy=decision.strategy,
            sql=gen.optimized_sql,
            reasoning=gen.reasoning,
            changes=gen.changes,
        )

        if gen.parse_error or not gen.optimized_sql:
            candidate.safety_status = Status.SKIPPED
            candidate.syntax_status = Status.SKIPPED
            candidate.semantic_status = Status.SKIPPED
            candidate.eligible = False
            candidate.notes = gen.parse_error or "No SQL generated"
            decision.produced_valid = False
            decision.improved = False
            candidates.append(candidate)
            previous_errors = [gen.parse_error or "empty SQL"]
            history.append({"iteration": iteration, "status": "generation_failed", "error": gen.parse_error})
            continue

        # Safety validation
        safety_issues = validate_safety(gen.optimized_sql)
        hard_issues = [r for r in safety_issues if not r.startswith("(")]
        if hard_issues:
            candidate.safety_status = Status.FAIL
            candidate.syntax_status = Status.SKIPPED
            candidate.semantic_status = Status.SKIPPED
            candidate.eligible = False
            candidate.notes = f"Safety: {'; '.join(hard_issues)}"
            decision.produced_valid = False
            decision.improved = False
            candidates.append(candidate)
            previous_sql = gen.optimized_sql
            previous_errors = hard_issues
            history.append({"iteration": iteration, "status": "safety_fail", "errors": hard_issues})
            continue
        candidate.safety_status = Status.PASS

        # Syntax validation
        syn = validate_syntax(gen.optimized_sql, conn)
        candidate.syntax_status = syn.status
        if syn.status == Status.FAIL:
            candidate.semantic_status = Status.SKIPPED
            candidate.eligible = False
            candidate.notes = f"Syntax: {syn.message}"
            decision.produced_valid = False
            decision.improved = False
            candidates.append(candidate)
            previous_sql = gen.optimized_sql
            previous_errors = [syn.message]
            history.append({"iteration": iteration, "status": "syntax_fail", "error": syn.message})
            continue

        # Semantic validation
        if progress_callback:
            progress_callback(f"Iteration {iteration + 1}: checking semantic equivalence...")
        sem = validate_semantic(conn, sql_norm, gen.optimized_sql, max_rows=loop_cfg.semantic_max_rows, check_order=check_order)
        candidate.semantic_status = sem.status
        candidate.semantic_message = sem.message

        if sem.status in (Status.FAIL, Status.ERROR):
            candidate.eligible = False
            candidate.notes = f"Semantic: {sem.message}"
            decision.produced_valid = True
            decision.improved = False
            candidates.append(candidate)
            previous_sql = gen.optimized_sql
            previous_errors = [sem.message]
            history.append({"iteration": iteration, "status": "semantic_fail", "error": sem.message})
            continue

        # Benchmark
        if progress_callback:
            progress_callback(f"Iteration {iteration + 1}: benchmarking candidate...")
        cand_bench: Optional[BenchmarkResult] = None
        try:
            cand_bench = run_benchmark(conn, gen.optimized_sql, runs=loop_cfg.benchmark_runs)
            candidate.benchmark = cand_bench
            had_benchmark = True
            previous_benchmark = cand_bench
        except Exception as exc:
            log.warning("Benchmark failed for candidate %d: %s", iteration, exc)
            candidate.benchmark = None
            candidate.notes = f"Benchmark error: {str(exc)[:200]}"

        # Treat INCONCLUSIVE as unverified (not eligible for selection)
        candidate.eligible = sem.status == Status.PASS
        if sem.status == Status.INCONCLUSIVE:
            candidate.notes = f"Semantic inconclusive (unverified): {sem.message}"

        imp = (
            improvement_pct(orig_benchmark, cand_bench)
            if cand_bench and cand_bench.median_ms > 0 and orig_benchmark.median_ms > 0
            else None
        )
        decision.produced_valid = True
        decision.improved = bool(candidate.eligible and imp is not None and imp > 0)

        candidates.append(candidate)
        previous_sql = gen.optimized_sql
        previous_errors = [] if sem.status == Status.PASS else [sem.message]
        history.append({
            "iteration": iteration,
            "status": "eligible" if candidate.eligible else "inconclusive",
            "improvement_pct": imp,
        })

        # Early stopping in adaptive mode when improvement plateaus
        if (
            loop_cfg.strategy_mode == "adaptive"
            and iteration > 0
            and candidate.eligible
            and cand_bench
            and cand_bench.median_ms > 0
        ):
            prior_best = min(
                (c.benchmark.median_ms for c in candidates[:-1] if c.eligible and c.benchmark and c.benchmark.median_ms > 0),
                default=None,
            )
            if prior_best is not None and prior_best > 0:
                marginal_imp = (1 - cand_bench.median_ms / prior_best) * 100
                if marginal_imp < loop_cfg.adaptive_cfg.min_useful_improvement_pct:
                    history.append({"iteration": iteration, "status": "early_stop", "marginal_improvement_pct": round(marginal_imp, 2)})
                    break

    # --- Selection ---
    best = select_best(candidates, orig_benchmark)

    return OptimizationResult(
        query_hash=q_hash,
        original_sql=sql_norm,
        mode=loop_cfg.strategy_mode,
        complexity=complexity,
        candidates=candidates,
        decisions=decisions,
        selected=best,
        original_benchmark=orig_benchmark,
        usage=total_usage,
        history=history,
    )


def select_best(candidates: List[CandidateRecord], orig_benchmark: BenchmarkResult) -> Optional[CandidateRecord]:
    """Pick the best eligible candidate by median execution time improvement."""
    eligible = [c for c in candidates if c.eligible and c.benchmark and c.benchmark.median_ms > 0]
    if not eligible:
        return None
    # Sort by median execution time (ascending = fastest first)
    eligible.sort(key=lambda c: c.benchmark.median_ms)  # type: ignore[union-attr]
    best = eligible[0]
    # Only select if it's actually faster than the original
    if best.benchmark and orig_benchmark.median_ms > 0:
        if best.benchmark.median_ms < orig_benchmark.median_ms:
            best.selected = True
            return best
    # Even if not faster, return the best candidate but mark as not selected
    return None
