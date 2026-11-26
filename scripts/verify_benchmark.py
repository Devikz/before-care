"""Verify split isolation and the sealed benchmark without printing case content."""

import argparse
import json
import sys
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from before_care.evidence import FactValue
from before_care.policy_contracts import RequirementStatus

ROOT = Path(__file__).resolve().parents[1] / "evaluation"
MANIFEST = ROOT / "split-manifest.json"
IDENTITIES = ("patient_ids", "case_ids", "document_ids", "note_hashes", "note_families",
              "periods", "regimes")
VALUE: TypeAdapter[FactValue] = TypeAdapter(FactValue)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def read_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def verify_split(name: str, base: Path, spec: dict[str, Any]) -> dict[str, set[str]]:
    for filename, expected in spec["sha256"].items():
        require(pure_name(filename), f"{name}: invalid manifest file name")
        require(digest(base / filename) == expected, f"{name}: digest mismatch for {filename}")
    cases = read_rows(base / "inputs.jsonl")
    labels = read_rows(base / "labels.jsonl")
    require(len(cases) == spec["case_count"], f"{name}: case count differs from manifest")
    require(len(labels) == spec["label_count"], f"{name}: label count differs from manifest")

    identities: dict[str, set[str]] = {key: set() for key in IDENTITIES}
    documents: dict[tuple[str, str], dict[str, Any]] = {}
    targets: set[tuple[str, str]] = set()
    for case in cases:
        case_id = case["case_id"]
        require(case["synthetic"] is True and case["split"] == name, f"{case_id}: split or source")
        require(case_id not in identities["case_ids"], f"{case_id}: duplicate case")
        patient_id = case["patient_id"]
        require(patient_id not in identities["patient_ids"], f"{case_id}: duplicate patient")
        identities["case_ids"].add(case_id)
        identities["patient_ids"].add(patient_id)
        cutoff = datetime.fromisoformat(case["index_time"])
        intended = date.fromisoformat(case["intended_date"])
        version = "2025.1" if intended < date(2026, 4, 9) else "2026.1"
        require(case["policy_version"] == version, f"{case_id}: wrong intended-date policy version")
        require(cutoff.tzinfo is not None and cutoff.date() <= intended, f"{case_id}: case cutoff")
        require(case["period"] == cutoff.date().isoformat()[:7], f"{case_id}: incorrect period")
        identities["note_families"].add(case["note_family"])
        identities["periods"].add(case["period"])
        identities["regimes"].add(case["regime"])

        targets.update((case_id, key) for key in case["target_requirements"])
        for doc in case["documents"]:
            doc_id, doc_hash = doc["document_id"], doc["sha256"]
            require(doc_id not in identities["document_ids"], f"{case_id}: duplicate document")
            require(doc_hash not in identities["note_hashes"], f"{case_id}: duplicate note text")
            require(digest_text(doc["text"]) == doc_hash, f"{doc_id}: note hash mismatch")
            require(datetime.fromisoformat(doc["recorded_at"]) <= cutoff, f"{doc_id}: future note")
            identities["document_ids"].add(doc_id)
            identities["note_hashes"].add(doc_hash)
            documents[(case_id, doc_id)] = doc

    actual: set[tuple[str, str]] = set()
    statuses: set[RequirementStatus] = set()
    for label in labels:
        case_id, requirement_id = label["case_id"], label["requirement_id"]
        target = (case_id, requirement_id)
        require(target not in actual, f"{case_id}: duplicate requirement label")
        actual.add(target)
        statuses.add(RequirementStatus(label["status"]))
        for fact in label["facts"]:
            VALUE.validate_python(fact["value"])
            source = fact["source"]
            doc = documents[(case_id, source["document_id"])]
            start, end = source["char_start"], source["char_end"]
            require(
                source["version"] == doc["version"] and source["sha256"] == doc["sha256"]
                and 0 <= start < end <= len(doc["text"])
                and doc["text"][start:end] == source["quote"],
                f"{case_id}: invalid gold evidence provenance",
            )
    require(actual == targets, f"{name}: targets differ from annotated case requirements")
    require(statuses == set(RequirementStatus), f"{name}: coverage of six statuses is incomplete")
    print(f"{name}: {len(cases)} cases and {len(labels)} labeled targets verified.")
    return identities


def pure_name(name: str) -> bool:
    return bool(name) and Path(name).name == name and name not in {".", ".."}


def digest_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sealed", action="store_true", help="verify the ignored private holdout")
    args = parser.parse_args()
    try:
        manifest = json.loads(MANIFEST.read_text())
        require(manifest["schema_version"] == 1, "unsupported split manifest version")
        for file, expected in manifest["protocol_sha256"].items():
            require(pure_name(file), "invalid protocol manifest file name")
            require(digest(ROOT / file) == expected, f"protocol digest mismatch for {file}")
        seen: dict[str, set[str]] = {key: set() for key in IDENTITIES}
        paths = {"development": ROOT / "development", "validation": ROOT / "validation"}
        if args.sealed:
            paths["final_test"] = ROOT / "heldout/sealed"
        for split, base in paths.items():
            identities = verify_split(split, base, manifest["splits"][split])
            for identity, values in identities.items():
                require(not seen[identity].intersection(values), f"split overlap in {identity}")
                seen[identity].update(values)
        if args.sealed:
            print("All splits are disjoint by patient, case, document, text, family and time.")
        else:
            print("Development and validation are disjoint. Private holdout was not opened.")
    except (KeyError, ValueError, OSError) as error:
        print(f"Benchmark verification failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
