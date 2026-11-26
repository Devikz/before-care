from contextlib import closing
from pathlib import Path
from secrets import token_urlsafe
from sqlite3 import IntegrityError, connect

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from before_care.api.app import PREFIX, create_app
from before_care.api.audit import AuditStore
from before_care.api.sessions import COOKIE, IDLE_AGE, SessionStore

ORIGIN = "http://127.0.0.1:4310"


def response_data(response):
    packet = response.json()
    if isinstance(packet, dict) and packet.get("schema_version") == 1:
        assert packet["request_id"] == response.headers["x-request-id"]
        return packet.get("data", {"detail": packet.get("error", {}).get("message")})
    return packet


def test_loopback_login_csrf_expiry_and_audit(db_path: Path) -> None:
    store = SessionStore(db_path)
    password = token_urlsafe(30)
    store.add_user("specialist", password, "SYN-SPECIALIST", "specialist")
    with TestClient(create_app(db_path), base_url=ORIGIN) as client:
        health = client.get(PREFIX + "/health")
        assert health.status_code == 200 and response_data(health) == {"status": "ok"}
        assert health.headers["cache-control"] == "no-store"
        assert client.get(PREFIX + "/auth/session").status_code == 401
        denied = client.post(
            PREFIX + "/auth/login", json={"login": "specialist", "password": password}
        )
        assert denied.status_code == 403
        login = client.post(
            PREFIX + "/auth/login",
            headers={"Origin": ORIGIN},
            json={"login": "specialist", "password": password},
        )
        assert login.status_code == 200
        cookie = login.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/api/v1" in cookie
        assert response_data(login)["actor"] == {"actor_id": "SYN-SPECIALIST", "role": "specialist"}
        old = client.cookies.get(COOKIE)
        assert old and store.get(old)
        assert client.post(PREFIX + "/auth/logout", headers={"Origin": ORIGIN}).status_code == 403
        relogin = client.post(
            PREFIX + "/auth/login",
            headers={"Origin": ORIGIN},
            json={"login": "specialist", "password": password},
        )
        assert relogin.status_code == 200 and store.get(old) is None
        assert response_data(client.get(PREFIX + "/auth/session")) == response_data(relogin)
        csrf = response_data(relogin)["csrf"]
        assert (
            client.post(
                PREFIX + "/auth/logout",
                headers={
                    "Origin": ORIGIN,
                    "X-CSRF-Token": csrf,
                },
            ).status_code
            == 204
        )
        assert client.get(PREFIX + "/auth/session").status_code == 401
    audit = AuditStore(db_path)
    tip = audit.verify()
    assert tip.sequence == 4
    key = Ed25519PrivateKey.generate()
    assert tip.verifies(key.public_key(), tip.signed(key))
    with closing(connect(db_path)) as db:
        with pytest.raises(IntegrityError, match="append only"):
            db.execute("UPDATE local_audit SET metadata = ?", ("{}",))
        with pytest.raises(IntegrityError, match="append only"):
            db.execute("DELETE FROM local_audit")
        assert password not in repr(db.execute("SELECT * FROM local_user").fetchall())
        assert password not in repr(db.execute("SELECT * FROM local_audit").fetchall())


def test_boundary_denies_wrong_host_origin_size_and_invalid_input(db_path: Path) -> None:
    with TestClient(create_app(db_path), base_url=ORIGIN) as client:
        assert client.get(PREFIX + "/health", headers={"Host": "remote.invalid"}).status_code == 400
        assert (
            client.get(PREFIX + "/health", headers={"Origin": "https://remote.invalid"}).status_code
            == 403
        )
        path = PREFIX + "/auth/login"
        assert client.post(path, headers={"Origin": ORIGIN}, content=b"blob").status_code == 415
        assert (
            client.post(path, headers={"Origin": ORIGIN}, json={"x": "a" * 40000}).status_code
            == 413
        )
        response = client.post(
            path, headers={"Origin": ORIGIN}, json={"login": "demo", "password": 900}
        )
        assert response.status_code == 422 and response_data(response) == {
            "detail": "Invalid request schema"
        }


