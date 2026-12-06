"""Tests for backend.validation.safety_validator."""
from backend.validation.safety_validator import validate_safety, is_safe, UnsafeSQLError, assert_safe
import pytest


def test_safe_select():
    assert is_safe("SELECT * FROM orders WHERE total > 100")


def test_safe_cte():
    sql = "WITH t AS (SELECT 1) SELECT * FROM t"
    assert is_safe(sql)


def test_unsafe_insert():
    reasons = validate_safety("INSERT INTO orders VALUES (1, 2, 3)")
    assert any("INSERT INTO" in r for r in reasons)


def test_unsafe_drop():
    reasons = validate_safety("DROP TABLE orders")
    assert any("DROP" in r for r in reasons)


def test_unsafe_delete():
    assert not is_safe("DELETE FROM orders WHERE id = 1")


def test_unsafe_multi_statement():
    reasons = validate_safety("SELECT 1; SELECT 2")
    assert any("Multiple" in r for r in reasons)


def test_empty_query():
    reasons = validate_safety("")
    assert any("Empty" in r for r in reasons)


def test_assert_safe_raises():
    with pytest.raises(UnsafeSQLError):
        assert_safe("DROP TABLE orders")


def test_assert_safe_passes():
    assert_safe("SELECT 1")  # should not raise
