"""Shared Streamlit session-state helpers for PromptOpt."""
from __future__ import annotations

import streamlit as st

from config import Settings

_SETTINGS_KEY = "promptopt_settings"


def get_settings() -> Settings:
    """Return the active Settings instance (session overrides or env defaults)."""
    if _SETTINGS_KEY not in st.session_state:
        st.session_state[_SETTINGS_KEY] = Settings()
    return st.session_state[_SETTINGS_KEY]


def set_settings(settings: Settings) -> None:
    """Store updated Settings in session state."""
    st.session_state[_SETTINGS_KEY] = settings
