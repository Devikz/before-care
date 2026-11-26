"""FastAPI route boundaries for the local synthetic workbench."""

from datetime import date
from pathlib import Path
from time import time
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import Field, SecretStr
from starlette.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.staticfiles import StaticFiles

from before_care.api import envelope
from before_care.api.admin_routes import add_admin_routes
from before_care.api.billing_routes import add_billing_routes
from before_care.api.case_routes import add_case_routes
from before_care.api.cases import CaseStore, QueueRow
from before_care.api.overview import add_overview_routes
from before_care.api.security import LocalAddress, LocalBoundary
from before_care.api.sessions import (
    COOKIE,
    InvalidCredentials,
    LoginThrottled,
    Session,
    SessionStore,
)
from before_care.api.workbench import Workbench
from before_care.contracts import Contract, Identifier
from before_care.lifecycle import Actor, CaseNotFound, WorkflowError
from before_care.mock_payer.gateway import MockPayerTimeout, PayerConflict

PREFIX = "/api/v1"
DEFAULT_ADDRESS = LocalAddress()
BUILT_FRONTEND = Path(__file__).resolve().parents[3] / "frontend/dist-local"


class LoginInput(Contract):
    login: Annotated[str, Field(strict=True, min_length=3, max_length=40)]
    password: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class NewCase(Contract):
    source_case_id: Identifier
    intended_date: date


class LoginView(Contract):
    actor: Actor
    csrf: str
    expires_at: int


def _view(session: Session) -> LoginView:
    return LoginView(actor=session.actor, csrf=session.csrf, expires_at=session.expires_at)


def create_app(database: Path, *, address: LocalAddress = DEFAULT_ADDRESS) -> FastAPI:
    database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    store, cases = SessionStore(database), CaseStore(database)
    audit = cases.audit
    work = Workbench(cases)
    work.recover_at_startup()
    app = FastAPI(
        title="Before Care local API",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=PREFIX + "/openapi.json",
    )
    app.add_middleware(LocalBoundary, address=address)

    @app.exception_handler(RequestValidationError)
    async def reject_input(_request: Request, _error: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "Invalid request schema"}, 422)

    @app.exception_handler(WorkflowError)
    async def reject_workflow(_request: Request, error: WorkflowError) -> JSONResponse:
        if isinstance(error, CaseNotFound):
            return JSONResponse({"detail": "Case unavailable"}, 404)
        return JSONResponse({"detail": str(error)}, 409)

    @app.exception_handler(MockPayerTimeout)
    async def unavailable(_request: Request, _error: MockPayerTimeout) -> JSONResponse:
        return JSONResponse({"detail": "Simulated payer timeout. Check the existing receipt."}, 503)

    @app.exception_handler(PayerConflict)
    async def conflict(_request: Request, _error: PayerConflict) -> JSONResponse:
        return JSONResponse({"detail": "The existing receipt does not match this version."}, 409)

    def session_dep(request: Request) -> Session:
        active = store.get(request.cookies.get(COOKIE))
        if active is None:
            raise HTTPException(401, "Local sign in required")
        return active

    def write_dep(request: Request, active: Annotated[Session, Depends(session_dep)]) -> Session:
        tokens = request.headers.getlist("x-csrf-token")
        if len(tokens) != 1 or not active.matches_csrf(tokens[0]):
            audit.record(
                "csrf_check", "denied", actor_id=active.actor.actor_id, role=active.actor.role
            )
            raise HTTPException(403, "Session verification required")
        return active

    @app.get(PREFIX + "/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(PREFIX + "/auth/login")
    def login(payload: LoginInput, request: Request, response: Response) -> LoginView:
        try:
            active = store.authenticate(
                payload.login, payload.password.get_secret_value(), request.cookies.get(COOKIE)
            )
        except InvalidCredentials as error:
            audit.record("authentication", "denied")
            raise HTTPException(401, "Invalid local credentials") from error
        except LoginThrottled as error:
            audit.record("authentication", "rate_limited")
            raise HTTPException(429, "Try again later", headers={"Retry-After": "300"}) from error
        audit.record(
            "authentication", "accepted", actor_id=active.actor.actor_id, role=active.actor.role
        )
        response.set_cookie(
            COOKIE,
            active.token,
            max_age=active.expires_at - int(time()),
            httponly=True,
            samesite="strict",
            path=PREFIX,
        )
        return _view(active)

    @app.get(PREFIX + "/auth/session")
    def current(active: Annotated[Session, Depends(session_dep)]) -> LoginView:
        return _view(active)

    @app.post(PREFIX + "/auth/logout", status_code=204)
    def logout(active: Annotated[Session, Depends(write_dep)]) -> Response:
        store.revoke(active)
        audit.record(
            "authentication", "signed_out", actor_id=active.actor.actor_id, role=active.actor.role
        )
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, path=PREFIX, httponly=True, samesite="strict")
        return response

    @app.get(PREFIX + "/cases")
    def queue(
        active: Annotated[Session, Depends(session_dep)],
        limit: Annotated[int | None, Query(ge=1, le=50)] = None,
        offset: Annotated[int, Query(ge=0, le=5000)] = 0,
    ) -> tuple[QueueRow, ...]:
        page_size = cases.queue_limit(active.actor, limit)
        return cases.queue(active.actor, limit=page_size, offset=offset)

    @app.post(PREFIX + "/cases", status_code=201)
    def new_case(payload: NewCase, active: Annotated[Session, Depends(write_dep)]) -> QueueRow:
        return cases.create_from_request(
            active.actor, payload.source_case_id, payload.intended_date
        )

    @app.get(PREFIX + "/cases/{case_id}")
    def case(case_id: Identifier, active: Annotated[Session, Depends(session_dep)]) -> QueueRow:
        fixture = cases.require(active.actor, case_id, "case_read")
        return cases.queue_row(fixture)

    add_case_routes(app, PREFIX, work, session_dep, write_dep)
    add_overview_routes(app, PREFIX, work, session_dep, write_dep)
    add_admin_routes(app, PREFIX, store, cases, session_dep, write_dep)
    add_billing_routes(app, PREFIX, work, session_dep, write_dep)
    if (BUILT_FRONTEND / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=BUILT_FRONTEND / "assets"))

    @app.get("/", include_in_schema=False)
    def home() -> RedirectResponse:
        return RedirectResponse("/local")

    @app.get("/local", include_in_schema=False)
    def interface() -> FileResponse:
        if not (BUILT_FRONTEND / "index.html").is_file():
            raise HTTPException(503, "Build the local interface before opening the workbench")
        return FileResponse(BUILT_FRONTEND / "index.html")

    envelope.document(app)
    return app
