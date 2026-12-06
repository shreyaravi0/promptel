"""Abstract base for prompt strategies.

Every strategy receives the same context bundle and returns a structured prompt.
The LLM module handles sending the prompt; strategies only build it.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.models import ComplexityResult, Strategy


@dataclass
class PromptContext:
    """Everything a strategy needs to build its prompt."""

    original_sql: str
    schema_text: str             # from SchemaContext.to_prompt_text()
    plan_text: str               # from PlanSummary.to_prompt_text()
    complexity: ComplexityResult
    iteration: int = 0           # 0 = first attempt, 1+ = refinement
    previous_sql: Optional[str] = None
    previous_errors: List[str] = field(default_factory=list)
    previous_plan_text: Optional[str] = None
    execution_feedback: Optional[str] = None  # benchmark results for execution-feedback strategy
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BuiltPrompt:
    """The output of a strategy: system message + user message."""

    strategy: Strategy
    system_message: str
    user_message: str
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def total_chars(self) -> int:
        return len(self.system_message) + len(self.user_message)


class BaseStrategy(ABC):
    """Interface that every prompt strategy implements."""

    name: Strategy

    @abstractmethod
    def build(self, ctx: PromptContext) -> BuiltPrompt:
        ...

    def __repr__(self) -> str:
        return f"<{type(self).__name__} ({self.name.value})>"