def test_idle_timeout_requires_a_new_session(db_path: Path) -> None:
    store = SessionStore(db_path)
    password = token_urlsafe(30)
    store.add_user("clinician", password, "SYN-CLINICIAN", "clinician")
    session = store.authenticate("clinician", password, None, now=100)
    assert store.get(session.token, now=100 + IDLE_AGE) is None
    with closing(connect(db_path)) as db:
        assert not db.execute(
            "SELECT 1 FROM local_session WHERE token_digest = ?", (session.token,)
        ).fetchone()


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "local.sqlite"


def test_cases_use_object_scope_and_finance_admin_cannot_read_notes(db_path: Path) -> None:
    from before_care.api.cases import CaseFixture, CaseStore
    from before_care.generator.cohort import generate
    from before_care.lifecycle import Actor

    sessions = SessionStore(db_path)
    cases = CaseStore(db_path)
    first, second = generate(2)
    auth = {"Origin": ORIGIN}
    users = {}
    for email, key, role in (
        ("specialist-one", "SYN-SPECIALIST-ONE", "specialist"),
        ("specialist-two", "SYN-SPECIALIST-TWO", "specialist"),
        ("finance-viewer", "SYN-FINANCE-VIEWER", "finance"),
        ("administrator", "SYN-ADMINISTRATOR", "administrator"),
    ):
        password = token_urlsafe(30)
        sessions.add_user(email, password, key, role)
        users[email] = (Actor(actor_id=key, role=role), password)
    for generated, login in ((first, "specialist-one"), (second, "specialist-two")):
        fixture = CaseFixture.model_validate(
            {
                "episode": generated.episode,
                "coverage": generated.coverage,
                "scenario": "approve",
                "title": "Synthetic workbench case",
                "documents": [
                    d for d in generated.documents if d.identity in generated.episode.documents
                ],
            }
        )
        cases.add(fixture, (users[login][0],))

    app = create_app(db_path)
    for login in users:
        with TestClient(app, base_url=ORIGIN) as client:
            client.post(
                PREFIX + "/auth/login",
                headers=auth,
                json={
                    "login": login,
                    "password": users[login][1],
                },
            ).raise_for_status()
            visible = client.get(PREFIX + "/cases")
            other = client.get(PREFIX + "/cases/" + first.episode.episode_id)
            if login == "specialist-one":
                assert visible.status_code == other.status_code == 200
                assert len(response_data(visible)) == 1 and "documents" not in response_data(other)
            elif login == "specialist-two":
                assert visible.status_code == 200 and other.status_code == 404
                assert len(response_data(visible)) == 1
            else:
                assert visible.status_code == other.status_code == 403


def test_signed_checkpoints_detect_a_stale_restore_and_allow_verification_without_key(
    tmp_path: Path,
) -> None:
    from before_care.api.local import initialize, sign_checkpoint, verify_checkpoint

    database = initialize(tmp_path / "live").parent / "workspace.sqlite"
    archive = tmp_path / "restore.sqlite"
    first = tmp_path / "first-checkpoint.json"
    second = tmp_path / "second-checkpoint.json"
    prior = sign_checkpoint(database, first)
    with closing(connect(database)) as src, closing(connect(archive)) as dst:
        src.backup(dst)
    AuditStore(database).record("integrity_test", "completed")
    current = sign_checkpoint(database, second)
    assert current.sequence == prior.sequence + 1
    assert verify_checkpoint(archive, first) == prior
    with pytest.raises(ValueError, match="checkpoint digest or signature"):
        verify_checkpoint(archive, second)
    key = database.parent / "policy-signing.key"
    key.rename(tmp_path / "offline-backup.key")
    assert verify_checkpoint(database, second) == current
    with pytest.raises(FileNotFoundError):
        sign_checkpoint(database, tmp_path / "third-checkpoint.json")


