"""Plan Analyser page — visualise EXPLAIN plans."""
from __future__ import annotations

import streamlit as st


def render() -> None:
    st.title("📊 Plan Analyser")
    st.markdown("Visualise and compare PostgreSQL execution plans.")

    from frontend.state import get_settings
    from backend.database.connection import DBConfig, ReadOnlySession, test_connection

    settings = get_settings()
    db_cfg = DBConfig.from_settings(settings)

    status = test_connection(db_cfg, timeout_s=3)
    if not status.ok:
        st.error(f"Database not reachable: {status.message}")
        return

    sql_input = st.text_area("SQL Query", height=180, placeholder="Paste a SELECT query to analyse its plan...")
    col1, col2 = st.columns(2)
    with col1:
        do_analyze = st.checkbox("Run EXPLAIN ANALYZE (executes query)", value=False)
    with col2:
        do_buffers = st.checkbox("Include buffer statistics", value=do_analyze)

    if not st.button("🔍 Analyse Plan", type="primary") or not sql_input.strip():
        return

    from backend.database.query_executor import explain_plan
    from backend.analyzer.plan_analyzer import analyze_plan

    try:
        with ReadOnlySession(db_cfg, statement_timeout_ms=settings.statement_timeout_ms) as sess:
            plan_json = explain_plan(
                sess.conn, sql_input.strip(),
                analyze=do_analyze, buffers=do_buffers, enforce_safety=True,
            )
            summary = analyze_plan(plan_json)
    except Exception as exc:
        st.error(f"Plan analysis failed: {exc}")
        return

    st.divider()

    # Metrics row
    mc1, mc2, mc3, mc4 = st.columns(4)
    mc1.metric("Est. Cost", f"{summary.total_cost:.1f}")
    mc2.metric("Nodes", summary.node_count)
    mc3.metric("Seq Scans", len(summary.seq_scans))
    mc4.metric("Index Scans", len(summary.index_scans))

    if summary.planning_time_ms is not None:
        tc1, tc2 = st.columns(2)
        tc1.metric("Planning Time", f"{summary.planning_time_ms:.2f} ms")
        if summary.execution_time_ms is not None:
            tc2.metric("Execution Time", f"{summary.execution_time_ms:.2f} ms")

    # Warnings
    if summary.warnings:
        for w in summary.warnings:
            st.warning(w)

    # Plan summary text
    st.subheader("Plan Summary")
    st.code(summary.to_prompt_text(), language="text")

    # Raw JSON
    with st.expander("Raw EXPLAIN JSON"):
        import json
        st.code(json.dumps(plan_json, indent=2, default=str), language="json")

    # Node tree visualisation
    try:
        import plotly.graph_objects as go

        labels, parents, costs, texts = [], [], [], []

        def _walk(node, parent_label=""):
            label = f"{node.node_type}"
            if node.relation:
                label += f" ({node.relation})"
            # Ensure uniqueness
            idx = len(labels)
            unique_label = f"{label} [{idx}]"
            labels.append(unique_label)
            parents.append(parent_label)
            costs.append(node.total_cost)
            hover = f"Cost: {node.total_cost:.1f}<br>Rows: {node.plan_rows}"
            if node.actual_rows is not None:
                hover += f"<br>Actual rows: {node.actual_rows}"
            if node.filter:
                hover += f"<br>Filter: {node.filter[:80]}"
            texts.append(hover)
            for child in node.children:
                _walk(child, unique_label)

        if summary.nodes:
            root = summary.nodes[0]
            _walk(root)
            fig = go.Figure(go.Treemap(
                labels=labels, parents=parents, values=costs,
                textinfo="label+value", hovertext=texts, hoverinfo="text",
                marker=dict(colorscale="Blues"),
            ))
            fig.update_layout(title="Plan Node Tree (cost)", template="plotly_white", height=500)
            st.plotly_chart(fig, use_container_width=True)
    except ImportError:
        pass
