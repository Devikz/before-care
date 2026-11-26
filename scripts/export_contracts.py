"""Export the public JSON shape of the simulation contracts from Pydantic."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pydantic import BaseModel
from pydantic.json_schema import JsonSchemaMode, models_json_schema

from before_care.analytics.atlas import PublicAggregate
from before_care.episodes import CoverageRecord, Episode
from before_care.evidence import AtomicFact, ExtractionBatch, SourceDocument
from before_care.finance_contracts import (
    AccumulatorSnapshot,
    BenefitCatalog,
    ClaimAllocation,
    FinanceAssumptionSet,
)
from before_care.policy_contracts import PolicyBundle

SCHEMA = Path(__file__).resolve().parents[1] / "data/schemas/contracts.schema.json"
CONTRACTS: tuple[type[BaseModel], ...] = (
    Episode,
    CoverageRecord,
    SourceDocument,
    ExtractionBatch,
    AtomicFact,
    PolicyBundle,
    BenefitCatalog,
    AccumulatorSnapshot,
    FinanceAssumptionSet,
    ClaimAllocation,
    PublicAggregate,
)


def schema_text() -> str:
    mode: JsonSchemaMode = "validation"
    refs, schema = models_json_schema(
        [(model, mode) for model in CONTRACTS],
        title="BeforeCareContracts",
    )
    schema.update(
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {model.__name__: refs[model, mode] for model in CONTRACTS},
            "additionalProperties": False,
            "description": "Validate individual Before Care contracts by their named reference.",
        },
    )
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    generated = schema_text()
    if args.check:
        if not SCHEMA.is_file() or SCHEMA.read_text(encoding="utf-8") != generated:
            parser.exit(1, "Contract schema is stale. Run make contracts.\n")
    else:
        SCHEMA.write_text(generated, encoding="utf-8")
    print(f"JSON Schema verified for {len(CONTRACTS)} contracts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
