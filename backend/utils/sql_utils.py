"""Small SQL/text helpers that do not need a SQL parser."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Optional


def strip_trailing_semicolon(sql: str) -> str:
    """Remove trailing whitespace and semicolons (EXPLAIN-wrapping needs a bare statement)."""
    return sql.strip().rstrip(";").strip()


def normalize_sql_text(sql: str) -> str:
    """Whitespace/case-insensitive-ish normalisation used only for identity checks and hashing.

    String literals keep their case; everything else is lower-cased and whitespace-collapsed.
    """
    sql = strip_trailing_semicolon(sql)
    parts = re.split(r"('(?:[^']|'')*')", sql)
    out = []
    for i, part in enumerate(parts):
        out.append(part if i % 2 else re.sub(r"\s+", " ", part).lower())
    return "".join(out).strip()


def query_hash(sql: str) -> str:
    """Stable 12-char identifier for a query (used to pair runs of the same query)."""
    return hashlib.sha1(normalize_sql_text(sql).encode("utf-8")).hexdigest()[:12]


def extract_json_object(text: str) -> Optional[dict[str, Any]]:
    """Extract the first JSON object from an LLM reply (handles ```json fences and prose)."""
    if not text:
        return None
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S | re.I)
    candidates = [fence.group(1)] if fence else []
    candidates.append(text)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except (json.JSONDecodeError, TypeError):
            continue
    return None


def split_sql_file(text: str) -> list[tuple[str, str]]:
    """Split a ``.sql`` workload file into ``(label, sql)`` pairs.

    A comment line of the form ``-- name: Q1 simple filter`` labels the next statement.
    Statements are separated by semicolons at end of line.
    """
    queries: list[tuple[str, str]] = []
    label = None
    buf: list[str] = []
    for line in text.splitlines():
        m = re.match(r"\s*--\s*name:\s*(.+)$", line, flags=re.I)
        if m:
            label = m.group(1).strip()
            continue
        if line.strip().startswith("--"):
            continue
        buf.append(line)
        if line.rstrip().endswith(";"):
            sql = "\n".join(buf).strip()
            if sql.strip(";").strip():
                queries.append((label or f"Q{len(queries) + 1}", sql))
            buf, label = [], None
    tail = "\n".join(buf).strip()
    if tail.strip(";").strip():
        queries.append((label or f"Q{len(queries) + 1}", tail))
    return queries


def truncate(text: str, n: int = 300) -> str:
    return text if len(text) <= n else text[: n - 3] + "..."
