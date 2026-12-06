"""Tests for syntax/semantic validators, LLMConfig, and feedback loop guards."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from backend.llm.provider import LLMConfig
from backend.models import BenchmarkResult, Status, Strategy
from backend.optimizer.feedback_loop import LoopConfig, run_optimization, select_best
from backend.validation.safety_validator import UnsafeSQLError
from backend.validation.semantic_validator import validate_semantic
from backend.validation.syntax_validator import validate_sqlglot
from config import Settings


def test_syntax_validator_valid_and_invalid():
    assert validate_sqlglot("SELECT a, b FROM t WHERE a > 1").status == Status.PASS
    assert validate_sqlglot("SELECT FROM WHERE").status == Status.FAIL
    assert validate_sqlglot("SELECT 1; SELECT 2").status == Status.FAIL


def test_llm_config_from_settings_handles_empty_url_and_none_temp():
    s = Settings(llm_api_key="sk-test1234", llm_base_url="", llm_temperature=None)
    cfg = LLMConfig.from_settings(s)
    assert cfg.base_url == "https://api.openai.com/v1"
    assert cfg.temperature is None


def test_semantic_validator_multiset_and_inconclusive():
    with patch("backend.database.query_executor.fetch_rows") as mock_fetch:
        # Multiset mismatch (different duplicate counts)
        mock_fetch.side_effect = [
            SimpleNamespace(columns=["id"], rows=[(1,), (1,), (2,)], truncated=False, elapsed_ms=1.0),
            SimpleNamespace(columns=["id"], rows=[(1,), (2,), (2,)], truncated=False, elapsed_ms=1.0),
        ]
        res = validate_semantic(None, "SELECT id FROM t", "SELECT id FROM t", check_order=False)
        assert res.status == Status.FAIL

        # Truncated -> INCONCLUSIVE
        mock_fetch.side_effect = [
            SimpleNamespace(columns=["id"], rows=[(1,)], truncated=True, elapsed_ms=1.0),
            SimpleNamespace(columns=["id"], rows=[(1,)], truncated=False, elapsed_ms=1.0),
        ]
        res2 = validate_semantic(None, "SELECT id FROM t", "SELECT id FROM t", check_order=False)
        assert res2.status == Status.INCONCLUSIVE


def test_feedback_loop_rejects_unsafe_original_sql():
    cfg = LLMConfig(api_key="sk-test")
    with pytest.raises(UnsafeSQLError):
        run_optimization(None, "DROP TABLE orders", cfg, LoopConfig())


def test_inconclusive_candidate_not_selected():
    from backend.models import CandidateRecord

    orig = BenchmarkResult(median_ms=100.0)
    c = CandidateRecord(
        iteration=0,
        strategy=Strategy.ZERO_SHOT,
        sql="SELECT 1",
        semantic_status=Status.INCONCLUSIVE,
        benchmark=BenchmarkResult(median_ms=10.0),
        eligible=False,
    )
    assert select_best([c], orig) is None
