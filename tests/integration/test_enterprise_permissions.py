"""Exercise the employee boundaries against the actual authenticated API."""

import json
from contextlib import ExitStack
from pathlib import Path

from fastapi.testclient import TestClient

from before_care.api.app import PREFIX, create_app
from before_care.api.audit import AuditStore
from before_care.api.local import initialize

ORIGIN = "http://127.0.0.1:4310"


def test_employee_permission_and_revocation_matrix(tmp_path: Path) -> None:
    credentials = initialize(tmp_path / "enterprise")
    secrets = json.loads(credentials.read_bytes())
    workspace = credentials.parent / "workspace.sqlite"
    app = create_app(workspace)
    with ExitStack() as stack:
        clients = {}
        headers = {}
        for login, item in secrets.items():
            client = stack.enter_context(TestClient(app, base_url=ORIGIN))
            session = client.post(
                PREFIX + "/auth/login", headers={"Origin": ORIGIN},
                json={"login": login, "password": item["password"]},
            ).raise_for_status().json()["data"]
            clients[login] = client
            headers[login] = {"Origin": ORIGIN, "X-CSRF-Token": session["csrf"]}
        get = lambda role, path: clients[role].get(PREFIX + path)  # noqa: E731

        def write(role, method, path, body):
            return clients[role].request(method, PREFIX + path, headers=headers[role], json=body)

        def body(response):
            return response.raise_for_status().json()["data"]

        for role in ("specialist", "clinician", "reviewer", "finance", "management",
                     "administrator"):
            assert set(body(get(role, "/analytics/simulation"))) == {
                "synthetic", "case_count", "adjudicated_cases", "states",
            }
            admin_status = 200 if role == "administrator" else 403
            assert get(role, "/admin/users").status_code == admin_status
            assert get(role, "/billing/claims").status_code == (200 if role == "finance" else 403)
            codes = {"specialist": 200, "clinician": 200, "reviewer": 200}
            assert get(role, "/cases").status_code == codes.get(role, 403)
        assert body(get("reviewer", "/cases")) == []
        assert body(get("finance", "/billing/claims")) == []
        customer = body(get("specialist", "/cases"))[0]
        case_id = customer["case_id"]
        case_path = f"/cases/{case_id}"
        doc = case_path + "/documents/" + customer["source_refs"][0]["document_id"]
        for role in ("administrator", "management", "finance", "reviewer"):
            assert get(role, doc).status_code == 403
        assert get("specialist-two", doc).status_code == 404
        assert get("clinician", doc).status_code == 200
        assert get("specialist-two", case_path).status_code == 404
        for role in ("administrator", "management", "finance"):
            for suffix in ("", "/requirements", "/events"):
                assert get(role, case_path + suffix).status_code == 403
        assert write("clinician", "PUT", "/admin/users/DEMO-CLINICIAN", {
            "role": "reviewer", "active": True,
        }).status_code == 403
        assert body(get("clinician", "/auth/session?role=reviewer"))["actor"]["role"] == "clinician"
        for role in ("administrator", "management", "finance", "reviewer", "clinician"):
            assert get(role, case_path + "/fhir").status_code == 403
        for role in ("administrator", "management", "finance", "clinician", "specialist"):
            assert write(role, "POST", case_path + "/approve", {
                "row_version": 1, "draft_version": 1, "sha256": "0" * 64,
            }).status_code == 403
        assert get("reviewer", case_path + "/draft").status_code == 404
        assert get("finance", "/billing/claims/" + case_id).status_code == 404
        assert "password" not in json.dumps(body(get("administrator", "/admin/users")))
        rows = body(get("administrator", "/admin/assignments"))
        assert rows and all(set(row) == {"case_id", "assignees"} for row in rows)

        account = "/admin/users/DEMO-ADMINISTRATOR"
        assert write("administrator", "PUT", account, {
            "role": "clinician", "active": True,
        }).status_code == 403
        assert write("administrator", "POST", "/admin/users", {
            "login": "local-admin", "role": "administrator",
        }).status_code == 422
        created = body(write("administrator", "POST", "/admin/users", {
            "login": "new-verifier", "role": "clinician",
        }))
        assert created["active"] is False
        assert set(created) == {"actor_id", "login", "active", "role"}
        assignment = f"/admin/assignments/{case_id}"
        for forbidden in ("DEMO-ADMINISTRATOR", "DEMO-MANAGEMENT", created["actor_id"]):
            assert write("administrator", "PUT", assignment, {
                "actor_id": forbidden, "assigned": True,
            }).status_code == 422
        body(write("administrator", "PUT", assignment, {
            "actor_id": "DEMO-SPECIALIST-TWO", "assigned": True,
        }))
        assert get("specialist-two", doc).status_code == 200
        body(write("administrator", "PUT", assignment, {
            "actor_id": "DEMO-SPECIALIST-TWO", "assigned": False,
        }))
        assert get("specialist-two", doc).status_code == 404
        body(write("administrator", "PUT", "/admin/users/DEMO-SPECIALIST-TWO", {
            "role": "finance", "active": True,
        }))
        assert get("specialist-two", "/auth/session").status_code == 401
        assert write("specialist-two", "POST", case_path + "/resolve", {
            "row_version": 1,
        }).status_code == 401
        body(write("administrator", "PUT", "/admin/settings", {"queue_limit": 5}))
        assert len(body(get("specialist", "/cases"))) == 5
        body(write("administrator", "PUT", "/admin/users/DEMO-CLINICIAN", {
            "role": "clinician", "active": False,
        }))
        assert get("clinician", "/auth/session").status_code == 401
        events = body(get("administrator", "/audit"))["events"]
        kinds = {event["kind"] for event in events}
        assert {
            "account_created", "account_role_changed", "account_status_changed", "case_assignment",
            "workspace_settings",
        } <= kinds
        assert "workflow_transition" not in kinds
        assert AuditStore(workspace).verify().sequence > 20


def test_legacy_account_migration_preserves_roles_and_revokes_sessions(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    from before_care.api.sessions import SessionStore

    database = tmp_path / "old.sqlite"
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
        CREATE TABLE local_user (
          actor_id TEXT PRIMARY KEY, login TEXT UNIQUE, password_hash TEXT, role TEXT
        );
        CREATE TABLE local_session (
          token_digest TEXT PRIMARY KEY, actor_id TEXT REFERENCES local_user(actor_id),
          created_at INTEGER, expires_at INTEGER, last_seen INTEGER
        );
        CREATE TABLE local_case_assignment (
          case_id TEXT, actor_id TEXT REFERENCES local_user(actor_id)
        );
        INSERT INTO local_user VALUES ('OLD-CLINICIAN', 'reviewer', 'placeholder', 'clinician');
        INSERT INTO local_session VALUES ('legacy-session', 'OLD-CLINICIAN', 1, 99, 1);
        INSERT INTO local_case_assignment VALUES ('OLD-CASE', 'OLD-CLINICIAN');
        """)
    SessionStore(database)
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT actor_id, role, active FROM local_user").fetchall() == [
            ("OLD-CLINICIAN", "clinician", 1)
        ]
        assert db.execute("SELECT * FROM local_session").fetchall() == []
        assert db.execute("SELECT * FROM local_case_assignment").fetchall() == [
            ("OLD-CASE", "OLD-CLINICIAN")
        ]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
