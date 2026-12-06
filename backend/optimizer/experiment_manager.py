"""SQLite-backed experiment tracking for reproducibility and research.

Each optimisation run is stored as an ``experiments`` row with full provenance:
settings snapshot, all candidates, strategy decisions, token usage, and benchmark data.
Schema is defined in ``database/experiment_schema.sql``.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.models import OptimizationResult, Status
from backend.utils.logger import get_logger
from config import Settings

log = get_logger("experiments")

DEFAULT_DB_PATH = "experiments/promptopt_experiments.db"
SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / "database" / "experiment_schema.sql"


def _resolve_db_path(db_path: Optional[str]) -> str:
    if db_path:
        return db_path
    return str(Settings().experiment_db_path)


def _connect(db_path: Optional[str] = None) -> sqlite3.Connection:
    resolved = _resolve_db_path(db_path)
    Path(resolved).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(resolved)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """Create experiment tables if they don't exist."""
    if SCHEMA_PATH.exists():
        schema_sql = SCHEMA_PATH.read_text()
    else:  # pragma: no cover - fallback only if SQL file is missing
        raise FileNotFoundError(f"Experiment schema not found at {SCHEMA_PATH}")
    conn = _connect(db_path)
    try:
        conn.executescript(schema_sql)
        conn.commit()
    finally:
        conn.close()


def save_experiment(
    result: OptimizationResult,
    settings_dict: Dict[str, Any],
    db_path: Optional[str] = None,
    *,
    run_group_id: Optional[str] = None,
    query_label: Optional[str] = None,
    objective: str = "execution_time",
) -> int:
    """Persist a full optimisation run. Returns the experiment ID."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        orig_med = result.original_benchmark.median_ms if result.original_benchmark else None
        orig_cv = result.original_benchmark.cv if result.original_benchmark else None
        orig_cost = result.original_benchmark.estimated_cost if result.original_benchmark else None
        orig_plan_json = (
            json.dumps(result.original_benchmark.plan_json, default=str)
            if result.original_benchmark and result.original_benchmark.plan_json
            else None
        )

        final_is_original = int(result.selected is None)
        final_sql = result.selected.sql if result.selected else result.original_sql
        final_med = (
            result.selected.benchmark.median_ms
            if result.selected and result.selected.benchmark
            else orig_med
        )
        final_cost = (
            result.selected.benchmark.estimated_cost
            if result.selected and result.selected.benchmark
            else orig_cost
        )
        final_plan_json = (
            json.dumps(result.selected.benchmark.plan_json, default=str)
            if result.selected and result.selected.benchmark and result.selected.benchmark.plan_json
            else orig_plan_json
        )

        imp_pct: Optional[float] = None
        if result.selected and result.selected.benchmark and orig_med and orig_med > 0:
            imp_pct = round((1 - result.selected.benchmark.median_ms / orig_med) * 100, 2)

        threshold = float(settings_dict.get("success_threshold_pct", 5.0) or 5.0)
        success = int(imp_pct is not None and imp_pct >= threshold)

        syntax_ok = sum(1 for c in result.candidates if c.syntax_status == Status.PASS)
        semantic_pass = sum(1 for c in result.candidates if c.semantic_status == Status.PASS)

        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        mode = result.mode or "adaptive"

        cur = conn.execute(
            """INSERT INTO experiments (
                run_group_id, created_at, query_label, query_hash, original_sql,
                mode, objective, complexity, complexity_score, features_json,
                db_name, llm_provider, llm_model, max_iterations, iterations_used,
                llm_calls, llm_requests, prompt_tokens, completion_tokens, total_tokens,
                candidates_generated, candidates_syntax_ok, candidates_semantic_pass,
                original_median_ms, original_cv, original_est_cost,
                final_sql, final_is_original, final_median_ms, final_est_cost,
                improvement_pct, success, selection_reason, status, error,
                original_plan_json, final_plan_json, history_json, settings_json
            ) VALUES (
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?
            )""",
            (
                run_group_id,
                created_at,
                query_label,
                result.query_hash,
                result.original_sql,
                mode,
                objective,
                result.complexity.level.value if result.complexity else "",
                int(round(result.complexity.score)) if result.complexity else 0,
                json.dumps(result.complexity.features.to_dict(), default=str) if result.complexity else "{}",
                settings_dict.get("db_name", ""),
                settings_dict.get("llm_provider", ""),
                settings_dict.get("llm_model", ""),
                int(settings_dict.get("max_refinement_iterations", len(result.candidates)) or len(result.candidates)),
                len(result.candidates),
                result.usage.llm_calls,
                result.usage.llm_calls,
                result.usage.prompt_tokens,
                result.usage.completion_tokens,
                result.usage.total_tokens,
                len(result.candidates),
                syntax_ok,
                semantic_pass,
                orig_med,
                orig_cv,
                orig_cost,
                final_sql,
                final_is_original,
                final_med,
                final_cost,
                imp_pct,
                success,
                "Fastest semantically equivalent candidate" if result.selected else "No faster semantically equivalent candidate",
                "completed",
                None,
                orig_plan_json,
                final_plan_json,
                json.dumps(result.history, default=str),
                json.dumps(settings_dict, default=str),
            ),
        )
        exp_id = int(cur.lastrowid)

        for c in result.candidates:
            c_med = c.benchmark.median_ms if c.benchmark else None
            c_cv = c.benchmark.cv if c.benchmark else None
            c_cost = c.benchmark.estimated_cost if c.benchmark else None
            c_hit = c.benchmark.shared_hit if c.benchmark else None
            c_read = c.benchmark.shared_read if c.benchmark else None
            c_imp = None
            if c.benchmark and orig_med and orig_med > 0 and c.benchmark.median_ms > 0:
                c_imp = round((1 - c.benchmark.median_ms / orig_med) * 100, 2)
            bench_status = "PASS" if (c.benchmark and c.benchmark.median_ms > 0) else "SKIPPED"
            bench_json = json.dumps(c.benchmark.to_dict(), default=str) if c.benchmark else None
            plan_json = json.dumps(c.benchmark.plan_json, default=str) if c.benchmark and c.benchmark.plan_json else None

            conn.execute(
                """INSERT INTO candidates (
                    experiment_id, iteration, strategy, sql, explanation,
                    safety_status, syntax_status, semantic_status, semantic_detail,
                    benchmark_status, median_ms, cv, est_cost, shared_hit, shared_read,
                    improvement_pct, eligible, selected, error, benchmark_json, plan_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    exp_id,
                    c.iteration,
                    c.strategy.value,
                    c.sql,
                    c.reasoning,
                    c.safety_status.value,
                    c.syntax_status.value,
                    c.semantic_status.value,
                    c.semantic_message or "",
                    bench_status,
                    c_med,
                    c_cv,
                    c_cost,
                    c_hit,
                    c_read,
                    c_imp,
                    int(c.eligible),
                    int(c.selected),
                    c.notes or "",
                    bench_json,
                    plan_json,
                ),
            )

        for d in result.decisions:
            conn.execute(
                """INSERT INTO strategy_decisions (
                    experiment_id, iteration, strategy, rule, reason,
                    influencing_features, produced_valid, improved
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    exp_id,
                    d.iteration,
                    d.strategy.value,
                    d.rule,
                    d.reason,
                    json.dumps(d.influencing_features),
                    None if d.produced_valid is None else int(d.produced_valid),
                    None if d.improved is None else int(d.improved),
                ),
            )

        conn.commit()
        result.experiment_id = exp_id
        log.info("Saved experiment #%d (query %s, mode=%s)", exp_id, result.query_hash, mode)
        return exp_id
    finally:
        conn.close()


def list_experiments(db_path: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """Return recent experiments as dicts."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM experiments ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_experiment(exp_id: int, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Return full experiment with candidates and decisions."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        exp = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        if not exp:
            return None
        result = dict(exp)
        result["candidates"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM candidates WHERE experiment_id = ? ORDER BY iteration", (exp_id,)
            ).fetchall()
        ]
        result["decisions"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM strategy_decisions WHERE experiment_id = ? ORDER BY iteration", (exp_id,)
            ).fetchall()
        ]
        return result
    finally:
        conn.close()