def test_local_workbench_requires_review_and_exact_separate_approval(tmp_path: Path) -> None:
    import json

    from before_care.api.local import initialize

    credentials = initialize(tmp_path / "workbench")
    db = credentials.parent / "workspace.sqlite"
    roles = json.loads(credentials.read_bytes())
    app = create_app(db)
    with (
        TestClient(app, base_url=ORIGIN) as specialist,
        TestClient(app, base_url=ORIGIN) as reviewer,
        TestClient(app, base_url=ORIGIN) as clinician,
        TestClient(app, base_url=ORIGIN) as finance,
    ):

        def sign_in(client, login):
            result = client.post(
                PREFIX + "/auth/login",
                headers={"Origin": ORIGIN},
                json={
                    "login": login,
                    "password": roles[login]["password"],
                },
            ).raise_for_status()
            return {"Origin": ORIGIN, "X-CSRF-Token": response_data(result)["csrf"]}

        specialist_headers, reviewer_headers = (
            sign_in(specialist, "specialist"),
            sign_in(reviewer, "reviewer"),
        )
        clinician_headers = sign_in(clinician, "clinician")
        finance_headers = sign_in(finance, "finance")
        queue = response_data(specialist.get(PREFIX + "/cases").raise_for_status())
        ready = next(item for item in queue if item["title"] == "Synthetic lumbar case 01")
        url = PREFIX + "/cases/" + ready["case_id"]
        first_version = ready["snapshot"]["row_version"]
        assert specialist.get(url + "/fhir").status_code == 404

        assert (
            specialist.post(
                url + "/draft", headers=specialist_headers, json={"row_version": first_version}
            ).status_code
            == 409
        )
        specialist.post(
            url + "/resolve", headers=specialist_headers, json={"row_version": first_version}
        ).raise_for_status()
        version = response_data(specialist.get(url).raise_for_status())["snapshot"]["row_version"]
        run = response_data(
            specialist.post(
                url + "/extract", headers=specialist_headers, json={"row_version": version}
            ).raise_for_status()
        )
        assert run and all(fact["acknowledgement"] is None for fact in run)
        previously_acknowledged = next(
            fact for fact in run if fact["verification"]["verdict"] == "supported"
        )
        with closing(connect(db)) as db_connection, db_connection:
            db_connection.execute(
                "UPDATE local_case_fact SET payload_json = ? WHERE fact_id = ?",
                (json.dumps({**previously_acknowledged, "acknowledgement": {
                    "actor_id": "DEMO-CLINICIAN",
                    "acknowledged_at": previously_acknowledged["verification"]["verified_at"],
                }}), previously_acknowledged["fact_id"]),
            )
        assert response_data(specialist.get(url + "/requirements"))["readiness"]["met_count"] == 0
        finish = {"row_version": version, "action": "finish"}
        assert (
            specialist.post(
                url + "/review-actions",
                headers=specialist_headers,
                json=finish,
            ).status_code
            == 403
        )
        assert (
            clinician.post(
                url + "/review-actions",
                headers=clinician_headers,
                json=finish,
            ).status_code
            == 409
        )
        source = {"row_version": version, "fact_id": previously_acknowledged["fact_id"]}
        viewed = clinician.post(
            url + "/review-actions", headers=clinician_headers, json={**source, "action": "view"},
        ).raise_for_status()
        assert response_data(viewed)["acknowledgement"] is None
        for action in (
            {**source, "action": "acknowledge"},
            {**source, "action": "confirm_meaning"},
            {**source, "action": "confirm_meaning", "meaning_confirmed": False},
            {**source, "action": "confirm_meaning", "meaning_confirmed": 1},
            {**source, "action": "view", "meaning_confirmed": True},
        ):
            assert clinician.post(
                url + "/review-actions", headers=clinician_headers, json=action,
            ).status_code == 422
        assert specialist.post(
            url + "/review-actions", headers=specialist_headers,
            json={**source, "action": "confirm_meaning", "meaning_confirmed": True},
        ).status_code == 403
        assert response_data(specialist.get(url + "/requirements"))["readiness"]["met_count"] == 0
        assert clinician.post(
            url + "/review-actions", headers=clinician_headers, json=finish,
        ).status_code == 409
        for fact in run:
            if fact["verification"]["verdict"] == "supported":
                detail = {"row_version": version, "fact_id": fact["fact_id"]}
                confirmation = {**detail, "action": "confirm_meaning", "meaning_confirmed": True}
                specialist.post(
                    url + "/review-actions", headers=specialist_headers,
                    json={**detail, "action": "view"},
                ).raise_for_status()
                assert (
                    clinician.post(
                        url + "/review-actions",
                        headers=clinician_headers,
                        json={**confirmation, "row_version": version + 1},
                    ).status_code
                    == 409
                )
                if fact["fact_id"] != previously_acknowledged["fact_id"]:
                    assert clinician.post(
                        url + "/review-actions", headers=clinician_headers, json=confirmation,
                    ).status_code == 409
                clinician.post(
                    url + "/review-actions",
                    headers=clinician_headers,
                    json={**detail, "action": "view"},
                ).raise_for_status()
                clinician.post(
                    url + "/review-actions",
                    headers=clinician_headers,
                    json=confirmation,
                ).raise_for_status()
        done = response_data(
            clinician.post(
                url + "/review-actions",
                headers=clinician_headers,
                json={"row_version": version, "action": "finish"},
            ).raise_for_status()
        )
        draft = response_data(
            specialist.post(
                url + "/draft",
                headers=specialist_headers,
                json={"row_version": done["row_version"]},
            ).raise_for_status()
        )
        current = response_data(specialist.get(url).raise_for_status())["snapshot"]
        payload = {
            "row_version": current["row_version"],
            "draft_version": draft["payload"]["version"],
            "sha256": draft["sha256"],
        }
        assert (
            specialist.post(url + "/approve", headers=specialist_headers, json=payload).status_code
            == 403
        )
        assert (
            reviewer.post(
                url + "/approve", headers=reviewer_headers, json={**payload, "sha256": "0" * 64}
            ).status_code
            == 409
        )
        forbidden = clinician.post(url + "/approve", headers=clinician_headers, json=payload)
        assert forbidden.status_code == 403
        assert reviewer.post(url + "/review-actions", headers=reviewer_headers, json={
            "row_version": version, "action": "confirm_meaning", "meaning_confirmed": True,
            "fact_id": run[0]["fact_id"],
        }).status_code == 403
        returned = response_data(reviewer.post(
            url + "/return-draft", headers=reviewer_headers,
            json={"row_version": current["row_version"]},
        ).raise_for_status())
        assert returned["state"] == "DRAFTING" and returned["draft_version"] is None
        specialist.post(url + "/resolve", headers=specialist_headers, json={
            "row_version": returned["row_version"],
        }).raise_for_status()
        reopened = response_data(specialist.get(url))["snapshot"]
        confirmed = response_data(clinician.post(
            url + "/review-actions", headers=clinician_headers,
            json={"row_version": reopened["row_version"], "action": "finish"},
        ).raise_for_status())
        draft = response_data(specialist.post(
            url + "/draft", headers=specialist_headers,
            json={"row_version": confirmed["row_version"]},
        ).raise_for_status())
        current = response_data(specialist.get(url))["snapshot"]
        assert draft["payload"]["version"] != payload["draft_version"]
        assert reviewer.post(url + "/approve", headers=reviewer_headers, json={
            **payload, "row_version": current["row_version"],
        }).status_code == 409
        approval = reviewer.post(url + "/approve", headers=reviewer_headers, json={
            "row_version": current["row_version"], "draft_version": draft["payload"]["version"],
            "sha256": draft["sha256"],
        })
        assert approval.status_code == 200, response_data(approval)
        headers = {**specialist_headers, "Idempotency-Key": "SYNTHETIC-CASE-RECEIPT"}
        sent = response_data(specialist.post(url + "/submit", headers=headers).raise_for_status())
        assert not sent["duplicate"] and sent["receipt"]["outcome"] == "approved"
        exchange = response_data(specialist.get(url + "/fhir").raise_for_status())
        assert exchange["label"] == "FHIR R4-based, PAS-inspired prototype"
        entries = exchange["bundle"]["entry"]
        request, reply = [entry["resource"] for entry in entries[:2]]
        assert request["use"] == "preauthorization"
        assert request["identifier"][0]["value"] == draft["sha256"]
        assert reply["request"]["reference"] == f"Claim/{request['id']}"
        assert reply["preAuthRef"] == sent["receipt"]["authorization"]["authorization_id"]
        assert request["patient"] == reply["patient"]
        assert any(
            row["resource"]["resourceType"] == "Patient"
            and f"Patient/{row['resource']['id']}" == request["patient"]["reference"]
            for row in entries
        )
        with TestClient(app, base_url=ORIGIN) as outsider:
            assert outsider.get(url + "/fhir").status_code == 401
            sign_in(outsider, "specialist-two")
            assert outsider.get(url + "/fhir").status_code == 404
            sign_in(outsider, "finance")
            assert outsider.get(url + "/fhir").status_code == 403

        repeated = response_data(
            specialist.post(url + "/submit", headers=headers).raise_for_status()
        )
        assert repeated["duplicate"] and repeated["receipt"] == sent["receipt"]
        day = ready["intended_date"]
        actual_service = draft["payload"]["basis"]["service"]
        specialist.post(
            url + "/schedule", headers=specialist_headers, json={"day": day}
        ).raise_for_status()
        specialist.post(
            url + "/service",
            headers=specialist_headers,
            json={
                "synthetic": True,
                "case_id": ready["case_id"],
                "service": actual_service,
                "performed_on": day,
            },
        ).raise_for_status()
        claim = {
            "synthetic": True,
            "claim_id": "SYNTHETIC-CLAIM-001",
            "case_id": ready["case_id"],
            "authorization_id": sent["receipt"]["authorization"]["authorization_id"],
            "service": actual_service,
            "service_date": day,
        }
        billing = response_data(finance.get(PREFIX + "/billing/claims/" + ready["case_id"]))
        assert billing["actual"]["units"] == actual_service["units"]
        assert "member_id" not in json.dumps(billing) and "payload_json" not in json.dumps(billing)
        forbidden = specialist.post(url + "/claim", headers=specialist_headers, json=claim)
        assert forbidden.status_code == 403
        mismatch = {**claim, "service": {**actual_service, "laterality": "left"}}
        denied = finance.post(url + "/claim", headers=finance_headers, json=mismatch)
        assert response_data(denied) == {"allowed": False, "mismatches": ["laterality"]}
        assert (
            finance.post(
                url + "/claim/submit", headers=finance_headers, json=mismatch
            ).status_code
            == 409
        )
        assert response_data(
            finance.post(url + "/claim", headers=finance_headers, json=claim)
        )["allowed"]
        finance.post(
            url + "/claim/submit", headers=finance_headers, json=claim
        ).raise_for_status()
        first_post = response_data(
            finance.post(
                url + "/claim/adjudicate", headers=finance_headers
            ).raise_for_status()
        )
        again = response_data(
            finance.post(
                url + "/claim/adjudicate", headers=finance_headers
            ).raise_for_status()
        )
        assert first_post == again and first_post["row_version"] == 2
        readback = response_data(finance.get(PREFIX + "/billing/claims/" + ready["case_id"]))
        assert readback["posted_amounts"] == first_post
        assert "member_id" not in json.dumps(readback)
        adjudicated = response_data(specialist.get(url + "/fhir").raise_for_status())["bundle"]
        posted = {
            entry["resource"]["resourceType"]: entry["resource"]
            for entry in adjudicated["entry"][-3:]
        }
        assert posted["Claim"]["use"] == "claim"
        eob = posted["ExplanationOfBenefit"]
        assert eob["claim"]["reference"] == f"Claim/{posted['Claim']['id']}"
        assert posted["AuditEvent"]["entity"][0]["what"] == eob["claim"]
        supplements = eob["item"][0]["adjudication"]
        amounts = {
            row["category"]["coding"][0]["code"]: row["amount"]["value"] for row in supplements
        }
        assert amounts["eligible"] == amounts["benefit"] + amounts["patient-responsibility"]

        assert response_data(specialist.get(url + "/receipt"))["receipt"] == sent["receipt"]
        assert response_data(specialist.get(url + "/service"))["service"] == actual_service
        assert response_data(specialist.get(url + "/claim")) == claim
        estimated = response_data(
            specialist.post(
                url + "/finance",
                headers=specialist_headers,
                json={
                    "assumption": "reference",
                },
            ).raise_for_status()
        )
        assert estimated["expected_payer_cash_cents"] > 0
        timeline = response_data(specialist.get(url + "/events").raise_for_status())
        events = [entry["outcome"] for entry in timeline if entry["kind"] == "workflow_transition"]
        assert "approve" in events and "adjudicate_claim" in events
        confirmations = [e for e in timeline if e["kind"] == "confirm_evidence_meaning"]
        assert confirmations and all(
            e["role"] == "clinician" and len(e["evidence_digest"]) == 64 for e in confirmations
        )


