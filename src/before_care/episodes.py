"""Synthetic service requests, coverage records and as-of episode ownership."""

from datetime import date
from typing import Annotated

from pydantic import AwareDatetime, Field, model_validator

from before_care.contracts import (
    Contract,
    EffectiveInterval,
    Identifier,
    Jurisdiction,
    Laterality,
    PositiveVersion,
    ProcedurePhase,
    Sha256,
    Site,
    Synthetic,
    Urgency,
)

type Level = Annotated[str, Field(strict=True, pattern=r"^[CTLS][0-9]{1,2}-[CTLS][0-9]{1,2}$")]
type Units = Annotated[int, Field(strict=True, ge=1, le=100)]


class DocumentIdentity(Contract):
    document_id: Identifier
    version: PositiveVersion
    sha256: Sha256


class ServiceRequest(Contract):
    request_id: Identifier
    ordered_at: AwareDatetime
    intended_date: date | None
    service_id: Identifier
    procedure_phase: ProcedurePhase | None
    site: Site | None
    jurisdiction: Jurisdiction | None
    laterality: Laterality | None
    levels: Annotated[tuple[Level, ...], Field(max_length=12)] | None
    clinician_urgency: Urgency
    rendering_provider_id: Identifier | None = None
    units: Units | None = None

    @model_validator(mode="after")
    def check_levels(self) -> "ServiceRequest":
        if self.levels is not None and len(set(self.levels)) != len(self.levels):
            raise ValueError("levels must be unique")
        return self


class CoverageRecord(EffectiveInterval):
    synthetic: Synthetic
    coverage_id: Identifier
    patient_id: Identifier
    payer_id: Identifier
    plan_id: Identifier
    jurisdiction: Jurisdiction


class Episode(Contract):
    synthetic: Synthetic
    episode_id: Identifier
    patient_id: Identifier
    index_time: AwareDatetime
    request: ServiceRequest
    coverage_id: Identifier | None = None
    documents: Annotated[tuple[DocumentIdentity, ...], Field(max_length=250)] = ()
    structured_sources: Annotated[tuple[DocumentIdentity, ...], Field(max_length=250)] = ()

    @model_validator(mode="after")
    def check_snapshot(self) -> "Episode":
        if self.request.ordered_at > self.index_time:
            raise ValueError("order is from after the episode snapshot")
        for sources in (self.documents, self.structured_sources):
            identifiers = {source.document_id for source in sources}
            if len(identifiers) != len(sources):
                raise ValueError("only one visible version per document is allowed in a snapshot")
        return self