def delete_experiment(exp_id: int, db_path: Optional[str] = None) -> bool:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        cur = conn.execute("DELETE FROM experiments WHERE id = ?", (exp_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def get_strategy_stats(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Aggregate candidate-level stats per prompt strategy for research analytics."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        rows = conn.execute("""
            SELECT strategy,
                   COUNT(*) AS total,
                   SUM(CASE WHEN safety_status = 'PASS' AND syntax_status = 'PASS' THEN 1 ELSE 0 END) AS valid_count,
                   SUM(CASE WHEN semantic_status = 'PASS' THEN 1 ELSE 0 END) AS semantic_pass_count,
                   SUM(CASE WHEN eligible = 1 THEN 1 ELSE 0 END) AS eligible_count,
                   SUM(CASE WHEN selected = 1 THEN 1 ELSE 0 END) AS selected_count,
                   AVG(CASE WHEN improvement_pct IS NOT NULL THEN improvement_pct END) AS avg_improvement,
                   AVG(CASE WHEN median_ms IS NOT NULL THEN median_ms END) AS avg_median_ms
            FROM candidates
            GROUP BY strategy
            ORDER BY strategy
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_mode_stats(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Aggregate experiment-level stats per mode (fixed strategies vs adaptive)."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        rows = conn.execute("""
            SELECT mode,
                   COUNT(*) AS total_runs,
                   SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) AS success_count,
                   SUM(CASE WHEN final_is_original = 0 THEN 1 ELSE 0 END) AS improved_count,
                   AVG(improvement_pct) AS avg_improvement_pct,
                   AVG(total_tokens) AS avg_tokens,
                   AVG(llm_calls) AS avg_llm_calls,
                   AVG(iterations_used) AS avg_iterations,
                   SUM(candidates_generated) AS total_candidates,
                   SUM(candidates_syntax_ok) AS total_syntax_ok,
                   SUM(candidates_semantic_pass) AS total_semantic_pass
            FROM experiments
            GROUP BY mode
            ORDER BY mode
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_complexity_stats(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Aggregate stats per complexity level for research analytics."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        rows = conn.execute("""
            SELECT complexity,
                   COUNT(*) AS total,
                   AVG(improvement_pct) AS avg_improvement,
                   SUM(CASE WHEN improvement_pct > 0 THEN 1 ELSE 0 END) AS improved_count,
                   SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) AS success_count,
                   AVG(original_median_ms) AS avg_original_ms,
                   AVG(total_tokens) AS avg_tokens
            FROM experiments
            WHERE complexity != ''
            GROUP BY complexity
            ORDER BY complexity
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