def test_legacy_scale_evidence_loses_support_without_rewriting_audit(tmp_path: Path) -> None:
    from datetime import timedelta

    from before_care.api.cases import CaseStore
    from before_care.api.local import initialize
    from before_care.api.workbench import TRACE, Workbench
    from before_care.evidence import (
        AtomicFact,
        BooleanValue,
        EvidenceAcknowledgement,
        EvidenceVerification,
        FactCandidate,
        FactContext,
        SourceDocument,
        TextReference,
        VerificationVerdict,
        text_sha256,
    )
    from before_care.lifecycle import Actor, IllegalTransition

    db_path = initialize(tmp_path / "legacy-review").parent / "workspace.sqlite"
    cases = CaseStore(db_path)
    work = Workbench(cases)
    specialist = Actor(actor_id="DEMO-SPECIALIST", role="specialist")
    case_id = next(row.case_id for row in cases.queue(specialist)
                   if row.title == "Synthetic lumbar case 04")
    original = cases.require(specialist, case_id, "case_prepare")
    time = original.episode.index_time - timedelta(days=1)
    text = "Reviewer could not confirm that the same instrument was used at both visits."
    digest = text_sha256(text)
    document = SourceDocument.model_validate({
        "synthetic": True, "patient_id": original.episode.patient_id, "episode_id": case_id,
        "identity": {"document_id": "DOC-LEGACY-SCALE", "version": 1, "sha256": digest},
        "original_sha256": digest, "authored_at": time, "recorded_at": time,
        "author_role": "clinician", "original_text": text,
    })
    episode = original.episode.model_copy(update={
        "documents": (*original.episode.documents, document.identity),
    })
    case = original.model_copy(update={"episode": episode,
                                      "documents": (*original.documents, document)})
    fact = AtomicFact(
        fact_id="FACT-LEGACY-SCALE", episode_id=case_id, extraction=TRACE,
        candidate=FactCandidate(
            fact_key="same_diagnostic_pain_scale", value=BooleanValue(kind="boolean", value=True),
            context=FactContext(subject_scope="patient", event_status="observed"),
            effective_date=None, negated=False, hedged=False,
            provenance=TextReference(kind="text", document=document.identity, char_start=0,
                                     char_end=len(text), quote=text, quote_sha256=digest),
        ),
        verification=EvidenceVerification(verdict=VerificationVerdict.SUPPORTED,
                                          reason="contextual_match", verifier_version="CONTEXT-1",
                                          verified_at=time),
        acknowledgement=EvidenceAcknowledgement(actor_id=specialist.actor_id, acknowledged_at=time),
    )
    work.resolve(case, specialist, 1)
    with cases.connect() as db:
        db.execute("INSERT INTO local_case_fact VALUES (?, ?, ?, ?)",
                   (case_id, "FCT-06", fact.fact_id, fact.model_dump_json()))

    checked, = work.facts(case)
    assert checked.verification.verdict is VerificationVerdict.UNVERIFIED
    assert checked.acknowledgement is None
    assert work.view_evidence(case, specialist, 2, fact.fact_id) == checked
    clinician = Actor(actor_id="DEMO-CLINICIAN", role="clinician")
    with pytest.raises(IllegalTransition, match="Unresolved evidence"):
        work.confirm_meaning(case, clinician, 2, fact.fact_id)
    for verdict in (
        VerificationVerdict.UNVERIFIED, VerificationVerdict.AMBIGUOUS,
        VerificationVerdict.CONTRADICTED,
    ):
        uncertain = fact.model_copy(update={
            "fact_id": "FACT-" + verdict.value.upper(),
            "acknowledgement": None,
            "verification": fact.verification.model_copy(update={"verdict": verdict}),
        })
        with cases.connect() as db:
            db.execute(
                "INSERT INTO local_case_fact VALUES (?, ?, ?, ?)",
                (case_id, "FCT-06", uncertain.fact_id, uncertain.model_dump_json()),
            )
        work.view_evidence(case, clinician, 2, uncertain.fact_id)
        with pytest.raises(IllegalTransition, match="Unresolved evidence"):
            work.confirm_meaning(case, clinician, 2, uncertain.fact_id)
    with pytest.raises(IllegalTransition, match="Requirements still need evidence"):
        work.end_review(case, clinician, 2)
    with cases.connect() as db:
        saved = db.execute("SELECT payload_json FROM local_case_fact WHERE fact_id = ?",
                           (fact.fact_id,)).fetchone()
    assert AtomicFact.model_validate_json(saved["payload_json"]) == fact
    cases.audit.verify()


