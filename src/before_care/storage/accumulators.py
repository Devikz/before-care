"""Event-based fictional accumulator ledger with replayable corrections."""

from collections.abc import Sequence
from contextlib import closing
from datetime import date
from pathlib import Path
from sqlite3 import Connection, Row, connect
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, TypeAdapter, model_validator

from before_care.contracts import Cents, Contract, Identifier
from before_care.core.finance import allocate_claim
from before_care.finance_contracts import (
    AccumulatorSnapshot,
    BenefitVariant,
    CalendarYear,
    ClaimAllocation,
)


class LedgerConflict(Exception):
    """The account or receipt identity conflicts with a stored record."""


class LedgerKey(Contract):
    member_id: Identifier
    plan_id: Identifier
    benefit_year: CalendarYear

    def parameters(self) -> tuple[str, str, int]:
        return self.member_id, self.plan_id, self.benefit_year


class LedgerEventBase(Contract):
    ledger: LedgerKey
    event_id: Identifier
    idempotency_key: Identifier
    at: AwareDatetime


class Adjudication(LedgerEventBase):
    kind: Literal["adjudicate"]
    claim_line_id: Identifier
    service_date: date
    allowed_cents: Cents
    outcome: Literal["covered_in_network", "denied", "noncovered", "out_of_network"]

    @model_validator(mode="after")
    def check_service_year(self) -> Self:
        if self.service_date.year != self.ledger.benefit_year:
            raise ValueError("the service date belongs to a different benefit year")
        if self.at.date() < self.service_date:
            raise ValueError("adjudication cannot precede the service date")
        return self


class Reversal(LedgerEventBase):
    kind: Literal["reverse"]
    original_event_id: Identifier
    reason: Literal["void", "adjustment", "posted_in_error"]


type LedgerEvent = Annotated[Adjudication | Reversal, Field(discriminator="kind")]
EVENT: TypeAdapter[LedgerEvent] = TypeAdapter(LedgerEvent)


class AllocationChange(Contract):
    claim_line_id: Identifier
    before: ClaimAllocation | None
    after: ClaimAllocation | None


class LedgerReceipt(Contract):
    event_id: Identifier
    snapshot: AccumulatorSnapshot
    changes: tuple[AllocationChange, ...]


SCHEMA = """
CREATE TABLE IF NOT EXISTS accumulator_accounts (
    member_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    benefit_year INTEGER NOT NULL,
    opening_json TEXT NOT NULL,
    benefit_json TEXT NOT NULL,
    current_json TEXT NOT NULL,
    row_version INTEGER NOT NULL CHECK (row_version > 0),
    PRIMARY KEY (member_id, plan_id, benefit_year)
);
CREATE TABLE IF NOT EXISTS accumulator_events (
    event_id TEXT PRIMARY KEY NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL,
    member_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    benefit_year INTEGER NOT NULL,
    row_version INTEGER NOT NULL,
    claim_line_id TEXT UNIQUE,
    reversal_of TEXT UNIQUE REFERENCES accumulator_events(event_id),
    event_json TEXT NOT NULL,
    receipt_json TEXT NOT NULL,
    UNIQUE (member_id, plan_id, benefit_year, row_version),
    FOREIGN KEY (member_id, plan_id, benefit_year)
      REFERENCES accumulator_accounts (member_id, plan_id, benefit_year)
);
CREATE TRIGGER IF NOT EXISTS accumulator_events_no_update
BEFORE UPDATE ON accumulator_events
BEGIN SELECT RAISE(ABORT, 'accumulator events are immutable'); END;
CREATE TRIGGER IF NOT EXISTS accumulator_events_no_delete
BEFORE DELETE ON accumulator_events
BEGIN SELECT RAISE(ABORT, 'accumulator events are immutable'); END;
"""


