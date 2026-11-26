"""Deterministic mock outcomes and durable idempotency on local SQLite."""

from contextlib import closing
from datetime import date, timedelta
from enum import StrEnum
from hashlib import sha256
from pathlib import Path
from sqlite3 import Connection, Row, connect
from typing import Literal, Self

from pydantic import model_validator

from before_care.contracts import Contract, Identifier, PositiveVersion, Sha256
from before_care.core.authorization import Authorization, DraftPayload, payload_sha256


class MockPayerTimeout(Exception):
    """The simulated transport did not return a receipt."""


class PayerConflict(Exception):
    """Receipt key or approved draft version binds to different content."""


class Scenario(StrEnum):
    APPROVE = "approve"
    PEND = "pend"
    DENY = "deny"
    INVALID = "invalid"
    TIMEOUT_BEFORE = "timeout_before_receipt"
    TIMEOUT_AFTER = "timeout_after_receipt"


class Receipt(Contract):
    receipt_id: Identifier
    case_id: Identifier
    draft_version: PositiveVersion
    payload_sha256: Sha256
    decided_on: date
    outcome: Literal["approved", "pended", "denied", "invalid"]
    authorization: Authorization | None = None
    respond_by: date | None = None
    reason: Literal["more_information", "administrative_denial", "invalid_request"] | None = None

    @model_validator(mode="after")
    def check_outcome(self) -> Self:
        if (self.authorization is not None) != (self.outcome == "approved"):
            raise ValueError("only an approved receipt carries an authorization")
        if (self.respond_by is not None) != (self.outcome == "pended"):
            raise ValueError("only a pended receipt carries a response deadline")
        if (self.reason is None) != (self.outcome == "approved"):
            raise ValueError("a non-approval requires a local reason code")
        return self


class ReceiptResult(Contract):
    receipt: Receipt
    duplicate: bool


SCHEMA = """
CREATE TABLE IF NOT EXISTS mock_payer_receipts (
    idempotency_key TEXT PRIMARY KEY NOT NULL,
    case_id TEXT NOT NULL,
    draft_version INTEGER NOT NULL,
    payload_sha256 TEXT NOT NULL,
    receipt_json TEXT NOT NULL,
    UNIQUE (case_id, draft_version)
);
CREATE TRIGGER IF NOT EXISTS mock_receipts_no_update
BEFORE UPDATE ON mock_payer_receipts
BEGIN SELECT RAISE(ABORT, 'mock receipts are immutable'); END;
CREATE TRIGGER IF NOT EXISTS mock_receipts_no_delete
BEFORE DELETE ON mock_payer_receipts
BEGIN SELECT RAISE(ABORT, 'mock receipts are immutable'); END;
"""


def _outcome(draft: DraftPayload, digest: str, decided_on: date, scenario: Scenario) -> Receipt:
    basis = draft.basis
    suffix = sha256(f"{basis.case_id}:{draft.version}:{digest}".encode()).hexdigest()[:20].upper()
    receipt = {
        "receipt_id": f"RECEIPT-{suffix}", "case_id": basis.case_id,
        "draft_version": draft.version, "payload_sha256": digest, "decided_on": decided_on,
    }
    if scenario is Scenario.PEND:
        return Receipt.model_validate({
            **receipt, "outcome": "pended", "reason": "more_information",
            "respond_by": decided_on + timedelta(days=7),
        })
    if scenario is Scenario.DENY:
        return Receipt.model_validate({
            **receipt, "outcome": "denied", "reason": "administrative_denial",
        })
    if scenario is Scenario.INVALID or basis.intended_date < decided_on:
        return Receipt.model_validate({
            **receipt, "outcome": "invalid", "reason": "invalid_request",
        })
    approved = Authorization(
        synthetic=True, authorization_id=f"DEMO-AUTH-{suffix}", case_id=basis.case_id,
        draft_version=draft.version, plan_id=basis.plan_id, payer_id=basis.payer_id,
        service=basis.service, valid_from=decided_on,
        valid_through=basis.intended_date + timedelta(days=30), provider_specific=True,
    )
    return Receipt.model_validate({**receipt, "outcome": "approved", "authorization": approved})


class MockPayer:
    def __init__(self, database: Path) -> None:
        self.database = database
        with closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)

    def _connect(self) -> Connection:
        connection = connect(self.database, timeout=5)
        connection.row_factory = Row
        return connection

    def lookup(self, key: str) -> Receipt | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT receipt_json FROM mock_payer_receipts WHERE idempotency_key = ?", (key,)
            ).fetchone()
        return Receipt.model_validate_json(row[0]) if row else None

    def submit(
        self, draft: DraftPayload, *, key: str, decided_on: date, scenario: Scenario
    ) -> ReceiptResult:
        digest = payload_sha256(draft)
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """
                SELECT * FROM mock_payer_receipts WHERE idempotency_key = ?
                OR (case_id = ? AND draft_version = ?)
                """,
                (key, draft.basis.case_id, draft.version),
            ).fetchall()
            if existing:
                row = existing[0]
                if (
                    len(existing) != 1 or row["payload_sha256"] != digest
                    or row["idempotency_key"] != key
                ):
                    raise PayerConflict("receipt key or draft version already has another binding")
                receipt = Receipt.model_validate_json(row["receipt_json"])
                return ReceiptResult(receipt=receipt, duplicate=True)
            if scenario is Scenario.TIMEOUT_BEFORE:
                raise MockPayerTimeout("the simulated receipt was not created")
            receipt = _outcome(draft, digest, decided_on, scenario)
            connection.execute(
                "INSERT INTO mock_payer_receipts VALUES (?, ?, ?, ?, ?)",
                (key, draft.basis.case_id, draft.version, digest, receipt.model_dump_json()),
            )
        if scenario is Scenario.TIMEOUT_AFTER:
            raise MockPayerTimeout("the simulated response was lost after the receipt was created")
        return ReceiptResult(receipt=receipt, duplicate=False)
