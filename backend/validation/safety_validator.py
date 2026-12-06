"""SQL safety validation — defence-in-depth before any statement touches PostgreSQL.

The validator works at two levels:
1. **Textual guards** — fast regex checks for obviously dangerous patterns.
2. **AST analysis** — parses via SQLGlot and walks the tree to ensure only SELECT
   statements (and their sub-statements like CTEs) are present.

If SQLGlot is not installed, only the textual guards run, and an extra warning is
emitted that AST validation was skipped.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

from backend.utils.logger import get_logger

log = get_logger("safety")

# ---------------------------------------------------------------------------
# Textual guards
# ---------------------------------------------------------------------------

_FORBIDDEN_KW_RE = re.compile(
    r"\b("
    r"INSERT\s+INTO|UPDATE\s+\w|DELETE\s+FROM|TRUNCATE|DROP|ALTER|CREATE|GRANT|REVOKE|"
    r"COPY\s|pg_read_file|pg_write_file|lo_import|lo_export|"
    r"SET\s+ROLE|SET\s+SESSION|RESET\s+ROLE|"
    r"EXECUTE|PREPARE|DEALLOCATE|"
    r"DO\s+\$|DO\s+'|CALL\s+\w"
    r")\b",
    re.IGNORECASE,
)

_SEMICOLON_MULTI = re.compile(r";\s*\S")  # more than one statement


class UnsafeSQLError(Exception):
    """Raised when a query fails safety checks."""

    def __init__(self, reason: str, sql_preview: str = ""):
        self.reason = reason
        self.sql_preview = sql_preview[:120]
        super().__init__(reason)


def _textual_check(sql: str) -> Optional[str]:
    """Return a reason string if the SQL fails textual guards, else None."""
    stripped = sql.strip().rstrip(";").strip()
    if not stripped:
        return "Empty query"
    if _SEMICOLON_MULTI.search(stripped):
        return "Multiple statements detected (semicolon followed by non-whitespace)"
    m = _FORBIDDEN_KW_RE.search(stripped)
    if m:
        return f"Forbidden keyword/pattern: {m.group(0).strip()}"
    return None


# ---------------------------------------------------------------------------
# AST analysis (SQLGlot)
# ---------------------------------------------------------------------------

_SQLGLOT_AVAILABLE: Optional[bool] = None


def _try_ast_check(sql: str) -> Tuple[bool, Optional[str]]:
    """Return (checked, reason). ``checked=False`` means SQLGlot was unavailable."""
    global _SQLGLOT_AVAILABLE
    if _SQLGLOT_AVAILABLE is False:
        return False, None
    try:
        import sqlglot  # type: ignore
        from sqlglot import exp as E  # type: ignore

        _SQLGLOT_AVAILABLE = True
    except ImportError:
        _SQLGLOT_AVAILABLE = False
        log.warning("sqlglot not installed — AST safety check skipped")
        return False, None

    try:
        stmts = sqlglot.parse(sql, read="postgres")
    except sqlglot.errors.ParseError as exc:
        return True, f"SQL parse error: {exc}"

    if not stmts or stmts == [None]:
        return True, "Could not parse any statement"
    if len(stmts) > 1:
        return True, f"Multiple statements parsed ({len(stmts)}); only single SELECT allowed"

    stmt = stmts[0]
    if stmt is None:
        return True, "Parsed statement is None"

    allowed_root = (E.Select, E.Union, E.Intersect, E.Except, E.Subquery)
    # Walk entire tree looking for data-modifying or DDL nodes
    dangerous_names = (
        "Insert",
        "Update",
        "Delete",
        "Drop",
        "Create",
        "Alter",
        "AlterTable",
        "Merge",
        "Command",
        "Grant",
        "Revoke",
        "TruncateTable",
    )
    dangerous = tuple(getattr(E, name) for name in dangerous_names if hasattr(E, name))
    if not isinstance(stmt, allowed_root):
        return True, f"Root statement type '{type(stmt).__name__}' is not SELECT / set-operation"
    for node in stmt.walk():
        if isinstance(node, dangerous):
            return True, f"Dangerous node '{type(node).__name__}' found inside query tree"
    return True, None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def validate_safety(sql: str) -> List[str]:
    """Return a list of reasons why ``sql`` is unsafe. Empty list = safe."""
    reasons: List[str] = []
    txt = _textual_check(sql)
    if txt:
        reasons.append(txt)
        return reasons  # no point doing AST if textual already failed
    checked, ast_reason = _try_ast_check(sql)
    if ast_reason:
        reasons.append(ast_reason)
    if not checked:
        reasons.append("(AST check skipped — sqlglot not available)")
    return reasons


def is_safe(sql: str) -> bool:
    reasons = validate_safety(sql)
    return all(r.startswith("(") for r in reasons)  # only informational notes


def assert_safe(sql: str) -> None:
    """Raise ``UnsafeSQLError`` if the query fails any hard safety check."""
    reasons = validate_safety(sql)
    hard = [r for r in reasons if not r.startswith("(")]
    if hard:
        raise UnsafeSQLError("; ".join(hard), sql[:120])