def _calculate(
    opening: AccumulatorSnapshot,
    benefit: BenefitVariant,
    events: Sequence[LedgerEvent],
    revision: int,
) -> tuple[AccumulatorSnapshot, dict[str, ClaimAllocation]]:
    reversed_ids = {event.original_event_id for event in events if isinstance(event, Reversal)}
    lines = sorted(
        (event for event in events if isinstance(event, Adjudication)),
        key=lambda event: (event.at, event.event_id),
    )
    allocations: dict[str, ClaimAllocation] = {}
    balances = opening
    for line in lines:
        if line.event_id in reversed_ids or line.outcome != "covered_in_network":
            continue
        allocation = allocate_claim(line.allowed_cents, benefit, balances)
        allocations[line.claim_line_id] = allocation
        balances = AccumulatorSnapshot(
            member_id=balances.member_id, plan_id=balances.plan_id,
            benefit_year=balances.benefit_year, row_version=revision,
            deductible_remaining_cents=(
                balances.deductible_remaining_cents - allocation.deductible_credit_cents
            ),
            oop_remaining_cents=(
                balances.oop_remaining_cents - allocation.out_of_pocket_credit_cents
            ),
        )
    return balances.model_copy(update={"row_version": revision}), allocations


class AccumulatorLedger:
    def __init__(self, database: Path) -> None:
        self.database = database
        with closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)

    def _connect(self) -> Connection:
        connection = connect(self.database, timeout=5)
        connection.row_factory = Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _account(connection: Connection, key: LedgerKey) -> Row:
        row: Row | None = connection.execute(
            """
            SELECT * FROM accumulator_accounts
            WHERE member_id = ? AND plan_id = ? AND benefit_year = ?
            """,
            key.parameters(),
        ).fetchone()
        if row is None:
            raise LedgerConflict("benefit year is not open for this member and plan")
        return row

    def open_year(
        self, key: LedgerKey, benefit: BenefitVariant, *,
        deductible_remaining_cents: int | None = None,
        oop_remaining_cents: int | None = None,
    ) -> AccumulatorSnapshot:
        if key.plan_id != benefit.plan_id:
            raise ValueError("the account key and benefit must name the same plan")
        opening = AccumulatorSnapshot(
            member_id=key.member_id, plan_id=key.plan_id, benefit_year=key.benefit_year,
            row_version=1,
            deductible_remaining_cents=(
                benefit.annual_deductible_cents
                if deductible_remaining_cents is None else deductible_remaining_cents
            ),
            oop_remaining_cents=(
                benefit.annual_out_of_pocket_cap_cents
                if oop_remaining_cents is None else oop_remaining_cents
            ),
        )
        if (
            opening.deductible_remaining_cents > benefit.annual_deductible_cents
            or opening.oop_remaining_cents > benefit.annual_out_of_pocket_cap_cents
        ):
            raise ValueError("the opening balances exceed the plan limits")
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute(
                """
                SELECT opening_json, benefit_json, current_json FROM accumulator_accounts
                WHERE member_id = ? AND plan_id = ? AND benefit_year = ?
                """,
                key.parameters(),
            ).fetchone()
            if previous is not None:
                if (
                    AccumulatorSnapshot.model_validate_json(previous["opening_json"]) != opening
                    or BenefitVariant.model_validate_json(previous["benefit_json"]) != benefit
                ):
                    raise LedgerConflict("an existing benefit year has different opening terms")
                return AccumulatorSnapshot.model_validate_json(previous["current_json"])
            connection.execute(
                "INSERT INTO accumulator_accounts VALUES (?, ?, ?, ?, ?, ?, 1)",
                (*key.parameters(), opening.model_dump_json(), benefit.model_dump_json(),
                 opening.model_dump_json()),
            )
            return opening

    def current(self, key: LedgerKey) -> AccumulatorSnapshot:
        with closing(self._connect()) as connection:
            account = self._account(connection, key)
            return AccumulatorSnapshot.model_validate_json(account["current_json"])

    def posted_adjudication(self, event_id: str) -> tuple[Adjudication, LedgerReceipt] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT event_json, receipt_json FROM accumulator_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
        if row is None:
            return None
        event = EVENT.validate_json(row["event_json"])
        receipt = LedgerReceipt.model_validate_json(row["receipt_json"])
        if not isinstance(event, Adjudication) or event.event_id != receipt.event_id:
            raise LedgerConflict("stored adjudication and receipt do not match")
        return event, receipt

    def find_receipt(self, event: LedgerEvent) -> LedgerReceipt | None:
        with closing(self._connect()) as connection:
            return self._existing_receipt(connection, event)

    @staticmethod
    def _existing_receipt(connection: Connection, event: LedgerEvent) -> LedgerReceipt | None:
        previous = connection.execute(
            "SELECT event_json, receipt_json FROM accumulator_events WHERE idempotency_key = ?",
            (event.idempotency_key,),
        ).fetchone()
        if previous is None:
            return None
        if EVENT.validate_json(previous["event_json"]) != event:
            raise LedgerConflict("idempotency key was used for a different event")
        return LedgerReceipt.model_validate_json(previous["receipt_json"])

    @staticmethod
    def _validate_event(
        connection: Connection, event: LedgerEvent, existing: Sequence[LedgerEvent]
    ) -> None:
        known_id = connection.execute(
            "SELECT 1 FROM accumulator_events WHERE event_id = ?", (event.event_id,)
        ).fetchone()
        if known_id is not None:
            raise LedgerConflict("event identity was already used")
        if isinstance(event, Adjudication):
            recorded = connection.execute(
                "SELECT 1 FROM accumulator_events WHERE claim_line_id = ?", (event.claim_line_id,)
            ).fetchone()
            if recorded is not None:
                raise LedgerConflict("claim line has a final receipt")
            return
        original = next(
            (item for item in existing if item.event_id == event.original_event_id), None
        )
        if not isinstance(original, Adjudication) or event.at < original.at:
            raise LedgerConflict("reversal must follow an adjudication in the same account")
        if any(
            isinstance(item, Reversal) and item.original_event_id == event.original_event_id
            for item in existing
        ):
            raise LedgerConflict("adjudication was already reversed")

    def post(self, event: LedgerEvent, *, expected_row_version: int) -> LedgerReceipt:
        key = event.ledger
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = self._existing_receipt(connection, event)
            if previous is not None:
                return previous

            account = self._account(connection, key)
            if account["row_version"] != expected_row_version:
                raise LedgerConflict("accumulator version changed")
            opening = AccumulatorSnapshot.model_validate_json(account["opening_json"])
            benefit = BenefitVariant.model_validate_json(account["benefit_json"])
            rows = connection.execute(
                """
                SELECT event_json FROM accumulator_events
                WHERE member_id = ? AND plan_id = ? AND benefit_year = ? ORDER BY row_version
                """,
                key.parameters(),
            )
            existing = [EVENT.validate_json(row[0]) for row in rows]
            self._validate_event(connection, event, existing)
            _, before = _calculate(opening, benefit, existing, expected_row_version)
            updated, after = _calculate(
                opening, benefit, [*existing, event], expected_row_version + 1
            )
            changed_lines = (
                line for line in sorted(before.keys() | after.keys())
                if before.get(line) != after.get(line)
            )
            changed = tuple(
                AllocationChange(claim_line_id=line, before=before.get(line), after=after.get(line))
                for line in changed_lines
            )
            receipt = LedgerReceipt(event_id=event.event_id, snapshot=updated, changes=changed)
            cursor = connection.execute(
                """
                UPDATE accumulator_accounts SET current_json = ?, row_version = ?
                WHERE member_id = ? AND plan_id = ? AND benefit_year = ? AND row_version = ?
                """,
                (updated.model_dump_json(), updated.row_version, *key.parameters(),
                 expected_row_version),
            )
            if cursor.rowcount != 1:
                raise LedgerConflict("accumulator version changed")
            connection.execute(
                "INSERT INTO accumulator_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event.event_id, event.idempotency_key, *key.parameters(), updated.row_version,
                 event.claim_line_id if isinstance(event, Adjudication) else None,
                 event.original_event_id if isinstance(event, Reversal) else None,
                 event.model_dump_json(), receipt.model_dump_json()),
            )
            return receipt
