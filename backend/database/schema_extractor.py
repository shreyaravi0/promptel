"""Schema discovery: tables, columns, keys, indexes and approximate sizes.

Only the objects referenced by the query are put into the LLM context, to keep
prompts compact and avoid exposing unrelated database structure.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from pydantic import BaseModel, Field


class ColumnInfo(BaseModel):
    name: str
    data_type: str
    nullable: bool = True


class IndexInfo(BaseModel):
    name: str
    definition: str


class TableInfo(BaseModel):
    name: str
    approx_rows: Optional[int] = None
    size_bytes: Optional[int] = None
    columns: List[ColumnInfo] = Field(default_factory=list)
    primary_key: List[str] = Field(default_factory=list)
    foreign_keys: List[str] = Field(default_factory=list)
    unique_constraints: List[str] = Field(default_factory=list)
    indexes: List[IndexInfo] = Field(default_factory=list)


class SchemaContext(BaseModel):
    """Compact description of the relevant part of the database."""

    tables: List[TableInfo] = Field(default_factory=list)
    missing_tables: List[str] = Field(default_factory=list)
    column_stats: List[Dict[str, Any]] = Field(default_factory=list)
    server_settings: Dict[str, str] = Field(default_factory=dict)

    @property
    def available(self) -> bool:
        return bool(self.tables)

    def to_prompt_text(self, include_stats: bool = True) -> str:
        """Compact, deterministic text rendering used inside prompts."""
        if not self.tables:
            return "(no schema context available)"
        lines: List[str] = []
        for t in self.tables:
            rows = f"~{t.approx_rows:,} rows" if t.approx_rows is not None and t.approx_rows >= 0 else "rows unknown"
            lines.append(f"TABLE {t.name} ({rows})")
            for c in t.columns:
                lines.append(f"  {c.name} {c.data_type}{'' if c.nullable else ' NOT NULL'}")
            if t.primary_key:
                lines.append(f"  PRIMARY KEY ({', '.join(t.primary_key)})")
            for fk in t.foreign_keys:
                lines.append(f"  {fk}")
            for u in t.unique_constraints:
                lines.append(f"  {u}")
            if t.indexes:
                for ix in t.indexes:
                    lines.append(f"  INDEX {ix.definition}")
            else:
                lines.append("  (no indexes besides constraints)")
        if include_stats and self.column_stats:
            lines.append("COLUMN STATISTICS (pg_stats; n_distinct<0 means fraction of rows):")
            for s in self.column_stats:
                lines.append(
                    f"  {s['table']}.{s['column']}: n_distinct={s['n_distinct']}, "
                    f"null_frac={s['null_frac']}, correlation={s['correlation']}"
                )
        return "\n".join(lines)


def list_tables(conn: Any, schema: str = "public") -> List[Dict[str, Any]]:
    """List base tables with approximate row counts (from planner statistics, not COUNT(*))."""
    rows = conn.execute(
        """
        SELECT c.relname, c.reltuples::bigint, pg_total_relation_size(c.oid)
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind IN ('r', 'p')
        ORDER BY c.relname
        """,
        (schema,),
    ).fetchall()
    return [{"name": r[0], "approx_rows": int(r[1]) if r[1] is not None and r[1] >= 0 else None, "size_bytes": r[2]} for r in rows]


def extract_schema(conn: Any, table_names: Iterable[str], schema: str = "public") -> SchemaContext:
    """Collect columns, keys, indexes and sizes for the named tables."""
    wanted = sorted({t.lower() for t in table_names})
    ctx = SchemaContext()
    if not wanted:
        return ctx

    present = {t["name"].lower(): t for t in list_tables(conn, schema)}
    tables: Dict[str, TableInfo] = {}
    for name in wanted:
        if name in present:
            info = present[name]
            tables[name] = TableInfo(name=info["name"], approx_rows=info["approx_rows"], size_bytes=info["size_bytes"])
        else:
            ctx.missing_tables.append(name)
    if not tables:
        return ctx
    names = [t.name for t in tables.values()]

    for r in conn.execute(
        """
        SELECT table_name, column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = ANY(%s)
        ORDER BY table_name, ordinal_position
        """,
        (schema, names),
    ).fetchall():
        tables[r[0].lower()].columns.append(ColumnInfo(name=r[1], data_type=r[2], nullable=(r[3] == "YES")))

    for r in conn.execute(
        """
        SELECT c.relname, con.contype, pg_get_constraintdef(con.oid), con.conname
        FROM pg_constraint con
        JOIN pg_class c ON c.oid = con.conrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relname = ANY(%s) AND con.contype IN ('p', 'f', 'u')
        ORDER BY c.relname, con.contype, con.conname
        """,
        (schema, names),
    ).fetchall():
        t = tables[r[0].lower()]
        if r[1] == "p":
            inner = r[2][r[2].find("(") + 1 : r[2].rfind(")")]
            t.primary_key = [c.strip() for c in inner.split(",")]
        elif r[1] == "f":
            t.foreign_keys.append(r[2])
        else:
            t.unique_constraints.append(r[2])

    for r in conn.execute(
        "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = %s AND tablename = ANY(%s) ORDER BY tablename, indexname",
        (schema, names),
    ).fetchall():
        tables[r[0].lower()].indexes.append(IndexInfo(name=r[1], definition=r[2]))

    ctx.tables = [tables[n] for n in wanted if n in tables]
    return ctx
