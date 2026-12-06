"""Tests for backend.utils.sql_utils."""
from backend.utils.sql_utils import normalize_sql_text, query_hash, extract_json_object, split_sql_file


def test_normalize_whitespace():
    raw = "  SELECT   a,\n   b  FROM   t  WHERE  x = 1  "
    expected = "select a, b from t where x = 1"
    assert normalize_sql_text(raw) == expected


def test_normalize_preserves_string_literals():
    raw = "SELECT * FROM t WHERE name = 'Hello   World'"
    result = normalize_sql_text(raw)
    assert "'Hello   World'" in result


def test_query_hash_deterministic():
    sql = "SELECT 1"
    assert query_hash(sql) == query_hash(sql)
    assert len(query_hash(sql)) == 12


def test_query_hash_different_for_different_sql():
    assert query_hash("SELECT 1") != query_hash("SELECT 2")


def test_extract_json_object_plain():
    text = '{"optimized_sql": "SELECT 1", "reasoning": "none", "changes": []}'
    result = extract_json_object(text)
    assert result is not None
    assert result["optimized_sql"] == "SELECT 1"


def test_extract_json_object_fenced():
    text = '```json\n{"optimized_sql": "SELECT 1", "reasoning": "x", "changes": []}\n```'
    result = extract_json_object(text)
    assert result is not None
    assert result["optimized_sql"] == "SELECT 1"


def test_extract_json_object_none():
    assert extract_json_object("no json here") is None


def test_split_sql_file():
    content = "-- name: simple\nSELECT 1;\n\n-- name: complex\nSELECT * FROM t;"
    result = split_sql_file(content)
    assert len(result) == 2
    assert result[0][0] == "simple"
    assert "SELECT 1" in result[0][1]
