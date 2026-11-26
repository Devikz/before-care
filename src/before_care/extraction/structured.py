"""Pass trusted structured fields through the same candidate evidence contract."""

import json
from collections.abc import Mapping
from typing import Any

from pydantic import AwareDatetime, TypeAdapter

from before_care.contracts import Contract
from before_care.episodes import DocumentIdentity, Episode
from before_care.evidence import (
    FactCandidate,
    FactContext,
    FactValue,
    StructuredReference,
    text_sha256,
)
from before_care.policy_contracts import Requirement

VALUE = TypeAdapter[FactValue](FactValue)


class StructuredSource(Contract):
    identity: DocumentIdentity
    patient_id: str
    episode_id: str
    recorded_at: AwareDatetime
    payload: dict[str, Any]


def canonical_hash(value: object) -> str:
    return text_sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False))


def resolve_pointer(value: object, pointer: str) -> object:
    if not pointer.startswith("/"):
        raise ValueError("structured observation pointer must name a field")
    for part in pointer[1:].split("/"):
        field = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and field in value:
            value = value[field]
        elif (
            isinstance(value, list)
            and field.isascii()
            and field.isdecimal()
            and int(field) < len(value)
        ):
            value = value[int(field)]
        else:
            raise ValueError("structured observation field is missing")
    return value


def extract_structured(
    episode: Episode,
    rule: Requirement,
    source: StructuredSource,
    fields: Mapping[str, str],
) -> tuple[FactCandidate, ...]:
    if (
        source.identity not in episode.structured_sources
        or (source.episode_id, source.patient_id) != (episode.episode_id, episode.patient_id)
        or source.recorded_at > episode.index_time
        or source.identity.sha256 != canonical_hash(source.payload)
    ):
        return ()
    candidates = []
    for key in rule.fact_keys:
        if (pointer := fields.get(key)) is None:
            continue
        try:
            value = resolve_pointer(source.payload, pointer)
            candidate = FactCandidate(
                fact_key=key,
                value=VALUE.validate_python(value),
                provenance=StructuredReference(
                    kind="structured",
                    resource=source.identity,
                    field_pointer=pointer,
                    field_value_sha256=canonical_hash(value),
                ),
                effective_date=None,
                context=FactContext(subject_scope="patient", event_status="observed"),
                negated=False,
                hedged=False,
            )
        except ValueError:
            continue
        candidates.append(candidate)
    return tuple(candidates)
