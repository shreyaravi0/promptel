"""Tests for backend.optimizer.experiment_manager."""
from __future__ import annotations

from backend.models import (
    BenchmarkResult,
    CandidateRecord,
    Complexity,
    ComplexityResult,
    OptimizationResult,
    QueryFeatures,
    Status,
    Strategy,
    StrategyDecision,
    UsageStats,
)
from backend.optimizer.experiment_manager import (
    delete_experiment,
    get_complexity_stats,
    get_experiment,
    get_mode_stats,
    get_strategy_stats,
    init_db,
    list_experiments,
    save_experiment,
)


def _sample_result(mode: str = "adaptive", selected_ms: float = 40.0) -> OptimizationResult:
    orig_bench = BenchmarkResult(times_ms=[100.0, 100.0], median_ms=100.0, mean_ms=100.0, estimated_cost=500.0)
    cand_bench = BenchmarkResult(times_ms=[selected_ms, selected_ms], median_ms=selected_ms, mean_ms=selected_ms, estimated_cost=200.0, shared_hit=10, shared_read=2)
    cand = CandidateRecord(
        iteration=0,
        strategy=Strategy.FEW_SHOT,
        sql="SELECT o.o_orderkey FROM orders o",
        reasoning="Removed unused columns",
        safety_status=Status.PASS,
        syntax_status=Status.PASS,
        semantic_status=Status.PASS,
        semantic_message="Equivalent: 5 rows match.",
        benchmark=cand_bench,
        eligible=True,
        selected=True,
    )
    dec = StrategyDecision(
        iteration=0,
        strategy=Strategy.FEW_SHOT,
        rule="complexity_map_MODERATE",
        reason="Complexity=MODERATE",
        influencing_features=["joins"],
        produced_valid=True,
        improved=True,
    )
    return OptimizationResult(
        query_hash="abc123def456",
        original_sql="SELECT * FROM orders",
        mode=mode,
        complexity=ComplexityResult(level=Complexity.MODERATE, score=4.0, features=QueryFeatures(tables=["orders"])),
        candidates=[cand],
        decisions=[dec],
        selected=cand,
        original_benchmark=orig_bench,
        usage=UsageStats(llm_calls=1, prompt_tokens=120, completion_tokens=45, total_tokens=165),
        history=[{"iteration": 0, "status": "eligible", "improvement_pct": 60.0}],
    )


def test_save_load_delete_experiment(tmp_path):
    db_file = str(tmp_path / "exp.db")
    init_db(db_file)
    res = _sample_result()
    exp_id = save_experiment(res, {"llm_model": "gpt-4o-mini", "db_name": "promptopt_sample", "llm_provider": "openai"}, db_path=db_file)
    assert exp_id >= 1

    rows = list_experiments(db_path=db_file)
    assert len(rows) == 1
    assert rows[0]["mode"] == "adaptive"
    assert rows[0]["complexity"] == "MODERATE"
    assert rows[0]["improvement_pct"] == 60.0
    assert rows[0]["total_tokens"] == 165

    detail = get_experiment(exp_id, db_path=db_file)
    assert detail is not None
    assert len(detail["candidates"]) == 1
    assert detail["candidates"][0]["explanation"] == "Removed unused columns"
    assert len(detail["decisions"]) == 1
    assert detail["decisions"][0]["produced_valid"] == 1

    assert delete_experiment(exp_id, db_path=db_file) is True
    assert list_experiments(db_path=db_file) == []


def test_analytics_aggregations(tmp_path):
    db_file = str(tmp_path / "analytics.db")
    save_experiment(_sample_result(mode="adaptive", selected_ms=40.0), {"llm_model": "gpt-4o-mini"}, db_path=db_file)
    save_experiment(_sample_result(mode="zero_shot", selected_ms=80.0), {"llm_model": "gpt-4o-mini"}, db_path=db_file)

    strat = get_strategy_stats(db_path=db_file)
    assert len(strat) == 1
    assert strat[0]["strategy"] == "few_shot"
    assert strat[0]["total"] == 2

    modes = {m["mode"]: m for m in get_mode_stats(db_path=db_file)}
    assert set(modes.keys()) == {"adaptive", "zero_shot"}
    assert modes["adaptive"]["avg_improvement_pct"] == 60.0
    assert modes["zero_shot"]["avg_improvement_pct"] == 20.0

    cx = get_complexity_stats(db_path=db_file)
    assert len(cx) == 1
    assert cx[0]["complexity"] == "MODERATE"
    assert cx[0]["total"] == 2
