"""Planner statistics and server settings relevant to a query."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

from backend.database.schema_extractor import SchemaContext

_SETTING_NAMES = (
    "server_version",
    "shared_buffers",
    "work_mem",
    "effective_cache_size",
    "random_page_cost",
    "max_parallel_workers_per_gather",
)


def server_settings(conn: Any) -> Dict[str, str]:
    """Return a few settings that influence plans (used for provenance and prompts)."""
    out: Dict[str, str] = {}
    for name in _SETTING_NAMES:
        try:
            out[name] = str(conn.execute(f"SHOW {name}").fetchone()[0])
        except Exception:
            continue
    return out


def column_statistics(conn: Any, tables: Iterable[str], columns: Iterable[str], schema: str = "public") -> List[Dict[str, Any]]:
    """Fetch pg_stats rows (n_distinct, null fraction, correlation) for referenced columns."""
    tables, columns = sorted({t.lower() for t in tables}), sorted({c.lower() for c in columns})
    if not tables or not columns:
        return []
    rows = conn.execute(
        """
        SELECT tablename, attname, n_distinct, null_frac, correlation
        FROM pg_stats
        WHERE schemaname = %s AND tablename = ANY(%s) AND attname = ANY(%s)
        ORDER BY tablename, attname
        """,
        (schema, tables, columns),
    ).fetchall()
    return [
        {
            "table": r[0],
            "column": r[1],
            "n_distinct": round(float(r[2]), 4) if r[2] is not None else None,
            "null_frac": round(float(r[3]), 4) if r[3] is not None else None,
            "correlation": round(float(r[4]), 3) if r[4] is not None else None,
        }
        for r in rows
    ]


def attach_statistics(conn: Any, ctx: SchemaContext, referenced_columns: Iterable[str]) -> SchemaContext:
    """Add column statistics and server settings to an existing schema context."""
    ctx.column_stats = column_statistics(conn, [t.name for t in ctx.tables], referenced_columns)
    ctx.server_settings = server_settings(conn)
    return ctx


def database_overview(conn: Any) -> Dict[str, Any]:
    """Database-level statistics shown on the dashboard/settings page."""
    row = conn.execute(
        "SELECT pg_database_size(current_database()), (SELECT count(*) FROM pg_stat_user_tables)"
    ).fetchone()
    return {"size_bytes": row[0], "user_tables": row[1], **server_settings(conn)}