def test_restart_recovers_existing_receipt_and_signed_policy_scope(tmp_path: Path) -> None:
    from before_care.api.cases import CaseStore
    from before_care.api.local import initialize
    from before_care.api.workbench import Workbench
    from before_care.core.authorization import payload_sha256
    from before_care.lifecycle import Actor, IllegalTransition
    from before_care.mock_payer.gateway import MockPayerTimeout

    db_path = initialize(tmp_path / "recovery").parent / "workspace.sqlite"
    specialist = Actor(actor_id="DEMO-SPECIALIST", role="specialist")
    clinician = Actor(actor_id="DEMO-CLINICIAN", role="clinician")
    admin = Actor(actor_id="DEMO-ADMINISTRATOR", role="administrator")
    cases = CaseStore(db_path)
    work = Workbench(cases)
    queue = cases.queue(specialist)
    urgent = queue[0]
    assert urgent.urgency == "urgent"
    manual = cases.require(specialist, urgent.case_id, "case_prepare")
    work.resolve(manual, specialist, urgent.snapshot.row_version)
    assert cases.workflow.get(urgent.case_id).state == "MANUAL_REVIEW"
    row = next(item for item in queue if item.title == "Synthetic lumbar case 04")
    fixture = cases.require(specialist, row.case_id, "case_prepare")
    work.resolve(fixture, specialist, 1)
    for fact in work.extract(fixture, specialist, 2):
        if fact.verification.verdict == "supported":
            work.view_evidence(fixture, clinician, 2, fact.fact_id)
            work.confirm_meaning(fixture, clinician, 2, fact.fact_id)
    reviewed = work.end_review(fixture, clinician, 2)
    basis = work.draft_basis(fixture)
    draft = work.gateway.prepare(basis, actor=specialist, expected_version=reviewed.row_version)
    row = cases.queue_row(fixture)
    active_id = basis.policy_family + "-" + basis.policy_version
    with pytest.raises(IllegalTransition, match="administrator"):
        work.policies.deactivate(active_id, specialist)
    work.policies.deactivate(active_id, admin)
    with pytest.raises(IllegalTransition, match="manual review"):
        work.draft_basis(fixture)
    work.policies.activate(active_id, admin)
    work.gateway.approve(
        basis,
        actor=Actor(actor_id="DEMO-REVIEWER", role="reviewer"),
        expected_version=row.snapshot.row_version,
        draft_version=draft.version,
        approved_sha256=payload_sha256(draft),
    )
    with pytest.raises(MockPayerTimeout):
        work.gateway.submit(
            basis,
            actor=specialist,
            key="DEMO-RESTART-CHECK",
            decided_on=basis.intended_date,
            scenario=fixture.scenario,
        )
    assert cases.workflow.get(row.case_id).state == "SUBMITTING"
    receipt = work.gateway.payer.lookup("DEMO-RESTART-CHECK")
    assert receipt and receipt.outcome == "approved"
    create_app(db_path)
    restored = CaseStore(db_path).workflow.get(row.case_id)
    assert restored.state == "PAYER_APPROVED"
    assert AuditStore(db_path).verify().sequence > 15
