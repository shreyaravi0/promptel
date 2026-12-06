"""Optimiser page — the main workflow."""
from __future__ import annotations

import streamlit as st


def render() -> None:
    st.title("⚡ SQL Optimiser")

    # --- Settings ---
    from config import AdaptiveConfig
    from frontend.state import get_settings
    from backend.database.connection import DBConfig, ReadOnlySession, test_connection
    from backend.llm.provider import LLMConfig
    from backend.models import ALL_MODES

    settings = get_settings()
    db_cfg = DBConfig.from_settings(settings)
    llm_cfg = LLMConfig.from_settings(settings)

    # Pre-flight checks
    status = test_connection(db_cfg, timeout_s=3)
    if not status.ok:
        st.error(f"Database not reachable: {status.message}")
        st.info("Go to **⚙️ Settings** to configure your connection.")
        return
    if not llm_cfg.configured:
        st.error("LLM API key not configured. Go to **⚙️ Settings**.")
        return

    # --- Input ---
    col_input, col_opts = st.columns([3, 1])
    with col_input:
        sql_input = st.text_area(
            "SQL Query",
            height=200,
            placeholder="Paste your SELECT query here...",
            help="Only SELECT queries are accepted. The query will be validated for safety before execution.",
        )
    with col_opts:
        strategy_mode = st.selectbox("Strategy", ALL_MODES, index=ALL_MODES.index("adaptive"))
        max_iter = st.slider("Max iterations", 1, 5, settings.max_refinement_iterations)
        bench_runs = st.slider("Benchmark runs", 1, 10, settings.benchmark_runs)

    run_btn = st.button("🚀 Optimise", type="primary", use_container_width=True)

    if not run_btn or not sql_input.strip():
        return

    # --- Run ---
    from backend.optimizer.feedback_loop import LoopConfig, run_optimization
    from backend.optimizer.experiment_manager import save_experiment

    loop_cfg = LoopConfig(
        max_iterations=max_iter,
        benchmark_runs=bench_runs,
        semantic_max_rows=settings.semantic_max_rows,
        strategy_mode=strategy_mode,
        adaptive_cfg=AdaptiveConfig(),
    )

    progress = st.progress(0, text="Starting optimisation...")

    step_count = max_iter * 3 + 3  # rough estimate
    step_i = [0]

    def on_progress(msg: str) -> None:
        step_i[0] += 1
        progress.progress(min(step_i[0] / step_count, 0.99), text=msg)

    try:
        with ReadOnlySession(db_cfg, statement_timeout_ms=settings.statement_timeout_ms) as sess:
            result = run_optimization(sess.conn, sql_input.strip(), llm_cfg, loop_cfg, progress_callback=on_progress)
    except Exception as exc:
        progress.empty()
        st.error(f"Optimisation failed: {type(exc).__name__}: {str(exc)[:500]}")
        return

    progress.progress(1.0, text="Done!")

    # Save experiment
    try:
        exp_id = save_experiment(result, settings.redacted(), db_path=str(settings.experiment_db_path))
        st.caption(f"Experiment saved as #{exp_id}")
    except Exception as exc:
        st.caption(f"Could not save experiment: {exc}")

    # --- Results ---
    st.divider()
    st.subheader("Results")

    # Complexity
    if result.complexity:
        c = result.complexity
        st.info(f"**Complexity:** {c.level.value} (score {c.score}) — {', '.join(c.reasons)}")

    # Candidates
    if result.candidates:
        st.subheader("Candidates")
        for i, cand in enumerate(result.candidates):
            emoji = "✅" if cand.selected else ("☑️" if cand.eligible else "❌")
            with st.expander(f"{emoji} Iteration {cand.iteration + 1}: {cand.strategy.value}", expanded=cand.selected):
                st.code(cand.sql or "(no SQL generated)", language="sql")
                col_v1, col_v2, col_v3 = st.columns(3)
                col_v1.metric("Safety", cand.safety_status.value)
                col_v2.metric("Syntax", cand.syntax_status.value)
                col_v3.metric("Semantic", cand.semantic_status.value)
                if cand.reasoning:
                    st.markdown(f"**Reasoning:** {cand.reasoning}")
                if cand.changes:
                    st.markdown("**Changes:** " + " · ".join(cand.changes))
                if cand.benchmark and cand.benchmark.median_ms > 0:
                    orig_med = result.original_benchmark.median_ms if result.original_benchmark else 0
                    imp = (1 - cand.benchmark.median_ms / orig_med) * 100 if orig_med > 0 else 0
                    bc1, bc2, bc3 = st.columns(3)
                    bc1.metric("Median (ms)", f"{cand.benchmark.median_ms:.2f}")
                    bc2.metric("Original (ms)", f"{orig_med:.2f}")
                    bc3.metric("Improvement", f"{imp:+.1f}%")
                if cand.notes:
                    st.caption(cand.notes)

    # Strategy decisions
    if result.decisions:
        st.subheader("Strategy Decisions")
        for d in result.decisions:
            st.text(f"  Iter {d.iteration + 1}: {d.strategy.value} — [{d.rule}] {d.reason}")

    # Selected
    st.divider()
    if result.selected:
        st.success("✅ **Selected optimised query:**")
        st.code(result.selected.sql, language="sql")
        if result.selected.benchmark and result.original_benchmark:
            from backend.benchmarking.runner import improvement_pct
            imp = improvement_pct(result.original_benchmark, result.selected.benchmark)
            mc1, mc2, mc3 = st.columns(3)
            mc1.metric("Original median", f"{result.original_benchmark.median_ms:.2f} ms")
            mc2.metric("Optimised median", f"{result.selected.benchmark.median_ms:.2f} ms")
            mc3.metric("Improvement", f"{imp:+.1f}%")
    else:
        st.warning("No candidate improved on the original query.")

    # Usage
    st.caption(
        f"LLM calls: {result.usage.llm_calls} | "
        f"Tokens: {result.usage.total_tokens:,} | "
        f"Failed: {result.usage.failed_calls}"
    )
