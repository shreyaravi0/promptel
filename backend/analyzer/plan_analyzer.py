"""EXPLAIN plan parsing and analysis.

Takes the JSON output from ``EXPLAIN (FORMAT JSON)`` and extracts the nodes,
costs, and notable patterns that inform the prompts and the research comparison.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set


@dataclass
class PlanNode:
    node_type: str
    relation: str = ""
    alias: str = ""
    startup_cost: float = 0.0
    total_cost: float = 0.0
    plan_rows: int = 0
    plan_width: int = 0
    actual_rows: Optional[int] = None
    actual_time_ms: Optional[float] = None
    shared_hit: int = 0
    shared_read: int = 0
    index_name: str = ""
    filter: str = ""
    children: List["PlanNode"] = field(default_factory=list)


@dataclass
class PlanSummary:
    """High-level summary suitable for prompt injection and display."""
    total_cost: float
    planning_time_ms: Optional[float]
    execution_time_ms: Optional[float]
    node_count: int
    seq_scans: List[str]      # table names with Seq Scan
    index_scans: List[str]    # table names with Index Scan / Index Only Scan
    hash_joins: int
    nested_loops: int
    merge_joins: int
    sorts: int
    has_materialize: bool
    has_hash_aggregate: bool
    estimated_rows_top: int   # top-level plan rows
    warnings: List[str]       # heuristic warnings (large seq scan, row misestimation, etc.)
    nodes: List[PlanNode] = field(default_factory=list)

    def to_prompt_text(self) -> str:
        lines = [f"Estimated cost: {self.total_cost:.1f}"]
        if self.planning_time_ms is not None:
            lines.append(f"Planning time: {self.planning_time_ms:.2f} ms")
        if self.execution_time_ms is not None:
            lines.append(f"Execution time: {self.execution_time_ms:.2f} ms")
        lines.append(f"Top-level estimated rows: {self.estimated_rows_top}")
        if self.seq_scans:
            lines.append(f"Sequential scans: {', '.join(self.seq_scans)}")
        if self.index_scans:
            lines.append(f"Index scans: {', '.join(self.index_scans)}")
        join_parts = []
        if self.hash_joins:
            join_parts.append(f"hash={self.hash_joins}")
        if self.nested_loops:
            join_parts.append(f"nested-loop={self.nested_loops}")
        if self.merge_joins:
            join_parts.append(f"merge={self.merge_joins}")
        if join_parts:
            lines.append(f"Joins: {', '.join(join_parts)}")
        if self.sorts:
            lines.append(f"Sorts: {self.sorts}")
        if self.warnings:
            lines.append("Warnings:")
            for w in self.warnings:
                lines.append(f"  - {w}")
        return "\n".join(lines)


def _walk_plan(raw: Dict[str, Any], nodes: List[PlanNode], depth: int = 0) -> PlanNode:
    """Recursively build PlanNode tree from JSON plan."""
    node = PlanNode(
        node_type=raw.get("Node Type", "Unknown"),
        relation=raw.get("Relation Name", ""),
        alias=raw.get("Alias", ""),
        startup_cost=float(raw.get("Startup Cost", 0)),
        total_cost=float(raw.get("Total Cost", 0)),
        plan_rows=int(raw.get("Plan Rows", 0)),
        plan_width=int(raw.get("Plan Width", 0)),
        actual_rows=int(raw["Actual Rows"]) if "Actual Rows" in raw else None,
        actual_time_ms=float(raw["Actual Total Time"]) if "Actual Total Time" in raw else None,
        shared_hit=int(raw.get("Shared Hit Blocks", 0)),
        shared_read=int(raw.get("Shared Read Blocks", 0)),
        index_name=raw.get("Index Name", ""),
        filter=raw.get("Filter", raw.get("Index Cond", "")),
    )
    nodes.append(node)
    for child_raw in raw.get("Plans", []):
        child = _walk_plan(child_raw, nodes, depth + 1)
        node.children.append(child)
    return node


def analyze_plan(plan_json: dict) -> PlanSummary:
    """Parse ``EXPLAIN (FORMAT JSON)`` output into a ``PlanSummary``."""
    plan_root = plan_json.get("Plan", plan_json)
    planning = plan_json.get("Planning Time")
    execution = plan_json.get("Execution Time")

    nodes: List[PlanNode] = []
    root_node = _walk_plan(plan_root, nodes)

    seq_scans: List[str] = []
    index_scans: List[str] = []
    hash_joins = nested_loops = merge_joins = sorts = 0
    has_mat = has_hagg = False
    warnings: List[str] = []

    for n in nodes:
        nt = n.node_type
        if nt == "Seq Scan":
            rel = n.relation or n.alias
            seq_scans.append(rel)
            if n.plan_rows > 10000:
                warnings.append(f"Large sequential scan on '{rel}' (~{n.plan_rows:,} rows)")
        elif "Index" in nt and "Scan" in nt:
            index_scans.append(n.relation or n.alias or n.index_name)
        if nt == "Hash Join":
            hash_joins += 1
        elif nt == "Nested Loop":
            nested_loops += 1
        elif nt == "Merge Join":
            merge_joins += 1
        if "Sort" in nt:
            sorts += 1
        if nt == "Materialize":
            has_mat = True
        if nt in ("HashAggregate", "GroupAggregate"):
            has_hagg = True

        # Row-estimation warnings (only when ANALYZE data is present)
        if n.actual_rows is not None and n.plan_rows > 0:
            ratio = n.actual_rows / max(n.plan_rows, 1)
            if ratio > 10 or (ratio < 0.1 and n.actual_rows > 100):
                warnings.append(
                    f"Row estimate mismatch on '{n.node_type}' "
                    f"(estimated {n.plan_rows:,}, actual {n.actual_rows:,})"
                )

    return PlanSummary(
        total_cost=root_node.total_cost,
        planning_time_ms=float(planning) if planning is not None else None,
        execution_time_ms=float(execution) if execution is not None else None,
        node_count=len(nodes),
        seq_scans=seq_scans,
        index_scans=index_scans,
        hash_joins=hash_joins,
        nested_loops=nested_loops,
        merge_joins=merge_joins,
        sorts=sorts,
        has_materialize=has_mat,
        has_hash_aggregate=has_hagg,
        estimated_rows_top=root_node.plan_rows,
        warnings=warnings,
        nodes=nodes,
    )
