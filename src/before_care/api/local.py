"""Bootstrap a local synthetic workspace, serve it, or verify its audit chain."""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from getpass import getpass
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory

import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from before_care.api.app import create_app
from before_care.api.audit import GENESIS, AuditStore, AuditTip
from before_care.api.cases import CaseFixture, CaseStore
from before_care.api.permissions import UserRole
from before_care.api.policy_store import SignedPolicies
from before_care.api.security import LocalAddress
from before_care.api.sessions import SessionStore
from before_care.contracts import Urgency
from before_care.core.coverage import load_demo_catalogs
from before_care.episodes import DocumentIdentity
from before_care.extraction.structured import StructuredSource, canonical_hash
from before_care.generator.cohort import generate
from before_care.lifecycle import Actor
from before_care.mock_payer.gateway import Scenario

USERS: tuple[tuple[str, str, UserRole], ...] = (
    ("specialist", "DEMO-SPECIALIST", "specialist"),
    ("clinician", "DEMO-CLINICIAN", "clinician"),
    ("administrator", "DEMO-ADMINISTRATOR", "administrator"),
    ("finance", "DEMO-FINANCE", "finance"),
    ("specialist-two", "DEMO-SPECIALIST-TWO", "specialist"),
    ("reviewer", "DEMO-REVIEWER", "reviewer"),
    ("management", "DEMO-MANAGEMENT", "management"),
)


