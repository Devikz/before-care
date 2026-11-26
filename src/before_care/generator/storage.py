"""Persist a reproducible synthetic run with separated SQLite and Parquet tables."""

import json
import sqlite3
from collections import Counter
from collections.abc import Sequence
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import duckdb

from before_care.generator.cohort import (
    GENERATOR_VERSION,
    GeneratedCase,
    canonical_line,
    generate,
    latent_row,
    load_background,
)
from before_care.generator.fhir import create_bundle, validate_fixture

FEATURE_TABLES = ("patients", "coverage", "episodes", "documents")
LABEL_TABLES = ("facts", "requirement_status")
SIMULATED_TABLES = ("latent", "operations")
ALL_TABLES = (*FEATURE_TABLES, *LABEL_TABLES, *SIMULATED_TABLES)

INSERT_ROWS = {
    "patients": "INSERT INTO patients VALUES (?, ?)",
    "coverage": "INSERT INTO coverage VALUES (?, ?, ?)",
    "episodes": "INSERT INTO episodes VALUES (?, ?, ?, ?)",
    "documents": "INSERT INTO documents VALUES (?, ?, ?)",
    "facts": "INSERT INTO facts VALUES (?, ?, ?)",
    "requirement_status": "INSERT INTO requirement_status VALUES (?, ?, ?)",
    "latent": "INSERT INTO latent VALUES (?, ?, ?)",
    "operations": "INSERT INTO operations VALUES (?, ?, ?)",
}

SCHEMA = """
CREATE TABLE patients (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE coverage (
    id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id), payload TEXT NOT NULL
);
CREATE TABLE episodes (
    id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id),
    coverage_id TEXT NOT NULL REFERENCES coverage(id), payload TEXT NOT NULL
);
CREATE TABLE documents (
    id TEXT PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES episodes(id), payload TEXT NOT NULL
);
CREATE TABLE facts (
    id TEXT PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES episodes(id), payload TEXT NOT NULL
);
CREATE TABLE requirement_status (
    id TEXT PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES episodes(id), payload TEXT NOT NULL
);
CREATE TABLE latent (
    id TEXT PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES episodes(id), payload TEXT NOT NULL
);
CREATE TABLE operations (
    id TEXT PRIMARY KEY, episode_id TEXT NOT NULL REFERENCES episodes(id), payload TEXT NOT NULL
);
"""


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _category(table: str) -> str:
    if table in FEATURE_TABLES:
        return "features"
    if table in LABEL_TABLES:
        return "labels"
    return "simulation"


def _table_rows(cases: Sequence[GeneratedCase]) -> dict[str, list[dict[str, Any]]]:
    tables: dict[str, list[dict[str, Any]]] = {table: [] for table in ALL_TABLES}
    for case in cases:
        episode = case.episode
        case_id = episode.episode_id
        snapshot = set(episode.documents)
        tables["patients"].append(case.patient)
        tables["coverage"].append(case.coverage.model_dump(mode="json"))
        tables["episodes"].append(
            {
                **episode.model_dump(mode="json"),
                "split": case.split,
                "template_family": case.template_family,
                "policy_version": case.policy_version,
            }
        )
        for doc in case.documents:
            if doc.identity in snapshot:
                tables["documents"].append(
                    {
                        **doc.model_dump(mode="json"),
                        "document_id": doc.identity.document_id,
                    }
                )
        tables["facts"].extend(fact.model_dump(mode="json") for fact in case.facts)
        tables["requirement_status"].extend(
            {
                "episode_id": case_id,
                "requirement_id": key,
                "status": value,
                "reference": "generator_truth_by_construction",
            }
            for key, value in sorted(case.statuses.items())
        )
        tables["latent"].append(latent_row(case))
        tables["operations"].append(case.operations)
    return tables


