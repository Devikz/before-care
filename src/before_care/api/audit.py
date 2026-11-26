"""Append-only local audit with a verifiable hash chain and signed checkpoints."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from time import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from before_care.contracts import Contract, FactKey, Identifier, Sha256
from before_care.lifecycle import Role

GENESIS = "0" * 64
DDL = """
CREATE TABLE IF NOT EXISTS local_audit (
    sequence INTEGER PRIMARY KEY, metadata TEXT NOT NULL,
    predecessor TEXT NOT NULL, digest TEXT NOT NULL UNIQUE
);
CREATE TRIGGER IF NOT EXISTS local_audit_no_update BEFORE UPDATE ON local_audit
BEGIN SELECT RAISE(ABORT, 'audit is append only'); END;
CREATE TRIGGER IF NOT EXISTS local_audit_no_delete BEFORE DELETE ON local_audit
BEGIN SELECT RAISE(ABORT, 'audit is append only'); END;
"""


class AuditEvent(Contract):
    kind: FactKey
    actor_id: Identifier | None = None
    role: Role | None = None
    object_id: Identifier | None = None
    subject_id: Identifier | None = None
    outcome: FactKey
    recorded_epoch: int
    row_version: int | None = None
    evidence_digest: Sha256 | None = None


@dataclass(frozen=True)
class AuditTip:
    sequence: int
    digest: str

    def signing_bytes(self) -> bytes:
        return f"before-care-audit-v1\n{self.sequence}\n{self.digest}\n".encode()

    def signed(self, signer: Ed25519PrivateKey) -> bytes:
        return signer.sign(self.signing_bytes())

    def verifies(self, public_key: Ed25519PublicKey, signature: bytes) -> bool:
        try:
            public_key.verify(signature, self.signing_bytes())
        except InvalidSignature:
            return False
        return True


def _sum(sequence: int, predecessor: str, metadata: str) -> str:
    return sha256(f"{sequence}\n{predecessor}\n{metadata}".encode()).hexdigest()


class AuditStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        with closing(sqlite3.connect(path, timeout=5)) as connection, connection:
            connection.executescript(DDL)

    @staticmethod
    def append_to(connection: sqlite3.Connection, event: AuditEvent) -> AuditTip:
        latest = connection.execute(
            "SELECT sequence, digest FROM local_audit ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        sequence, preceding = latest if latest else (0, GENESIS)
        next_seq = sequence + 1
        metadata = json.dumps(event.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        digest = _sum(next_seq, preceding, metadata)
        connection.execute(
            "INSERT INTO local_audit VALUES (?, ?, ?, ?)", (next_seq, metadata, preceding, digest)
        )
        return AuditTip(next_seq, digest)

    def record(
        self,
        kind: str,
        outcome: str,
        *,
        actor_id: str | None = None,
        role: Role | None = None,
        object_id: str | None = None,
    ) -> AuditTip:
        event = AuditEvent(
            kind=kind,
            outcome=outcome,
            actor_id=actor_id,
            role=role,
            object_id=object_id,
            recorded_epoch=int(time()),
        )
        with closing(sqlite3.connect(self.path, timeout=5)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            return self.append_to(connection, event)

    def verify(self) -> AuditTip:
        prior = AuditTip(0, GENESIS)
        with closing(sqlite3.connect(self.path, timeout=5)) as connection:
            rows = connection.execute(
                "SELECT sequence, metadata, predecessor, digest FROM local_audit ORDER BY sequence"
            )
            for sequence, metadata, predecessor, recorded in rows:
                AuditEvent.model_validate_json(metadata)
                if (
                    sequence != prior.sequence + 1
                    or prior.digest != predecessor
                    or recorded != _sum(sequence, predecessor, metadata)
                ):
                    raise ValueError("local audit verification failed")
                prior = AuditTip(sequence, recorded)
        return prior