def initialize(directory: Path) -> Path:
    if directory.exists():
        raise FileExistsError("The local workspace is already initialized")
    directory.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with TemporaryDirectory(prefix="before-care-local-", dir=directory.parent) as pending:
        stage = Path(pending)
        database = stage / "workspace.sqlite"
        auth = SessionStore(database)
        cases = CaseStore(database)
        audit = AuditStore(database)
        public_actors = []
        credentials = {}
        for login, actor_id, role in USERS:
            password = token_urlsafe(24)
            auth.add_user(login, password, actor_id, role)
            public_actors.append(Actor(actor_id=actor_id, role=role))
            credentials[login] = {"password": password, "role": role}
        private = stage / "policy-signing.key"
        descriptor = os.open(private, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(Ed25519PrivateKey.generate().private_bytes_raw())
        SignedPolicies(cases).initialize(private, load_demo_catalogs()[2], public_actors[2])
        scenarios = (Scenario.APPROVE, Scenario.PEND, Scenario.DENY, Scenario.TIMEOUT_AFTER)
        pool = generate(400)
        ready = tuple(
            sample
            for sample in pool
            if set(sample.statuses.values()) == {"met"}
            and sample.episode.request.procedure_phase == "diagnostic_initial"
        )[:4]
        if len(ready) < 4:
            raise ValueError("the fixed seed lacks the four required workflow cases")
        for index, sample in enumerate((*ready, *pool[:8]), 1):
            episode = sample.episode
            resource = None
            fields: dict[str, str] = {}
            if index <= 4:
                values = {
                    fact.candidate.fact_key: fact.candidate.value.model_dump(mode="json")
                    for fact in sample.facts
                    if fact.candidate.fact_key != "diagnostic_session"
                }
                payload = {"facts": values}
                identity = DocumentIdentity(
                    document_id=f"SYN-HISTORY-{episode.episode_id}",
                    version=1,
                    sha256=canonical_hash(payload),
                )
                resource = StructuredSource(
                    identity=identity,
                    episode_id=episode.episode_id,
                    patient_id=episode.patient_id,
                    recorded_at=episode.index_time,
                    payload=payload,
                )
                fields = {key: f"/facts/{key}" for key in values}
                episode = episode.model_copy(update={"structured_sources": (identity,)})
            if index == 5:
                request = episode.request.model_copy(update={"clinician_urgency": Urgency.URGENT})
                episode = episode.model_copy(update={"request": request})
            fixture = CaseFixture(
                episode=episode,
                coverage=sample.coverage,
                documents=tuple(
                    doc for doc in sample.documents if doc.identity in episode.documents
                ),
                title=f"Synthetic lumbar case {index:02d}",
                scenario=scenarios[(index - 1) % len(scenarios)],
                structured=resource,
                structured_fields=fields,
            )
            owner = public_actors[0] if index <= 10 else public_actors[4]
            cases.add(fixture, (owner, public_actors[1], public_actors[3], public_actors[5]))
        audit.record("workspace_created", "completed")
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        handle = os.open(stage / "sign-in.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(credentials, stream, indent=2)
            stream.write("\n")
        stage.rename(directory)
    return directory / "sign-in.json"


def sign_checkpoint(database: Path, output: Path) -> AuditTip:
    tip = AuditStore(database).verify()
    signer = Ed25519PrivateKey.from_private_bytes(
        (database.parent / "policy-signing.key").read_bytes()
    )
    packet = {
        "schema_version": 1,
        "sequence": tip.sequence,
        "sha256": tip.digest,
        "public_key": signer.public_key().public_bytes_raw().hex(),
        "signature": tip.signed(signer).hex(),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(packet, stream, indent=2)
        stream.write("\n")
    return tip


def verify_checkpoint(database: Path, checkpoint: Path) -> AuditTip:
    packet = json.loads(checkpoint.read_bytes())
    tip = AuditTip(packet["sequence"], packet["sha256"])
    latest = AuditStore(database).verify()
    with closing(sqlite3.connect(database)) as db:
        trusted = db.execute("SELECT key FROM local_policy_trust WHERE id=1").fetchone()
        committed = db.execute(
            "SELECT digest FROM local_audit WHERE sequence=?", (tip.sequence,)
        ).fetchone()
    expected = GENESIS if tip.sequence == 0 else committed[0] if committed else None
    if (
        packet["schema_version"] != 1
        or trusted is None
        or trusted[0].hex() != packet["public_key"]
        or expected != tip.digest
        or latest.sequence < tip.sequence
        or not tip.verifies(
            Ed25519PublicKey.from_public_bytes(trusted[0]), bytes.fromhex(packet["signature"])
        )
    ):
        raise ValueError("audit checkpoint digest or signature did not verify")
    return tip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("init", "serve", "verify-audit", "checkpoint", "provision-user"),
    )
    parser.add_argument("--directory", type=Path, default=Path(".local/workbench"))
    parser.add_argument("--port", type=int, default=4310)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--login")
    args = parser.parse_args()
    try:
        if args.action == "init":
            print(
                f"Workspace initialized. Local generated credentials: {initialize(args.directory)}"
            )
            return
        database = args.directory / "workspace.sqlite"
        if not database.is_file():
            raise FileNotFoundError("Initialize the local workspace before using it")
        if args.action == "provision-user":
            if not args.login:
                parser.error("provision-user requires --login")
            password = getpass("New local password: ")
            if password != getpass("Repeat local password: "):
                raise ValueError("Passwords do not match")
            SessionStore(database).provision(args.login, password)
            print("Credential provisioned and prior sessions revoked.")
            return
        if args.action == "checkpoint":
            if args.checkpoint is None:
                parser.error("checkpoint requires an output path")
            tip = sign_checkpoint(database, args.checkpoint)
            print(f"Signed an audit checkpoint at event {tip.sequence}.")
            return
        if args.action == "verify-audit":
            tip = (
                verify_checkpoint(database, args.checkpoint)
                if args.checkpoint is not None
                else AuditStore(database).verify()
            )
            print(f"Verified {tip.sequence} audit events. Tip SHA-256 {tip.digest}.")
            return
        address = LocalAddress(args.port)
        uvicorn.run(
            create_app(database, address=address),
            host="127.0.0.1",
            port=address.port,
            access_log=False,
            proxy_headers=False,
            server_header=False,
            limit_concurrency=20,
            timeout_keep_alive=5,
        )
    except (OSError, ValueError) as error:
        parser.exit(2, f"Local workspace error: {error}\n")


if __name__ == "__main__":
    main()