def _write_jsonl(path: Path, rows: Sequence[object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for line in rows:
            stream.write(canonical_line(line) + "\n")


def _sqlite_payload(table: str, row: dict[str, Any]) -> tuple[object, ...]:
    keys: tuple[object, ...]
    if table == "patients":
        keys = (row["patient_id"],)
    elif table == "coverage":
        keys = (row["coverage_id"], row["patient_id"])
    elif table == "episodes":
        keys = (row["episode_id"], row["patient_id"], row["coverage_id"])
    elif table == "requirement_status":
        keys = (f"{row['episode_id']}:{row['requirement_id']}", row["episode_id"])
    else:
        record_key = {"documents": "document_id", "facts": "fact_id"}.get(table, "episode_id")
        keys = (row[record_key], row["episode_id"])
    return (*keys, canonical_line(row))


def _write_tables(destination: Path, tables: dict[str, list[dict[str, Any]]]) -> None:
    with (
        closing(sqlite3.connect(destination / "cohort.sqlite")) as operational,
        duckdb.connect(str(destination / "analytics.duckdb")) as analytical,
    ):
        operational.execute("PRAGMA foreign_keys = ON")
        operational.executescript(SCHEMA)
        for table, rows in tables.items():
            category = _category(table)
            source = destination / category / f"{table}.jsonl"
            _write_jsonl(source, rows)
            if not rows:
                continue
            records = [_sqlite_payload(table, row) for row in rows]
            operational.executemany(INSERT_ROWS[table], records)
            relation = analytical.read_json(str(source), format="newline_delimited")
            relation.create(table)
            relation.write_parquet(str(source.with_suffix(".parquet")), compression="zstd")
            completed = relation.count("*").fetchall()
            if completed != [(len(rows),)]:
                raise ValueError("analytics counts differ from the generated rows")
        errors = operational.execute("PRAGMA foreign_key_check").fetchall()
        if errors:
            raise ValueError("synthetic SQLite rows have unresolved references")
        operational.commit()


def write_cohort(output: Path, count: int, seed: int, background: Path | None = None) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    background_digest = _digest(background) if background is not None else None
    key_data = {
        "version": GENERATOR_VERSION,
        "seed": seed,
        "count": count,
        "background_sha256": background_digest,
    }
    config_hash = sha256(canonical_line(key_data).encode()).hexdigest()
    target = output / f"run-{config_hash[:16]}"
    if target.exists():
        verify_run(target)
        return target / "manifest.json"

    cases = generate(count, seed, pool=load_background(background))
    with TemporaryDirectory(prefix=".cohort-", dir=output) as pending:
        stage = Path(pending)
        tables = _table_rows(cases)
        _write_tables(stage, tables)
        valid = []
        quarantine = []
        for case in cases:
            bundle = create_bundle(case)
            try:
                validate_fixture(bundle)
            except (KeyError, ValueError) as error:
                quarantine.append({"case_id": case.episode.episode_id, "reason": str(error)})
            else:
                valid.append(bundle)
        _write_jsonl(stage / "fhir" / "bundles.jsonl", valid)
        _write_jsonl(stage / "fhir" / "quarantine.jsonl", quarantine)
        late = [
            doc.model_dump(mode="json")
            for case in cases
            for doc in case.documents
            if doc.recorded_at > case.episode.index_time
        ]
        _write_jsonl(stage / "retained" / "late_documents.jsonl", late)
        manifest = {
            **key_data,
            "schema_version": 1,
            "synthetic": True,
            "config_sha256": config_hash,
            "counts": {name: len(rows) for name, rows in tables.items()},
            "splits": dict(Counter(case.split for case in cases)),
            "fhir_valid_fixtures": len(valid),
            "fhir_quarantined": len(quarantine),
            "late_documents_excluded_from_features": len(late),
            "files": {
                path.relative_to(stage).as_posix(): _digest(path)
                for path in sorted(stage.rglob("*"))
                if path.is_file()
            },
        }
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        try:
            stage.rename(target)
        except OSError:
            if not target.exists():
                raise
            verify_run(target)
    return target / "manifest.json"


def verify_run(directory: Path) -> dict[str, Any]:
    manifest_path = directory / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("synthetic run manifest must be a regular file")
    manifest: dict[str, Any] = json.loads(manifest_path.read_text())
    files = manifest["files"]
    observed = {
        path.relative_to(directory).as_posix()
        for path in directory.rglob("*")
        if (path.is_file() or path.is_symlink()) and path != manifest_path
    }
    if observed != set(files):
        raise ValueError("synthetic run inventory differs from its manifest")
    for filename, checksum in files.items():
        path = directory / filename
        if path.is_symlink() or _digest(path) != checksum:
            raise ValueError("synthetic run failed its asset hash")
    return manifest
