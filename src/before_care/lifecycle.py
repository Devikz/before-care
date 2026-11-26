"""Load and enforce the single workflow transition table."""

from pathlib import Path
from typing import Literal, Self

from pydantic import model_validator

from before_care.contracts import Contract, FactKey, Identifier, PositiveVersion, Sha256
from before_care.core.authorization import ActualService, ClaimDraft, DraftPayload

TABLE_PATH = Path(__file__).resolve().parents[2] / "lifecycle/transitions.json"

type Role = Literal[
    "specialist", "clinician", "reviewer", "system", "administrator", "finance", "management"
]
type Recovery = Literal["confirmed_submitted", "confirmed_unsubmitted"]
type DraftAction = Literal["prepare", "discard", "approve", "check_approval"]


class WorkflowError(Exception):
    """A workflow command could not be applied."""


class IllegalTransition(WorkflowError):
    """The transition or its preconditions were invalid."""


class WorkflowConflict(WorkflowError):
    """The requested version no longer identifies the current workflow state."""


class CaseNotFound(WorkflowError):
    """The registry has no case with the given identity."""


class Actor(Contract):
    actor_id: Identifier
    role: Role


class WorkflowSnapshot(Contract):
    case_id: Identifier
    state: Identifier
    row_version: PositiveVersion
    suspended_from: Identifier | None
    draft_version: PositiveVersion | None


class WorkflowCommand(Contract):
    event: FactKey
    expected_row_version: PositiveVersion
    actor: Actor
    reason_code: FactKey | None = None
    payload_sha256: Sha256 | None = None
    draft_version: PositiveVersion | None = None
    recovery_outcome: Recovery | None = None
    draft_payload: DraftPayload | None = None
    submission_key: Identifier | None = None
    actual_service: ActualService | None = None
    claim_draft: ClaimDraft | None = None


class Edge(Contract):
    target: Identifier
    draft: DraftAction | None = None
    roles: tuple[Role, ...] = ("specialist",)
    record_actual_service: bool = False
    claim: Literal["bind", "verify"] | None = None


class Interruption(Contract):
    state: Identifier
    roles: tuple[Role, ...]
    resume_event: FactKey
    resume_role: Role
    additional_resume_roles: tuple[Role, ...] = ()
    resolutions: dict[Identifier, dict[Recovery, Identifier]]


class WorkflowTable(Contract):
    schema_version: Literal[1]
    initial_state: Identifier
    states: dict[Identifier, dict[FactKey, Edge]]
    interruptions: dict[FactKey, Interruption]

    @model_validator(mode="after")
    def check_references(self) -> Self:
        base = set(self.states)
        suspended = {edge.state for edge in self.interruptions.values()}
        event_names = set(self.interruptions)
        resume_names = {edge.resume_event for edge in self.interruptions.values()}
        if len(suspended) != len(self.interruptions) or base & suspended:
            raise ValueError("interruption states must be unique and separate from base states")
        if len(resume_names) != len(self.interruptions) or event_names & resume_names:
            raise ValueError("interruption and recovery events must use distinct names")
        if self.initial_state not in base or not self.states[self.initial_state]:
            raise ValueError("the initial workflow state is missing or terminal")
        for edges in self.states.values():
            if event_names.intersection(edges) or resume_names.intersection(edges):
                raise ValueError("an ordinary event overlaps a recovery or suspension event")
            if any(edge.target not in base or not edge.roles for edge in edges.values()):
                raise ValueError("a workflow edge has an unknown target or no permitted roles")
        for interruption in self.interruptions.values():
            if not interruption.roles:
                raise ValueError("an interruption must define permitted roles")
            for state, choices in interruption.resolutions.items():
                if state not in base or not choices or not set(choices.values()).issubset(base):
                    raise ValueError("a recovery resolution has an unknown or missing state")
        return self

    def transition(
        self, current: WorkflowSnapshot, command: WorkflowCommand
    ) -> tuple[Edge, str | None]:
        for suspended in self.interruptions.values():
            if current.state == suspended.state:
                return self._resume(current, command, suspended), None

        available = self.states.get(current.state, {})
        if not available:
            raise IllegalTransition("terminal or unrecognized workflow state")
        interruption = self.interruptions.get(command.event)
        if interruption is not None:
            if command.actor.role not in interruption.roles or not command.reason_code:
                raise IllegalTransition("an authorized interruption requires a reason")
            if command.recovery_outcome is not None:
                raise IllegalTransition("an interruption cannot contain a recovery outcome")
            return Edge(target=interruption.state), current.state

        edge = available.get(command.event)
        if edge is None or command.actor.role not in edge.roles:
            raise IllegalTransition("event is unavailable in this state for the given role")
        if command.recovery_outcome is not None:
            raise IllegalTransition("ordinary events cannot contain a recovery outcome")
        return edge, None

    def _resume(
        self, current: WorkflowSnapshot, command: WorkflowCommand, interruption: Interruption
    ) -> Edge:
        if (
            command.event != interruption.resume_event
            or current.suspended_from is None
            or command.actor.role not in (
                interruption.resume_role, *interruption.additional_resume_roles
            )
            or not command.reason_code
        ):
            raise IllegalTransition("recovery requires the authorized event and documented reason")
        previous = current.suspended_from
        possibilities = interruption.resolutions.get(previous)
        if possibilities:
            outcome = command.recovery_outcome
            if outcome is None or outcome not in possibilities:
                raise IllegalTransition("submission recovery needs a reconciled receipt outcome")
            return Edge(target=possibilities[outcome])
        if command.recovery_outcome is not None or not self.states.get(previous):
            raise IllegalTransition("unexpected outcome or ineligible suspended state")
        return Edge(target=previous)


def load_workflow_table(path: Path = TABLE_PATH) -> WorkflowTable:
    return WorkflowTable.model_validate_json(path.read_bytes())
