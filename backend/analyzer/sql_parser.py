"""SQLGlot-based AST parser for feature extraction.

This is the foundation for complexity analysis and prompt-strategy selection.
Every feature is extracted deterministically from the AST — no LLM involved.
"""
from __future__ import annotations

from typing import List, Optional, Set

from backend.models import QueryFeatures
from backend.utils.logger import get_logger

log = get_logger("parser")


def _sqlglot():
    try:
        import sqlglot  # type: ignore

        return sqlglot
    except ImportError as exc:
        raise RuntimeError("sqlglot is required for SQL analysis") from exc


def _exp():
    from sqlglot import exp as E  # type: ignore

    return E


def parse_query(sql: str) -> "sqlglot.Expression":  # type: ignore[name-defined]
    """Parse a single SQL statement. Raises on failure or multi-statement input."""
    sqlglot = _sqlglot()
    stmts = sqlglot.parse(sql, read="postgres")
    stmts = [s for s in stmts if s is not None]
    if len(stmts) != 1:
        raise ValueError(f"Expected exactly 1 statement, got {len(stmts)}")
    return stmts[0]


def extract_tables(tree: "sqlglot.Expression") -> Set[str]:  # type: ignore[name-defined]
    E = _exp()
    tables: Set[str] = set()
    for node in tree.walk():
        if isinstance(node, E.Table):
            name = node.name
            if name:
                tables.add(name.lower())
    return tables


def extract_columns(tree: "sqlglot.Expression") -> Set[str]:  # type: ignore[name-defined]
    E = _exp()
    cols: Set[str] = set()
    for node in tree.walk():
        if isinstance(node, E.Column):
            cols.add(node.name.lower())
    return cols


def count_joins(tree: "sqlglot.Expression") -> int:  # type: ignore[name-defined]
    E = _exp()
    return sum(1 for _ in tree.find_all(E.Join))


def count_subqueries(tree: "sqlglot.Expression") -> int:  # type: ignore[name-defined]
    E = _exp()
    count = 0
    for node in tree.walk():
        if isinstance(node, E.Subquery):
            count += 1
    return count


def has_aggregates(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    agg_funcs = {"count", "sum", "avg", "min", "max", "array_agg", "string_agg", "bool_and", "bool_or"}
    for node in tree.walk():
        if isinstance(node, E.Anonymous) and node.name.lower() in agg_funcs:
            return True
        if isinstance(node, (E.Count, E.Sum, E.Avg, E.Min, E.Max)):
            return True
    return False


def has_group_by(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.Group) is not None


def has_having(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.Having) is not None


def has_distinct(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.Distinct) is not None


def has_order_by(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.Order) is not None


def has_limit(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.Limit) is not None


def has_window_functions(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.Window) is not None


def has_cte(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.With) is not None


def has_union(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.Union) is not None


def has_case(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.Case) is not None


def has_exists(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    return tree.find(E.Exists) is not None


def has_in_subquery(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    E = _exp()
    for node in tree.find_all(E.In):
        for child in node.args.values():
            if isinstance(child, E.Subquery):
                return True
    return False


def has_correlated_subquery(tree: "sqlglot.Expression") -> bool:  # type: ignore[name-defined]
    """Heuristic: a subquery references a table alias defined outside it."""
    E = _exp()
    outer_aliases: Set[str] = set()
    for node in tree.walk():
        if isinstance(node, E.Table) and node.alias:
            outer_aliases.add(node.alias.lower())
    for sq in tree.find_all(E.Subquery):
        inner_tables = {n.name.lower() for n in sq.find_all(E.Table) if n.name}
        inner_aliases = {n.alias.lower() for n in sq.find_all(E.Table) if n.alias}
        for col in sq.find_all(E.Column):
            tbl = col.table
            if tbl and tbl.lower() in (outer_aliases - inner_aliases - inner_tables):
                return True
    return False


def extract_features(sql: str) -> QueryFeatures:
    """Extract all deterministic features from a SQL string."""
    tree = parse_query(sql)
    tables = extract_tables(tree)
    joins = count_joins(tree)
    subqueries = count_subqueries(tree)
    return QueryFeatures(
        tables=sorted(tables),
        columns=sorted(extract_columns(tree)),
        n_joins=joins,
        n_subqueries=subqueries,
        aggregates=has_aggregates(tree),
        group_by=has_group_by(tree),
        having=has_having(tree),
        distinct=has_distinct(tree),
        order_by=has_order_by(tree),
        limit=has_limit(tree),
        window_functions=has_window_functions(tree),
        cte=has_cte(tree),
        union_or_set_op=has_union(tree),
        case_expression=has_case(tree),
        exists_clause=has_exists(tree),
        in_subquery=has_in_subquery(tree),
        correlated_subquery=has_correlated_subquery(tree),
    )
