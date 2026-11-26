from pathlib import Path

import pytest
from pydantic import ValidationError

from before_care.extraction.benchmark import load_targets
from before_care.extraction.evidence_agent import (
    CALLS,
    CODE_POINTS,
    SECONDS,
    WINDOWS,
    EvidencePlan,
    EvidenceTools,
    ToolLimit,
    gather,
)

DEVELOPMENT = Path(__file__).resolve().parents[2] / "evaluation/development"


def test_agent_cannot_read_foreign_windows_or_exceed_calls() -> None:
    current, other = load_targets(DEVELOPMENT)[:2]
    tools = EvidenceTools(
        current.episode, current.requirement, (*current.documents, *other.documents)
    )
    with pytest.raises(ToolLimit, match="source scope"):
        tools.read_window(other.documents[0].identity.document_id, 0, 1)
    for _ in range(CALLS - 1):
        retrieved = tools.search_notes("local documentation", 5)
        assert all(window.matches_snapshot(current.episode) for window in retrieved)
    assert tools.calls == CALLS
    assert len(tools.windows) <= WINDOWS
    assert tools.points <= CODE_POINTS
    with pytest.raises(ToolLimit, match="budget"):
        tools.search_notes("same requirement", 1)


def test_agent_deadline_and_read_only_schema() -> None:
    current = load_targets(DEVELOPMENT)[0]
    time = [0.0]
    tools = EvidenceTools(
        current.episode,
        current.requirement,
        current.documents,
        clock=lambda: time[0],
    )
    time[0] += SECONDS
    with pytest.raises(ToolLimit, match="budget"):
        tools.search_notes("local note", 1)
    with pytest.raises(ValidationError):
        EvidencePlan.model_validate({"actions": [{"tool": "submit"}]})


def test_agent_scope_preserving_retry_uses_fixed_template() -> None:
    current = load_targets(DEVELOPMENT)[0]

    def unavailable(*_args: object) -> EvidencePlan:
        raise ToolLimit("local planner unavailable")

    baseline = gather(current.episode, current.requirement, current.documents)
    fallback = gather(
        current.episode,
        current.requirement,
        current.documents,
        planner=unavailable,
    )
    assert fallback.fallback == "local planner unavailable"
    assert fallback.windows == baseline.windows and fallback.batch == baseline.batch
    assert fallback.tool_calls <= CALLS
