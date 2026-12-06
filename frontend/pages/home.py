"""Home / Dashboard page."""
from __future__ import annotations

import streamlit as st


def render() -> None:
    st.title("⚡ PromptOpt")
    st.markdown(
        "**Adaptive Prompt Engineering Framework for Semantics-Preserving "
        "SQL Query Optimisation Using Execution Feedback**"
    )

    st.divider()

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Prompt Strategies", "5 + adaptive")
    with col2:
        st.metric("Validation Layers", "3 (safety · syntax · semantic)")
    with col3:
        st.metric("Feedback Loop", "Up to 3 iterations")

    st.divider()

    st.subheader("How It Works")
    st.markdown("""
1. **Analyse** — Parse the SQL query via SQLGlot, extract structural features, and classify complexity (Simple / Moderate / Complex).
2. **Select Strategy** — The adaptive selector picks the best prompt engineering strategy based on complexity and features.
3. **Generate** — The LLM produces an optimised query using the selected strategy's prompt template with schema + plan context.
4. **Validate** — Three-layer validation: safety (no mutations), syntax (parse + PREPARE), semantic (multiset equivalence on live data).
5. **Benchmark** — EXPLAIN ANALYZE with multiple runs; median execution time comparison against the original.
6. **Refine** — If the candidate fails or can be improved, the feedback loop triggers another iteration with richer context.
7. **Record** — Every run is tracked in SQLite for reproducibility and research comparison.
    """)

    st.divider()

    st.subheader("Quick Start")
    st.info(
        "1. Go to **⚙️ Settings** and configure your database connection and LLM API key.\n"
        "2. Test the connection.\n"
        "3. Navigate to **⚡ Optimiser** and paste a SQL query.\n"
        "4. Review candidates, benchmarks, and strategy decisions in the results."
    )

    # Show connection status if already configured
    try:
        from frontend.state import get_settings
        from backend.database.connection import DBConfig, test_connection

        s = get_settings()
        cfg = DBConfig.from_settings(s)
        status = test_connection(cfg, timeout_s=3)
        if status.ok:
            st.success(f"✅ Database: {cfg.display()} (PostgreSQL {status.server_version})")
        else:
            st.warning(f"⚠️ Database: {status.message}")
        if s.llm_configured():
            st.success(f"✅ LLM: {s.llm_model} at {s.llm_base_url or 'https://api.openai.com/v1'}")
        else:
            st.warning("⚠️ LLM API key not configured")
    except Exception as exc:
        st.caption(f"Could not check status: {exc}")

    # Recent experiments
    try:
        from backend.optimizer.experiment_manager import list_experiments

        exps = list_experiments(limit=5)
        if exps:
            st.subheader("Recent Experiments")
            for e in exps:
                imp = e.get("improvement_pct")
                imp_str = f"{imp:+.1f}%" if imp is not None else "N/A"
                st.text(
                    f"#{e['id']}  {str(e.get('created_at', ''))[:16]}  "
                    f"{str(e.get('complexity', '')):>8}  "
                    f"mode={str(e.get('mode', '')):<18}  "
                    f"improvement={imp_str}"
                )
    except Exception:
        pass
