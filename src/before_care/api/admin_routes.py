"""Directory, assignment, and system settings commands for the local operator."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI
from pydantic import Field, StrictBool

from before_care.api.cases import AssignmentInfo, CaseStore
from before_care.api.permissions import PERMISSIONS, Capability, UserRole, permit
from before_care.api.sessions import Account, Session, SessionStore
from before_care.contracts import Contract, Identifier


class NewAccount(Contract):
    login: Annotated[str, Field(min_length=3, max_length=40)]
    role: UserRole


class AccountUpdate(Contract):
    role: UserRole
    active: StrictBool


class AssignmentUpdate(Contract):
    actor_id: Identifier
    assigned: StrictBool


class WorkspaceSettings(Contract):
    queue_limit: Annotated[int, Field(strict=True, ge=5, le=50)]


def add_admin_routes(
    app: FastAPI, prefix: str, store: SessionStore, cases: CaseStore,
    session_dep: Callable[..., Session], write_dep: Callable[..., Session],
) -> None:
    base = prefix + "/admin"

    @app.get(base + "/users")
    def users(active: Annotated[Session, Depends(session_dep)]) -> tuple[Account, ...]:
        return store.accounts(active.actor)

    @app.post(base + "/users", status_code=201)
    def register(data: NewAccount, active: Annotated[Session, Depends(write_dep)]) -> Account:
        return store.register(active.actor, data.login, data.role)

    @app.put(base + "/users/{actor_id}")
    def update(
        actor_id: Identifier, data: AccountUpdate, active: Annotated[Session, Depends(write_dep)]
    ) -> Account:
        return store.update_account(active.actor, actor_id, data.role, data.active)

    @app.get(base + "/permissions")
    def permissions(
        active: Annotated[Session, Depends(session_dep)]
    ) -> dict[UserRole, list[Capability]]:
        permit(active.actor, "administer")
        return {role: sorted(values) for role, values in PERMISSIONS.items()}

    @app.get(base + "/assignments")
    def assignments(active: Annotated[Session, Depends(session_dep)]) -> tuple[AssignmentInfo, ...]:
        return cases.assignments(active.actor)

    @app.put(base + "/assignments/{case_id}")
    def assign(
        case_id: Identifier, data: AssignmentUpdate, active: Annotated[Session, Depends(write_dep)]
    ) -> AssignmentInfo:
        return cases.assign(active.actor, case_id, data.actor_id, data.assigned)

    @app.get(base + "/settings")
    def settings(active: Annotated[Session, Depends(session_dep)]) -> WorkspaceSettings:
        permit(active.actor, "administer")
        return WorkspaceSettings(queue_limit=cases.queue_limit(active.actor))

    @app.put(base + "/settings")
    def set_settings(
        data: WorkspaceSettings, active: Annotated[Session, Depends(write_dep)]
    ) -> WorkspaceSettings:
        cases.set_queue_limit(active.actor, data.queue_limit)
        return data
