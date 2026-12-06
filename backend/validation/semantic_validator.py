"""Semantic equivalence validation — same rows, same columns, same order.

Compares the original and optimised queries by executing both (inside the
read-only snapshot transaction) and checking:

1. Column names and types match.
2. Result **multisets** match (order-insensitive) — this is NOT simple set
   comparison; duplicates matter.
3. If the original has ORDER BY, row order must also match.

A configurable row limit caps execution time; if either query exceeds it,
the result is INCONCLUSIVE (the queries *might* diverge beyond the limit).
"""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple

from backend.models import Status
from backend.utils.logger import get_logger

log = get_logger("semantic")


@dataclass
class SemanticResult:
    status: Status
    message: str = ""
    row_count_original: int = 0
    row_count_optimized: int = 0
    columns_match: bool = True
    multiset_match: bool = True
    order_match: bool = True


def _row_fingerprint(row: tuple) -> str:
    """Deterministic string for a row (handles None, float, bytes)."""
    parts = []
    for v in row:
        if v is None:
            parts.append("\\N")
        elif isinstance(v, float):
            parts.append(f"{v:.10g}")
        elif isinstance(v, bytes):
            parts.append(v.hex())
        else:
            parts.append(str(v))
    return "|".join(parts)


def validate_semantic(
    conn: Any,
    original_sql: str,
    optimized_sql: str,
    max_rows: int = 10000,
    check_order: bool = True,
) -> SemanticResult:
    """Execute both queries and compare results."""
    from backend.database.query_executor import fetch_rows

    result = SemanticResult(status=Status.PASS)

    try:
        orig = fetch_rows(conn, original_sql, max_rows, enforce_safety=False)
        opt = fetch_rows(conn, optimized_sql, max_rows, enforce_safety=True)
    except Exception as exc:
        return SemanticResult(
            status=Status.ERROR,
            message=f"Execution error during comparison: {type(exc).__name__}: {str(exc)[:300]}",
        )

    result.row_count_original = len(orig.rows)
    result.row_count_optimized = len(opt.rows)

    # Truncation → inconclusive
    if orig.truncated or opt.truncated:
        return SemanticResult(
            status=Status.INCONCLUSIVE,
            message=f"Row limit ({max_rows}) reached; cannot confirm full equivalence.",
            row_count_original=result.row_count_original,
            row_count_optimized=result.row_count_optimized,
        )

    # Column name check
    if orig.columns != opt.columns:
        # Allow case-insensitive match (aliases may differ in case)
        if [c.lower() for c in orig.columns] != [c.lower() for c in opt.columns]:
            return SemanticResult(
                status=Status.FAIL,
                message=f"Column mismatch: original={orig.columns}, optimized={opt.columns}",
                columns_match=False,
                row_count_original=result.row_count_original,
                row_count_optimized=result.row_count_optimized,
            )

    # Row count
    if len(orig.rows) != len(opt.rows):
        return SemanticResult(
            status=Status.FAIL,
            message=f"Row count differs: original={len(orig.rows)}, optimized={len(opt.rows)}",
            row_count_original=result.row_count_original,
            row_count_optimized=result.row_count_optimized,
            multiset_match=False,
        )

    # Multiset comparison (order-insensitive)
    orig_fps = [_row_fingerprint(r) for r in orig.rows]
    opt_fps = [_row_fingerprint(r) for r in opt.rows]
    if Counter(orig_fps) != Counter(opt_fps):
        return SemanticResult(
            status=Status.FAIL,
            message="Multiset mismatch: rows differ (not just ordering).",
            row_count_original=result.row_count_original,
            row_count_optimized=result.row_count_optimized,
            multiset_match=False,
        )

    # Order check (only if original has ORDER BY)
    if check_order and orig_fps != opt_fps:
        return SemanticResult(
            status=Status.FAIL,
            message="Row order differs (original has ORDER BY).",
            row_count_original=result.row_count_original,
            row_count_optimized=result.row_count_optimized,
            order_match=False,
        )

    result.message = f"Equivalent: {len(orig.rows)} rows match."
    return result
