"""Strategy Comparison page — compare fixed prompting strategies against adaptive prompting."""
from __future__ import annotations

import uuid

import streamlit as st

from backend.benchmarking.runner import run_benchmark
from backend.database.connection import DBConfig, ReadOnlySession, test_connection
from backend.llm.provider import LLMConfig
from backend.models import ALL_MODES, MODE_LABELS
from backend.optimizer.experiment_manager import save_experiment
from backend.optimizer.feedback_loop import LoopConfig, run_optimization
from backend.utils.sql_utils import normalize_sql_text
from backend.validation.safety_validator import assert_safe
from config import AdaptiveConfig
from frontend.state import get_settings


def render() -> None:
    st.title("🔀 Strategy Comparison")
    st.markdown(
        "Compare **fixed prompting strategies** against **adaptive prompting** on the same query."
    )

    settings = get_settings()
    db_cfg = DBConfig.from_settings(settings)
    llm_cfg = LLMConfig.from_settings(settings)

    status = test_connection(db_cfg, timeout_s=3)
    if not status.ok:
        st.error(f"Database not reachable: {status.message}")
        return
    if not llm_cfg.configured:
        st.error("LLM API key not configured. Go to **⚙️ Settings**.")
        return

    sql_input = st.text_area("SQL Query", height=180, placeholder="Paste your SELECT query here...")
    col_m, col_i = st.columns([3, 1])
    with col_m:
        selected = st.multiselect(
            "Modes to compare",
            ALL_MODES,
            default=ALL_MODES,
            format_func=lambda m: MODE_LABELS.get(m, m),
        )
    with col_i:
        max_iter = st.slider("Max iterations per mode", 1, 5, settings.max_refinement_iterations)
        save_runs = st.checkbox("Save to Experiments DB", value=True)

    if not st.button("🔬 Compare", type="primary") or not sql_input.strip() or not selected:
        return

    try:
        assert_safe(sql_input.strip())
    except Exception as exc:
        st.error(f"Unsafe query rejected: {exc}")
        return

    results = {}
    run_group_id = f"cmp-{uuid.uuid4().hex[:8]}"
    progress = st.progress(0, text="Benchmarking original query...")

    try:
        with ReadOnlySession(db_cfg, statement_timeout_ms=settings.statement_timeout_ms) as sess:
            sql_norm = normalize_sql_text(sql_input.strip())
            orig_bench = run_benchmark(sess.conn, sql_norm, runs=settings.benchmark_runs, enforce_safety=False)

            for idx, mode_name in enumerate(selected):
                progress.progress((idx) / len(selected), text=f"Running {MODE_LABELS.get(mode_name, mode_name)}...")
                loop_cfg = LoopConfig(
                    max_iterations=max_iter,
                    benchmark_runs=settings.benchmark_runs,
                    strategy_mode=mode_name,
                    semantic_max_rows=settings.semantic_max_rows,
                    adaptive_cfg=AdaptiveConfig(),
                )
                try:
                    res = run_optimization(
                        sess.conn,
                        sql_input.strip(),
                        llm_cfg,
                        loop_cfg,
                        precomputed_orig_benchmark=orig_bench,
                    )
                    results[mode_name] = res
                    if save_runs:
                        save_experiment(
                            res,
                            settings.redacted(),
                            db_path=str(settings.experiment_db_path),
                            run_group_id=run_group_id,
                        )
                except Exception as exc:
                    results[mode_name] = str(exc)
    except Exception as exc:
        progress.empty()
        st.error(f"Comparison failed: {exc}")
        return

    progress.progress(1.0, text="Done!")
    st.divider()

    # Comparison table
    st.subheader("Results")
    try:
        import pandas as pd

        rows = []
        for name, res in results.items():
            if isinstance(res, str):
                rows.append({
                    "Mode": MODE_LABELS.get(name, name),
                    "Best Semantic": "ERROR",
                    "Improvement %": None,
                    "Best Median (ms)": None,
                    "Iterations": 0,
                    "LLM Calls": 0,
                    "Tokens": 0,
                })
                continue
            orig_med = res.original_benchmark.median_ms if res.original_benchmark else 0
            best_cand = res.selected or (
                next((c for c in res.candidates if c.eligible and c.benchmark and c.benchmark.median_ms > 0), None)
            )
            if best_cand and best_cand.benchmark and best_cand.benchmark.median_ms > 0 and orig_med > 0:
                imp = round((1 - best_cand.benchmark.median_ms / orig_med) * 100, 2)
                median = best_cand.benchmark.median_ms
            else:
                imp = None
                median = None
            rows.append({
                "Mode": MODE_LABELS.get(name, name),
                "Best Semantic": best_cand.semantic_status.value if best_cand else (
                    res.candidates[-1].semantic_status.value if res.candidates else "N/A"
                ),
                "Improvement %": imp,
                "Best Median (ms)": median,
                "Iterations": len(res.candidates),
                "LLM Calls": res.usage.llm_calls,
                "Tokens": res.usage.total_tokens,
            })
        df = pd.DataFrame(rows)
        st.dataframe(df, use_container_width=True)
    except ImportError:
        for name, res in results.items():
            st.write(f"**{name}:** {res if isinstance(res, str) else 'completed'}")

    # Detail expanders
    for name, res in results.items():
        if isinstance(res, str):
            st.error(f"**{name}:** {res}")
            continue
        cand = res.selected or (res.candidates[-1] if res.candidates else None)
        with st.expander(f"📝 {MODE_LABELS.get(name, name)}", expanded=False):
            if cand:
                st.code(cand.sql or "(empty)", language="sql")
                if cand.reasoning:
                    st.markdown(f"**Reasoning:** {cand.reasoning}")
                if cand.benchmark:
                    st.text(f"Median: {cand.benchmark.median_ms:.2f} ms | Cost: {cand.benchmark.estimated_cost:.1f}")
            else:
                st.warning("No candidate generated.")

    # Chart
    try:
        import plotly.graph_objects as go

        chart_data = {name: res for name, res in results.items() if not isinstance(res, str)}
        if chart_data:
            names, orig_times, opt_times = [], [], []
            for name, res in chart_data.items():
                cand = res.selected or next(
                    (c for c in res.candidates if c.eligible and c.benchmark and c.benchmark.median_ms > 0), None
                )
                if cand and cand.benchmark and cand.benchmark.median_ms > 0:
                    names.append(MODE_LABELS.get(name, name))
                    orig_times.append(res.original_benchmark.median_ms if res.original_benchmark else 0)
                    opt_times.append(cand.benchmark.median_ms)
            if names:
                fig = go.Figure()
                fig.add_trace(go.Bar(name="Original", x=names, y=orig_times, marker_color="#636EFA"))
                fig.add_trace(go.Bar(name="Optimised", x=names, y=opt_times, marker_color="#00CC96"))
                fig.update_layout(
                    title="Execution Time Comparison (median ms)",
                    barmode="group",
                    yaxis_title="Median Execution Time (ms)",
                    template="plotly_white",
                )
                st.plotly_chart(fig, use_container_width=True)
    except ImportError:
        pass
