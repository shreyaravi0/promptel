"""PromptOpt — Streamlit entry point.

Run with: streamlit run frontend/app.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# Ensure project root is on sys.path
_root = str(Path(__file__).resolve().parent.parent)
if _root not in sys.path:
    sys.path.insert(0, _root)

import streamlit as st

st.set_page_config(
    page_title="PromptOpt — SQL Optimisation",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Sidebar navigation
# ---------------------------------------------------------------------------

PAGES = {
    "🏠 Home": "home",
    "⚡ Optimiser": "optimizer",
    "🔀 Strategy Comparison": "strategy_comparison",
    "📊 Plan Analyser": "plan_analyzer",
    "🧪 Experiments": "experiments",
    "📈 Research Analytics": "research_analytics",
    "⚙️ Settings": "settings",
}

with st.sidebar:
    st.title("PromptOpt")
    st.caption("Adaptive Prompt Engineering for SQL Optimisation")
    st.divider()
    page = st.radio("Navigation", list(PAGES.keys()), label_visibility="collapsed")

page_key = PAGES[page]  # type: ignore[index]

# ---------------------------------------------------------------------------
# Page routing
# ---------------------------------------------------------------------------

if page_key == "home":
    from frontend.pages import home

    home.render()
elif page_key == "optimizer":
    from frontend.pages import optimizer

    optimizer.render()
elif page_key == "strategy_comparison":
    from frontend.pages import strategy_comparison

    strategy_comparison.render()
elif page_key == "plan_analyzer":
    from frontend.pages import plan_analyzer

    plan_analyzer.render()
elif page_key == "experiments":
    from frontend.pages import experiments

    experiments.render()
elif page_key == "research_analytics":
    from frontend.pages import research_analytics

    research_analytics.render()
elif page_key == "settings":
    from frontend.pages import settings_page

    settings_page.render()
