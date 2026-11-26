"""Persist reviewed and signed synthetic policy bundle versions."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from before_care.api.audit import AuditEvent, AuditStore
from before_care.api.cases import CaseStore
from before_care.api.permissions import require_current
from before_care.core.authorization import canonical_json
from before_care.lifecycle import Actor, IllegalTransition
from before_care.policy_contracts import PolicyBundle

DDL = """
CREATE TABLE IF NOT EXISTS local_policy_trust (
    id INTEGER PRIMARY KEY CHECK(id=1), key BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS local_policy_bundle (
    bundle_id TEXT PRIMARY KEY, body BLOB NOT NULL, signature BLOB NOT NULL,
    active INTEGER NOT NULL DEFAULT 0 CHECK(active IN (0,1))
);
CREATE TRIGGER IF NOT EXISTS local_policy_body_immutable
BEFORE UPDATE OF body, signature, bundle_id ON local_policy_bundle
BEGIN SELECT RAISE(ABORT, 'signed policies are immutable'); END;
CREATE TRIGGER IF NOT EXISTS local_policy_trust_immutable
BEFORE UPDATE ON local_policy_trust
BEGIN SELECT RAISE(ABORT, 'local trust record is immutable'); END;
"""


def signing_data(bundle: PolicyBundle) -> bytes:
    return b"before-care-synthetic-policy-v1\n" + canonical_json(bundle).encode()


class SignedPolicies:
    def __init__(self, cases: CaseStore) -> None:
        self.cases = cases
        with cases.connect() as db:
            db.executescript(DDL)

    def initialize(
        self, private_path: Path, policies: tuple[PolicyBundle, ...], actor: Actor
    ) -> None:
        if actor.role != "administrator":
            raise IllegalTransition("Policy initialization requires a local administrator")
        private = Ed25519PrivateKey.from_private_bytes(private_path.read_bytes())
        with self.cases.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor)
            db.execute(
                "INSERT INTO local_policy_trust VALUES (1, ?)",
                (private.public_key().public_bytes_raw(),),
            )
            for bundle in policies:
                bundle_id = f"{bundle.family_id}-{bundle.version}"
                db.execute(
                    "INSERT INTO local_policy_bundle VALUES (?, ?, ?, 0)",
                    (
                        bundle_id,
                        canonical_json(bundle).encode(),
                        private.sign(signing_data(bundle)),
                    ),
                )
        for bundle in policies:
            self.activate(f"{bundle.family_id}-{bundle.version}", actor)

    @staticmethod
    def _trust(db: sqlite3.Connection) -> Ed25519PublicKey | None:
        row = db.execute("SELECT key FROM local_policy_trust WHERE id = 1").fetchone()
        return Ed25519PublicKey.from_public_bytes(row["key"]) if row else None

    @staticmethod
    def _checked(row: sqlite3.Row, key: Ed25519PublicKey) -> PolicyBundle:
        bundle = PolicyBundle.model_validate_json(row["body"])
        if (
            row["bundle_id"] != f"{bundle.family_id}-{bundle.version}"
            or canonical_json(bundle).encode() != row["body"]
        ):
            raise IllegalTransition("Policy bundle identity or encoding did not verify")
        try:
            key.verify(row["signature"], signing_data(bundle))
        except InvalidSignature as error:
            raise IllegalTransition("Policy bundle signature did not verify") from error
        return bundle

    def active(self) -> tuple[PolicyBundle, ...]:
        with self.cases.connect() as db:
            key = self._trust(db)
            if key is None:
                return ()
            rows = db.execute(
                "SELECT * FROM local_policy_bundle WHERE active = 1 ORDER BY bundle_id"
            )
            return tuple(self._checked(row, key) for row in rows)

    def activate(self, bundle_id: str, actor: Actor) -> PolicyBundle:
        if actor.role != "administrator":
            raise IllegalTransition("Policy activation requires a local administrator")
        with self.cases.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor)
            key = self._trust(db)
            row = db.execute(
                "SELECT * FROM local_policy_bundle WHERE bundle_id = ?", (bundle_id,)
            ).fetchone()
            if key is None or row is None:
                raise IllegalTransition("Registered signed policy is unavailable")
            bundle = self._checked(row, key)
            if row["active"]:
                return bundle
            for prior in db.execute("SELECT * FROM local_policy_bundle WHERE active=1"):
                other = self._checked(prior, key)
                same_registry = (
                    bundle.family_id,
                    bundle.payer_id,
                    bundle.jurisdiction,
                    bundle.site,
                ) == (
                    other.family_id,
                    other.payer_id,
                    other.jurisdiction,
                    other.site,
                )
                overlap = (
                    bundle.effective_to_exclusive is None
                    or other.effective_from < bundle.effective_to_exclusive
                ) and (
                    other.effective_to_exclusive is None
                    or bundle.effective_from < other.effective_to_exclusive
                )
                if same_registry and overlap:
                    raise IllegalTransition("An active policy version overlaps these dates")
            db.execute(
                "UPDATE local_policy_bundle SET active = 1 WHERE bundle_id = ?", (bundle_id,)
            )
            AuditStore.append_to(
                db,
                AuditEvent(
                    kind="policy_activation",
                    actor_id=actor.actor_id,
                    role=actor.role,
                    object_id=bundle_id,
                    outcome="activated",
                    recorded_epoch=int(datetime.now(UTC).timestamp()),
                ),
            )
            return bundle

    def deactivate(self, bundle_id: str, actor: Actor) -> PolicyBundle:
        if actor.role != "administrator":
            raise IllegalTransition("Policy rollback requires a local administrator")
        with self.cases.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor)
            key = self._trust(db)
            row = db.execute(
                "SELECT * FROM local_policy_bundle WHERE bundle_id = ?", (bundle_id,)
            ).fetchone()
            if key is None or row is None:
                raise IllegalTransition("Registered signed policy is unavailable")
            bundle = self._checked(row, key)
            if row["active"]:
                db.execute(
                    "UPDATE local_policy_bundle SET active = 0 WHERE bundle_id = ?", (bundle_id,)
                )
                AuditStore.append_to(
                    db,
                    AuditEvent(
                        kind="policy_activation",
                        actor_id=actor.actor_id,
                        role=actor.role,
                        object_id=bundle_id,
                        outcome="rolled_back",
                        recorded_epoch=int(datetime.now(UTC).timestamp()),
                    ),
                )
            return bundle

    def registered(self) -> tuple[tuple[PolicyBundle, bool], ...]:
        with self.cases.connect() as db:
            key = self._trust(db)
            if key is None:
                return ()
            rows = db.execute("SELECT * FROM local_policy_bundle ORDER BY bundle_id")
            return tuple((self._checked(row, key), bool(row["active"])) for row in rows)
