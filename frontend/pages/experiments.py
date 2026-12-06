"""Experiments page — browse, filter, inspect, and export past runs."""
from __future__ import annotations

import json

import streamlit as st

from backend.optimizer.experiment_manager import delete_experiment, get_experiment, list_experiments
from frontend.state import get_settings


def render() -> None:
    st.title("🧪 Experiments")

    db_path = str(get_settings().experiment_db_path)
    exps = list_experiments(db_path=db_path, limit=500)
    if not exps:
        st.info("No experiments recorded yet. Run an optimisation first.")
        return

    # Filters & table
    try:
        import pandas as pd

        df = pd.DataFrame(exps)
        f1, f2 = st.columns(2)
        with f1:
            modes = sorted(df["mode"].dropna().unique().tolist()) if "mode" in df.columns else []
            sel_modes = st.multiselect("Filter by mode", modes, default=modes)
        with f2:
            complexities = sorted(c for c in df["complexity"].dropna().unique().tolist() if c) if "complexity" in df.columns else []
            sel_cx = st.multiselect("Filter by complexity", complexities, default=complexities)

        filtered = df.copy()
        if sel_modes and "mode" in filtered.columns:
            filtered = filtered[filtered["mode"].isin(sel_modes)]
        if sel_cx and "complexity" in filtered.columns:
            filtered = filtered[filtered["complexity"].isin(sel_cx)]

        display_cols = [
            "id", "created_at", "query_hash", "mode", "complexity",
            "complexity_score", "iterations_used", "total_tokens",
            "improvement_pct", "original_median_ms", "final_median_ms", "success",
        ]
        available = [c for c in display_cols if c in filtered.columns]
        st.dataframe(filtered[available], use_container_width=True, height=300)

        csv = filtered.to_csv(index=False)
        st.download_button("📥 Export filtered CSV", csv, "promptopt_experiments.csv", "text/csv")
    except ImportError:
        for e in exps[:20]:
            imp = e.get("improvement_pct")
            imp_str = f"{imp:+.1f}%" if imp is not None else "N/A"
            st.text(f"#{e['id']}  {str(e.get('created_at', ''))[:16]}  {e.get('mode', '')}  imp={imp_str}")

    st.divider()

    # Detail view (persist selected ID in session_state so Delete works across reruns)
    exp_ids = [int(e["id"]) for e in exps]
    default_id = st.session_state.get("selected_exp_id", exp_ids[0])
    if default_id not in exp_ids:
        default_id = exp_ids[0]

    col_sel, col_btn = st.columns([3, 1])
    with col_sel:
        exp_id = st.selectbox("Select experiment #", exp_ids, index=exp_ids.index(default_id))
    with col_btn:
        st.write("")
        if st.button("Load", use_container_width=True):
            st.session_state["selected_exp_id"] = int(exp_id)

    active_id = st.session_state.get("selected_exp_id")
    if not active_id:
        return

    exp = get_experiment(int(active_id), db_path=db_path)
    if not exp:
        st.warning("Selected experiment no longer exists.")
        st.session_state.pop("selected_exp_id", None)
        return

    st.subheader(f"Experiment #{exp['id']}")
    st.text(
        f"Created: {exp.get('created_at', '')} | Hash: {exp.get('query_hash', '')} | "
        f"Mode: {exp.get('mode', '')} | Complexity: {exp.get('complexity', '')} ({exp.get('complexity_score', 0)})"
    )

    st.markdown("**Original SQL:**")
    st.code(exp.get("original_sql", ""), language="sql")

    if exp.get("final_sql") and not exp.get("final_is_original"):
        st.markdown("**Selected optimised SQL:**")
        st.code(exp["final_sql"], language="sql")

    orig_ms = exp.get("original_median_ms")
    final_ms = exp.get("final_median_ms")
    imp = exp.get("improvement_pct")

    mc1, mc2, mc3, mc4 = st.columns(4)
    mc1.metric("Original median", f"{orig_ms:.2f} ms" if orig_ms is not None else "N/A")
    mc2.metric("Final median", f"{final_ms:.2f} ms" if final_ms is not None else "N/A")
    mc3.metric("Improvement", f"{imp:+.1f}%" if imp is not None else "N/A")
    mc4.metric("Total tokens", f"{exp.get('total_tokens') or 0:,}")

    # Candidates
    if exp.get("candidates"):
        st.subheader("Candidates")
        for c in exp["candidates"]:
            emoji = "✅" if c.get("selected") else ("☑️" if c.get("eligible") else "❌")
            with st.expander(f"{emoji} Iter {(c.get('iteration') or 0) + 1}: {c.get('strategy', '')}"):
                st.code(c.get("sql") or "(empty)", language="sql")
                med_val = c.get("median_ms")
                med_str = f"{med_val:.2f} ms" if med_val is not None else "N/A"
                st.text(
                    f"Safety: {c.get('safety_status', '')} | Syntax: {c.get('syntax_status', '')} | "
                    f"Semantic: {c.get('semantic_status', '')} | Median: {med_str}"
                )
                if c.get("explanation"):
                    st.markdown(f"**Reasoning:** {c['explanation']}")
                if c.get("error"):
                    st.caption(c["error"])

    # Decisions
    if exp.get("decisions"):
        st.subheader("Strategy Decisions")
        for d in exp["decisions"]:
            st.text(f"  Iter {(d.get('iteration') or 0) + 1}: {d.get('strategy', '')} — [{d.get('rule', '')}] {d.get('reason', '')}")

    # Settings
    with st.expander("Settings snapshot"):
        try:
            st.json(json.loads(exp.get("settings_json") or "{}"))
        except Exception:
            st.text(exp.get("settings_json", ""))

    # Delete
    if st.button(f"🗑️ Delete experiment #{exp['id']}", type="secondary"):
        delete_experiment(int(exp["id"]), db_path=db_path)
        st.session_state.pop("selected_exp_id", None)
        st.rerun()
