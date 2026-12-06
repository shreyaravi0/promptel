"""Tests for data models."""
from backend.models import Strategy, Complexity, Status, ALL_MODES


def test_strategy_values():
    assert Strategy.ZERO_SHOT.value == "zero_shot"
    assert Strategy.EXECUTION_FEEDBACK.value == "execution_feedback"


def test_all_modes_contains_adaptive():
    assert "adaptive" in ALL_MODES


def test_all_modes_contains_core_strategies():
    # ALL_MODES has the 5 user-facing strategies + adaptive; not CORRECTION or FEW_SHOT_CONSTRAINT
    assert Strategy.ZERO_SHOT.value in ALL_MODES
    assert Strategy.FEW_SHOT.value in ALL_MODES
    assert Strategy.SELF_REFINEMENT.value in ALL_MODES


def test_complexity_enum():
    assert Complexity.SIMPLE.value == "SIMPLE"
    assert Complexity.COMPLEX.value == "COMPLEX"


def test_status_enum():
    assert Status.PASS.value == "PASS"
    assert Status.INCONCLUSIVE.value == "INCONCLUSIVE"
