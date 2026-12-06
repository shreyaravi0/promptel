"""Research Analytics page — aggregate charts for fixed vs adaptive evaluation."""
from __future__ import annotations

import streamlit as st

from backend.optimizer.experiment_manager import (
    get_complexity_stats,
    get_mode_stats,
    get_strategy_stats,
    list_experiments,
)
from frontend.state import get_settings


def render() -> None:
    st.title("📈 Research Analytics")
    st.markdown("Aggregate experimental metrics across all stored optimisation runs.")

    db_path = str(get_settings().experiment_db_path)
    mode_stats = get_mode_stats(db_path=db_path)
    strat_stats = get_strategy_stats(db_path=db_path)
    complexity_stats = get_complexity_stats(db_path=db_path)
    experiments = list_experiments(db_path=db_path, limit=1000)

    if not experiments:
        st.info("No experiments to analyse. Run some optimisations first.")
        return

    # Overview metrics
    st.subheader("Overview")
    total_exp = len(experiments)
    improved = sum(1 for e in experiments if (e.get("improvement_pct") or 0) > 0)
    succeeded = sum(1 for e in experiments if e.get("success") == 1)
    avg_imp_vals = [e["improvement_pct"] for e in experiments if e.get("improvement_pct") is not None]
    total_tokens = sum(e.get("total_tokens") or 0 for e in experiments)
    total_calls = sum(e.get("llm_calls") or 0 for e in experiments)

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Total Runs", total_exp)
    col2.metric("Improved", f"{improved} ({improved / total_exp * 100:.0f}%)")
    col3.metric("Success Rate", f"{succeeded / total_exp * 100:.1f}%")
    col4.metric("Avg Improvement", f"{sum(avg_imp_vals) / len(avg_imp_vals):.1f}%" if avg_imp_vals else "N/A")
    col5.metric("Total Tokens / Calls", f"{total_tokens:,} / {total_calls}")

    st.divider()

    # Fixed vs Adaptive Mode Comparison
    if mode_stats:
        st.subheader("Fixed vs Adaptive Mode Comparison")
        try:
            import pandas as pd
            import plotly.express as px

            df_mode = pd.DataFrame(mode_stats)
            df_mode["sql_validity_rate_%"] = (
                df_mode["total_syntax_ok"] / df_mode["total_candidates"].replace(0, pd.NA) * 100
            ).round(1)
            df_mode["semantic_equiv_rate_%"] = (
                df_mode["total_semantic_pass"] / df_mode["total_candidates"].replace(0, pd.NA) * 100
            ).round(1)
            df_mode["opt_success_rate_%"] = (
                df_mode["success_count"] / df_mode["total_runs"].replace(0, pd.NA) * 100
            ).round(1)
            st.dataframe(df_mode, use_container_width=True)

            c1, c2 = st.columns(2)
            with c1:
                fig_m1 = px.bar(
                    df_mode, x="mode", y="opt_success_rate_%",
                    title="Optimization Success Rate by Mode (%)",
                    color="mode", template="plotly_white",
                )
                st.plotly_chart(fig_m1, use_container_width=True)
            with c2:
                fig_m2 = px.bar(
                    df_mode, x="mode", y="avg_tokens",
                    title="Average Token Consumption by Mode",
                    color="mode", template="plotly_white",
                )
                st.plotly_chart(fig_m2, use_container_width=True)
        except ImportError:
            for m in mode_stats:
                st.text(f"{m['mode']}: runs={m['total_runs']}, avg_imp={m.get('avg_improvement_pct', 'N/A')}")

    st.divider()

    # Candidate-level Strategy Effectiveness
    if strat_stats:
        st.subheader("Candidate-Level Strategy Effectiveness")
        try:
            import pandas as pd
            import plotly.express as px

            df_strat = pd.DataFrame(strat_stats)
            df_strat["validity_rate_%"] = (df_strat["valid_count"] / df_strat["total"] * 100).round(1)
            df_strat["semantic_rate_%"] = (df_strat["semantic_pass_count"] / df_strat["total"] * 100).round(1)
            st.dataframe(df_strat, use_container_width=True)

            c1, c2 = st.columns(2)
            with c1:
                fig = px.bar(
                    df_strat, x="strategy", y="semantic_rate_%",
                    title="Semantic Equivalence Rate (%)",
                    color="strategy", template="plotly_white",
                )
                st.plotly_chart(fig, use_container_width=True)
            with c2:
                fig2 = px.bar(
                    df_strat, x="strategy", y="avg_improvement",
                    title="Average Improvement by Strategy (%)",
                    color="strategy", template="plotly_white",
                )
                st.plotly_chart(fig2, use_container_width=True)
        except ImportError:
            for s in strat_stats:
                st.text(f"{s['strategy']}: total={s['total']}, eligible={s['eligible_count']}, avg_imp={s.get('avg_improvement', 'N/A')}")

    st.divider()

    # Complexity breakdown
    if complexity_stats:
        st.subheader("Complexity Breakdown")
        try:
            import pandas as pd
            import plotly.express as px

            df_cx = pd.DataFrame(complexity_stats)
            st.dataframe(df_cx, use_container_width=True)
            if not df_cx.empty:
                fig = px.bar(
                    df_cx, x="complexity", y="avg_improvement",
                    title="Average Improvement by Complexity Level",
                    color="complexity", template="plotly_white",
                )
                st.plotly_chart(fig, use_container_width=True)
        except ImportError:
            for c in complexity_stats:
                st.text(f"{c['complexity']}: total={c['total']}, avg_imp={c.get('avg_improvement', 'N/A')}")

    st.divider()

    # Improvement over time
    st.subheader("Improvement Over Time")
    try:
        import pandas as pd
        import plotly.express as px

        df_exp = pd.DataFrame(experiments)
        if "created_at" in df_exp.columns and "improvement_pct" in df_exp.columns:
            df_exp["created_at"] = pd.to_datetime(df_exp["created_at"])
            df_valid = df_exp.dropna(subset=["improvement_pct"])
            if not df_valid.empty:
                fig = px.scatter(
                    df_valid, x="created_at", y="improvement_pct",
                    color="mode", hover_data=["query_hash", "complexity"],
                    title="Improvement Over Time",
                    labels={"improvement_pct": "Improvement (%)", "created_at": "Date"},
                    template="plotly_white",
                )
                st.plotly_chart(fig, use_container_width=True)
    except ImportError:
        st.info("Install plotly and pandas for charts.")

    # Export
    st.divider()
    st.subheader("Export")
    try:
        import pandas as pd

        df_all = pd.DataFrame(experiments)
        csv = df_all.to_csv(index=False)
        st.download_button("📥 Download experiments CSV", csv, "promptopt_experiments.csv", "text/csv")
    except ImportError:
        st.info("Install pandas for CSV export.")
