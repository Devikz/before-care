"""Versioned local API message shapes and their OpenAPI representation."""

import json
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI

ERROR_CODES = {
    400: "invalid_request",
    401: "not_authenticated",
    403: "access_denied",
    404: "not_found",
    405: "method_not_allowed",
    409: "state_conflict",
    413: "request_too_large",
    415: "unsupported_media",
    422: "validation_failed",
    429: "rate_limited",
    500: "internal_error",
    503: "dependency_unavailable",
}
STRINGS = {"type": "array", "items": {"type": "string"}}
COMMON: dict[str, object] = {
    "request_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
    "schema_version": {"type": "integer", "const": 1},
    "provenance": STRINGS,
    "warnings": STRINGS,
}


def includes(path: str) -> bool:
    return path.startswith("/api/v1/") and path not in ("/api/v1/health", "/api/v1/openapi.json")


def encode(data: object, status: int, request_id: str) -> bytes:
    packet: dict[str, object] = {
        "request_id": request_id,
        "schema_version": 1,
        "warnings": [],
        "provenance": ["before_care_local"],
    }
    if status >= 400:
        detail = data.get("detail") if isinstance(data, Mapping) else None
        packet["error"] = {
            "code": ERROR_CODES.get(status, "request_failed"),
            "message": detail
            if isinstance(detail, str)
            else "The local request could not be completed.",
        }
    else:
        packet["data"] = data
    return json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()


def _contract(key: str, schema: dict[str, Any]) -> dict[str, object]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [*COMMON, key],
        "properties": {**COMMON, key: schema},
    }


def document(app: FastAPI) -> None:
    base = app.openapi
    complete = False

    def wrapped_openapi() -> dict[str, Any]:
        nonlocal complete
        output = base()
        if complete:
            return output
        error = _contract(
            "error",
            {
                "type": "object",
                "required": ["code", "message"],
                "properties": {"code": {"type": "string"}, "message": {"type": "string"}},
            },
        )
        output.setdefault("components", {}).setdefault("schemas", {})["LocalErrorEnvelope"] = error
        error_ref = {"$ref": "#/components/schemas/LocalErrorEnvelope"}
        for path, endpoints in output["paths"].items():
            if not includes(path):
                continue
            for operation in endpoints.values():
                responses = operation.get("responses", {})
                for status, response in responses.items():
                    media = response.get("content", {}).get("application/json")
                    if media is not None and status.isdecimal():
                        media["schema"] = (
                            _contract("data", media.get("schema", {}))
                            if int(status) < 400
                            else error_ref
                        )
                for status in (400, 401, 403, 404, 409, 413, 415, 429, 503):
                    responses.setdefault(
                        str(status),
                        {
                            "description": ERROR_CODES[status].replace("_", " ").capitalize(),
                            "content": {"application/json": {"schema": error_ref}},
                        },
                    )
        complete = True
        return output

    app.openapi = wrapped_openapi  # type: ignore[method-assign]
