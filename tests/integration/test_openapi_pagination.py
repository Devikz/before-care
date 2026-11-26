"""Positive OpenAPI conformance for the authenticated, read-only queue."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, seed, settings

from before_care.api.app import PREFIX, create_app
from before_care.api.local import initialize

schemathesis = pytest.importorskip("schemathesis", reason="install the release verification group")
ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://127.0.0.1:4310"
QUEUE = PREFIX + "/cases"
SCHEMA = schemathesis.openapi.from_dict(
    json.loads((ROOT / "data/schemas/local-api.openapi.json").read_bytes())
)


def test_schema_generated_queue_pagination(tmp_path: Path) -> None:
    workspace = tmp_path / "generated-contract"
    credentials = json.loads(initialize(workspace).read_text())
    app = create_app(workspace / "workspace.sqlite")

    with TestClient(app, base_url=ORIGIN) as client:
        signed_in = client.post(
            PREFIX + "/auth/login",
            headers={"Origin": ORIGIN},
            json={"login": "specialist", "password": credentials["specialist"]["password"]},
        )
        assert signed_in.status_code == 200
        full = client.get(QUEUE, params={"limit": 50}).json()["data"]
        assert len(full) >= 4
        examples = []

        @seed(20261124)
        @settings(max_examples=60, deadline=None, database=None)
        @given(SCHEMA[QUEUE]["GET"].as_strategy(
            generation_mode=schemathesis.GenerationMode.POSITIVE
        ))
        def verify(case):
            query = case.query or {}
            limit, offset = int(query.get("limit", 25)), int(query.get("offset", 0))
            assert set(query) <= {"limit", "offset"}
            assert 1 <= limit <= 50 and 0 <= offset <= 5000
            response = client.get(QUEUE, params=query)
            assert response.status_code == 200
            case.validate_response(
                response, checks=(schemathesis.checks.response_schema_conformance,)
            )
            assert response.json()["data"] == full[offset : offset + limit]
            assert response.headers["cache-control"] == "no-store"
            examples.append((limit, offset))

        verify()
        assert len(examples) == 60 and len(set(examples)) >= 15
