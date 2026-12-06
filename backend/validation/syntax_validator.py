"""Syntax validation — does the optimised SQL parse without errors?

Two levels:
1. SQLGlot parse (fast, no network).
2. PostgreSQL ``PREPARE`` (authoritative but needs a live connection).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from backend.models import Status
from backend.utils.logger import get_logger

log = get_logger("syntax")


@dataclass
class SyntaxResult:
    status: Status
    message: str = ""


def validate_sqlglot(sql: str) -> SyntaxResult:
    """Parse with SQLGlot. This catches gross errors fast."""
    try:
        import sqlglot  # type: ignore

        stmts = sqlglot.parse(sql, read="postgres")
        if not stmts or stmts == [None]:
            return SyntaxResult(Status.FAIL, "SQLGlot produced no parse tree")
        if len(stmts) > 1:
            return SyntaxResult(Status.FAIL, f"Multiple statements ({len(stmts)}); expected 1")
        return SyntaxResult(Status.PASS)
    except ImportError:
        return SyntaxResult(Status.SKIPPED, "sqlglot not installed")
    except Exception as exc:
        return SyntaxResult(Status.FAIL, f"Parse error: {str(exc)[:300]}")


def validate_pg_prepare(conn: Any, sql: str, name: str = "_promptopt_check") -> SyntaxResult:
    """Ask PostgreSQL to prepare (but not execute) the statement.

    This validates syntax and object references against the real catalogue.
    Runs inside a savepoint so a failure does not abort the session txn.
    """
    sql_clean = sql.strip().rstrip(";")
    try:
        with conn.transaction():
            conn.execute(f"PREPARE {name} AS {sql_clean}")
            conn.execute(f"DEALLOCATE {name}")
        return SyntaxResult(Status.PASS)
    except Exception as exc:
        msg = str(exc).strip().split("\n")[0][:300]
        return SyntaxResult(Status.FAIL, f"PostgreSQL syntax error: {msg}")


def validate_syntax(sql: str, conn: Any = None) -> SyntaxResult:
    """Combined check: SQLGlot first, then PostgreSQL if connection available."""
    r = validate_sqlglot(sql)
    if r.status == Status.FAIL:
        return r
    if conn is not None:
        return validate_pg_prepare(conn, sql)
    return r
