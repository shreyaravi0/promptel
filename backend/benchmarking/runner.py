"""Benchmark runner — EXPLAIN ANALYZE with controlled repetitions.

Each benchmark:
1. Runs ``EXPLAIN ANALYZE`` N times (configurable, default 5).
2. Drops the first run (cold-cache outlier) if N > 2.
3. Computes median, mean, stdev, and coefficient of variation.
4. Extracts buffer-hit statistics and estimated vs. actual cost.
"""
from __future__ import annotations

import math
import statistics
from typing import Any, Dict, List, Optional

from backend.database.query_executor import explain_plan
from backend.analyzer.plan_analyzer import PlanSummary, analyze_plan
from backend.models import BenchmarkResult
from backend.utils.logger import get_logger

log = get_logger("benchmark")


def run_benchmark(
    conn: Any,
    sql: str,
    runs: int = 5,
    drop_first: bool = True,
    enforce_safety: bool = True,
) -> BenchmarkResult:
    """Execute EXPLAIN ANALYZE ``runs`` times and aggregate timing data."""
    if runs < 1:
        runs = 1
    if runs <= 2:
        drop_first = False

    times: List[float] = []
    planning_times: List[float] = []
    last_plan: Optional[dict] = None
    last_summary: Optional[PlanSummary] = None

    for i in range(runs):
        try:
            plan_json = explain_plan(conn, sql, analyze=True, buffers=True, enforce_safety=enforce_safety)
            summary = analyze_plan(plan_json)
            last_plan = plan_json
            last_summary = summary

            if summary.execution_time_ms is not None:
                times.append(summary.execution_time_ms)
            if summary.planning_time_ms is not None:
                planning_times.append(summary.planning_time_ms)
        except Exception as exc:
            log.warning("Benchmark run %d failed: %s", i + 1, exc)
            # If the first run fails, we cannot benchmark at all
            if i == 0:
                return BenchmarkResult(
                    times_ms=[],
                    planning_ms=[],
                    median_ms=0,
                    mean_ms=0,
                    stdev_ms=0,
                    cv=0,
                    estimated_cost=0,
                    shared_hit=0,
                    shared_read=0,
                    plan_json={},
                )

    if not times:
        return BenchmarkResult(
            times_ms=[], planning_ms=[], median_ms=0, mean_ms=0, stdev_ms=0, cv=0,
            estimated_cost=0, shared_hit=0, shared_read=0, plan_json={},
        )

    # Drop the first run (cold-cache outlier)
    analysis_times = times[1:] if drop_first and len(times) > 2 else times

    median = statistics.median(analysis_times)
    mean = statistics.mean(analysis_times)
    stdev = statistics.stdev(analysis_times) if len(analysis_times) > 1 else 0.0
    cv = (stdev / mean * 100) if mean > 0 else 0.0

    # Buffer stats from last run
    shared_hit = shared_read = 0
    estimated_cost = 0.0
    if last_summary:
        estimated_cost = last_summary.total_cost
        for n in last_summary.nodes:
            shared_hit += n.shared_hit
            shared_read += n.shared_read

    return BenchmarkResult(
        times_ms=[round(t, 3) for t in times],
        planning_ms=[round(t, 3) for t in planning_times],
        median_ms=round(median, 3),
        mean_ms=round(mean, 3),
        stdev_ms=round(stdev, 3),
        cv=round(cv, 2),
        estimated_cost=round(estimated_cost, 2),
        shared_hit=shared_hit,
        shared_read=shared_read,
        plan_json=last_plan or {},
    )


def benchmark_pair(
    conn: Any,
    original_sql: str,
    optimized_sql: str,
    runs: int = 5,
) -> Dict[str, BenchmarkResult]:
    """Benchmark both original and optimised queries."""
    log.info("Benchmarking original query (%d runs)", runs)
    orig = run_benchmark(conn, original_sql, runs, enforce_safety=False)
    log.info("Benchmarking optimised query (%d runs)", runs)
    opt = run_benchmark(conn, optimized_sql, runs, enforce_safety=True)
    return {"original": orig, "optimized": opt}


def improvement_pct(original: BenchmarkResult, optimized: BenchmarkResult) -> float:
    """Return improvement percentage (positive = faster). Uses median."""
    if original.median_ms <= 0:
        return 0.0
    return round((1 - optimized.median_ms / original.median_ms) * 100, 2)
