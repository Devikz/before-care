import json
import sqlite3
from contextlib import closing
from pathlib import Path

import duckdb
import pytest

from before_care.generator.storage import FEATURE_TABLES, verify_run, write_cohort


def test_cohort_rebuild_matches_canonical_rows_and_parquet(tmp_path: Path) -> None:
    first = write_cohort(tmp_path / "one", 30, 20261124).parent
    second = write_cohort(tmp_path / "two", 30, 20261124).parent
    a, b = verify_run(first), verify_run(second)
    assert a["config_sha256"] == b["config_sha256"]
    for name, digest in a["files"].items():
        if name.endswith((".jsonl", ".parquet")):
            assert digest == b["files"][name]
    assert a["splits"] == {
        "simulation_development": 18,
        "simulation_stress": 6,
        "simulation_validation": 6,
    }
    assert a["fhir_valid_fixtures"] == 30 and a["fhir_quarantined"] == 0
    assert sorted(path.stem for path in (first / "features").glob("*.jsonl")) == sorted(
        FEATURE_TABLES
    )
    assert a["late_documents_excluded_from_features"] > 0
    ids = [
        json.loads(line)["document_id"]
        for line in (first / "features/documents.jsonl").read_text().splitlines()
    ]
    late_ids = [
        json.loads(line)["identity"]["document_id"]
        for line in (first / "retained/late_documents.jsonl").read_text().splitlines()
    ]
    assert set(ids).isdisjoint(late_ids)
    with (
        closing(sqlite3.connect(first / "cohort.sqlite")) as sqlite,
        duckdb.connect(str(first / "analytics.duckdb"), read_only=True) as analytical,
    ):
        assert sqlite.execute("PRAGMA foreign_key_check").fetchall() == []
        for table, expected in a["counts"].items():
            assert sqlite.execute(f"SELECT count(*) FROM {table}").fetchone() == (expected,)
            assert analytical.execute(f"SELECT count(*) FROM {table}").fetchall() == [(expected,)]
    assert write_cohort(first.parent, 30, 20261124) == first / "manifest.json"
    (first / "features/patients.jsonl").write_text("changed")
    with pytest.raises(ValueError, match="asset hash"):
        verify_run(first)
