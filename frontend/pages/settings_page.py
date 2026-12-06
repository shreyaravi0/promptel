"""Settings page — configure DB, LLM, and system parameters."""
from __future__ import annotations

from dataclasses import replace

import streamlit as st
from pydantic import SecretStr

from backend.database.connection import DBConfig, ReadOnlySession, test_connection
from backend.database.schema_extractor import list_tables
from backend.database.statistics import database_overview
from backend.llm.provider import LLMConfig, call_llm
from frontend.state import get_settings, set_settings


def render() -> None:
    st.title("⚙️ Settings")

    settings = get_settings()

    # --- Database ---
    st.subheader("🗄️ Database Connection")
    st.caption("Configure PostgreSQL connection. Use the read-only `promptopt_ro` role.")

    with st.form("db_form"):
        col1, col2 = st.columns(2)
        with col1:
            db_host = st.text_input("Host", value=settings.db_host)
            db_port = st.number_input("Port", value=int(settings.db_port), min_value=1, max_value=65535)
            db_name = st.text_input("Database", value=settings.db_name)
        with col2:
            db_user = st.text_input("User", value=settings.db_user)
            db_pass = st.text_input("Password", type="password", value=settings.db_password or "")

        c_apply, c_test = st.columns(2)
        apply_db_btn = c_apply.form_submit_button("💾 Apply DB Settings", use_container_width=True)
        test_btn = c_test.form_submit_button("🔌 Apply & Test Connection", use_container_width=True)

    if apply_db_btn or test_btn:
        settings = replace(
            settings,
            db_host=db_host.strip(),
            db_port=int(db_port),
            db_name=db_name.strip(),
            db_user=db_user.strip(),
            db_password=db_pass,
        )
        set_settings(settings)
        if apply_db_btn:
            st.success("✅ Database settings applied for this session.")

    if test_btn:
        cfg = DBConfig(
            host=db_host.strip(),
            port=int(db_port),
            dbname=db_name.strip(),
            user=db_user.strip(),
            password=SecretStr(db_pass or ""),
        )
        status = test_connection(cfg, timeout_s=5)
        if status.ok:
            st.success(f"✅ Connected! PostgreSQL {status.server_version}")
            for w in status.warnings:
                st.warning(w)
            try:
                with ReadOnlySession(cfg) as sess:
                    overview = database_overview(sess.conn)
                    tables = list_tables(sess.conn)
                st.text(f"Database size: {overview['size_bytes'] / 1024 / 1024:.1f} MB | Tables: {overview['user_tables']}")
                for t in tables:
                    rows = t["approx_rows"]
                    rows_str = f"~{rows:,} rows" if rows is not None else "rows unknown"
                    st.text(f"  {t['name']}: {rows_str}")
            except Exception as exc:
                st.caption(f"Could not read schema: {exc}")
        else:
            st.error(f"❌ {status.message}")

    st.divider()

    # --- LLM ---
    st.subheader("🤖 LLM Configuration")
    st.caption("Any OpenAI-compatible endpoint (OpenAI, Azure, Ollama, vLLM, LM Studio, Gemini OpenAI compat).")

    with st.form("llm_form"):
        llm_key = st.text_input("API Key", type="password", value=settings.llm_api_key or "")
        llm_url = st.text_input("Base URL", value=settings.llm_base_url or "https://api.openai.com/v1")
        llm_model = st.text_input("Model", value=settings.llm_model)
        col_t, col_m = st.columns(2)
        with col_t:
            use_temp = st.checkbox("Send temperature", value=settings.llm_temperature is not None)
            default_temp = float(settings.llm_temperature) if settings.llm_temperature is not None else 0.0
            llm_temp = st.slider("Temperature", 0.0, 2.0, default_temp, 0.05)
        with col_m:
            llm_max = st.number_input("Max tokens", value=int(settings.llm_max_tokens), min_value=64, max_value=16384)

        c_lapply, c_ltest = st.columns(2)
        apply_llm_btn = c_lapply.form_submit_button("💾 Apply LLM Settings", use_container_width=True)
        llm_btn = c_ltest.form_submit_button("💡 Apply & Test LLM", use_container_width=True)

    if apply_llm_btn or llm_btn:
        settings = replace(
            settings,
            llm_api_key=llm_key.strip(),
            llm_base_url=llm_url.strip(),
            llm_model=llm_model.strip(),
            llm_temperature=float(llm_temp) if use_temp else None,
            llm_max_tokens=int(llm_max),
        )
        set_settings(settings)
        if apply_llm_btn:
            st.success("✅ LLM settings applied for this session.")

    if llm_btn:
        test_cfg = LLMConfig(
            api_key=llm_key.strip(),
            base_url=llm_url.strip() or "https://api.openai.com/v1",
            model=llm_model.strip(),
            temperature=0.0 if use_temp else None,
            max_tokens=64,
        )
        try:
            resp = call_llm(test_cfg, "You are a test assistant.", "Reply with exactly: OK")
            st.success(f"✅ LLM responded (model: {resp.model}, latency: {resp.latency_ms:.0f} ms)")
            st.text(f"Response: {resp.content[:200]}")
        except Exception as exc:
            st.error(f"❌ LLM error: {type(exc).__name__}: {str(exc)[:300]}")

    st.divider()

    # --- Optimisation ---
    st.subheader("🔧 Optimisation Parameters")
    with st.form("opt_form"):
        oc1, oc2 = st.columns(2)
        with oc1:
            max_iter = st.number_input("Max refinement iterations", min_value=1, max_value=10, value=int(settings.max_refinement_iterations))
            bench_runs = st.number_input("Benchmark runs", min_value=1, max_value=20, value=int(settings.benchmark_runs))
        with oc2:
            stmt_timeout = st.number_input("Statement timeout (ms)", min_value=1000, max_value=300000, value=int(settings.statement_timeout_ms), step=1000)
            sem_rows = st.number_input("Semantic max rows", min_value=100, max_value=500000, value=int(settings.semantic_max_rows), step=1000)

        if st.form_submit_button("💾 Apply Optimisation Parameters"):
            settings = replace(
                settings,
                max_refinement_iterations=int(max_iter),
                benchmark_runs=int(bench_runs),
                statement_timeout_ms=int(stmt_timeout),
                semantic_max_rows=int(sem_rows),
            )
            set_settings(settings)
            st.success("✅ Optimisation parameters applied for this session.")

    st.divider()

    # --- Environment ---
    st.subheader("📋 Active Configuration")
    st.caption("Current configuration (secrets redacted).")
    st.json(settings.redacted())

    st.info(
        "💡 Session changes take effect immediately across all pages. "
        "To persist across restarts, set environment variables or edit `.env` (prefixed with `PROMPTOPT_`)."
    )
