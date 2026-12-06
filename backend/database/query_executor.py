"""Controlled, read-only query execution.

Every statement executed here is first passed through the AST-based safety
validator (defence in depth: callers validate too). Execution happens in a
savepoint inside the session's read-only snapshot transaction.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, List, Optional

from backend.utils.sql_utils import strip_trailing_semicolon
from backend.validation.safety_validator import UnsafeSQLError, assert_safe


@dataclass
class QueryResult:
    columns: List[str]
    rows: List[tuple]
    truncated: bool  # True when more rows existed than ``max_rows``
    elapsed_ms: float  # wall-clock time of execute+fetch (informational; benchmarking uses EXPLAIN ANALYZE)


def fetch_rows(conn: Any, sql: str, max_rows: int, enforce_safety: bool = True) -> QueryResult:
    """Execute a validated SELECT and fetch at most ``max_rows`` rows (+1 to detect truncation)."""
    if enforce_safety:
        assert_safe(sql)
    sql = strip_trailing_semicolon(sql)
    start = time.perf_counter()
    with conn.transaction():  # savepoint: an error/timeout leaves the snapshot txn usable
        cur = conn.cursor()
        cur.execute(sql)
        columns = [d.name for d in (cur.description or [])]
        rows = cur.fetchmany(max_rows + 1)
    elapsed = (time.perf_counter() - start) * 1000.0
    truncated = len(rows) > max_rows
    return QueryResult(columns, [tuple(r) for r in rows[:max_rows]], truncated, elapsed)


def explain_plan(
    conn: Any,
    sql: str,
    analyze: bool = False,
    buffers: bool = False,
    enforce_safety: bool = True,
) -> dict:
    """Return the root object of ``EXPLAIN (FORMAT JSON ...)`` for a validated SELECT.

    ``analyze=False`` never executes the query (preliminary plan inspection).
    ``analyze=True`` executes it; only call this on the isolated test database inside the
    read-only session after safety validation.
    """
    if enforce_safety:
        assert_safe(sql)
    sql = strip_trailing_semicolon(sql)
    opts = ["FORMAT JSON"]
    if analyze:
        opts.insert(0, "ANALYZE")
        opts.append("TIMING ON")
    if buffers or analyze:
        opts.append("BUFFERS")
    opts.append("SETTINGS" if False else "VERBOSE OFF")
    with conn.transaction():
        cur = conn.cursor()
        cur.execute(f"EXPLAIN ({', '.join(opts)}) {sql}")
        raw = cur.fetchone()[0]
    if isinstance(raw, (str, bytes)):
        raw = json.loads(raw)
    return raw[0] if isinstance(raw, list) else raw
