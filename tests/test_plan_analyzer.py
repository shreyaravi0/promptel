"""Tests for the plan analyser."""
from backend.analyzer.plan_analyzer import analyze_plan


SAMPLE_PLAN = {
    "Plan": {
        "Node Type": "Hash Join",
        "Startup Cost": 10.0,
        "Total Cost": 500.0,
        "Plan Rows": 1000,
        "Plan Width": 100,
        "Plans": [
            {
                "Node Type": "Seq Scan",
                "Relation Name": "orders",
                "Startup Cost": 0,
                "Total Cost": 300,
                "Plan Rows": 50000,
                "Plan Width": 80,
            },
            {
                "Node Type": "Index Scan",
                "Relation Name": "customer",
                "Index Name": "customer_pkey",
                "Startup Cost": 0,
                "Total Cost": 50,
                "Plan Rows": 100,
                "Plan Width": 40,
            },
        ],
    },
    "Planning Time": 0.5,
}


def test_basic_analysis():
    summary = analyze_plan(SAMPLE_PLAN)
    assert summary.total_cost == 500.0
    assert summary.node_count == 3
    assert "orders" in summary.seq_scans
    assert "customer" in summary.index_scans
    assert summary.hash_joins == 1
    assert summary.planning_time_ms == 0.5


def test_warnings_large_seq_scan():
    summary = analyze_plan(SAMPLE_PLAN)
    # orders has 50000 estimated rows
    assert any("orders" in w for w in summary.warnings)


def test_prompt_text():
    summary = analyze_plan(SAMPLE_PLAN)
    text = summary.to_prompt_text()
    assert "cost" in text.lower()
    assert "orders" in text
