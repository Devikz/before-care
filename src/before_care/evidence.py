"""Evidence contracts. Untrusted extraction is separate from verification and review."""

from datetime import date
from enum import StrEnum
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StrictBool, model_validator

from before_care.contracts import Contract, FactKey, Identifier, Laterality, Sha256, Site, Synthetic
from before_care.episodes import DocumentIdentity, Episode, Level

type TextBody = Annotated[str, Field(strict=True, min_length=1, max_length=500_000)]
type Quote = Annotated[str, Field(strict=True, min_length=1, max_length=4096)]
type Index = Annotated[int, Field(strict=True, ge=0, le=500_000)]
type FactInteger = Annotated[int, Field(strict=True, ge=-1_000_000_000, le=1_000_000_000)]
type FactUnit = Literal[
    "basis_points", "days", "calendar_months", "levels", "score_tenths", "units", "celsius_tenths",
]
type EvidenceValueText = Annotated[str, Field(strict=True, min_length=1, max_length=256)]


def text_sha256(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def normalize_document(text: str) -> tuple[str, tuple[int, ...]]:
    """Normalize line endings and map canonical boundaries back to original code points."""
    output: list[str] = []
    boundaries = [0]
    cursor = 0
    while cursor < len(text):
        char = text[cursor]
        cursor += 1
        if char == "\r":
            if text[cursor:cursor + 1] == "\n":
                cursor += 1
            char = "\n"
        output.append(char)
        boundaries.append(cursor)
    return "".join(output), tuple(boundaries)


class SourceDocument(Contract):
    synthetic: Synthetic
    identity: DocumentIdentity
    original_sha256: Sha256
    patient_id: Identifier
    episode_id: Identifier
    authored_at: AwareDatetime
    recorded_at: AwareDatetime
    author_role: Literal["clinician", "specialist", "facility", "patient"]
    normalization: Literal["line_endings_v1"] = "line_endings_v1"
    original_text: TextBody

    @model_validator(mode="after")
    def check_source(self) -> "SourceDocument":
        if self.authored_at > self.recorded_at:
            raise ValueError("recorded_at precedes authored_at")
        if text_sha256(self.original_text) != self.original_sha256:
            raise ValueError("original document hash does not match")
        if text_sha256(self.canonical_text) != self.identity.sha256:
            raise ValueError("normalized document hash does not match")
        return self

    @property
    def canonical_text(self) -> str:
        return self.original_text.replace("\r\n", "\n").replace("\r", "\n")


class TextReference(Contract):
    kind: Literal["text"]
    document: DocumentIdentity
    char_start: Index
    char_end: Index
    quote: Quote
    quote_sha256: Sha256

    @model_validator(mode="after")
    def check_span(self) -> "TextReference":
        if self.char_end - self.char_start != len(self.quote):
            raise ValueError("span length must equal quote length in Unicode code points")
        if text_sha256(self.quote) != self.quote_sha256:
            raise ValueError("quote hash does not match the text")
        return self

    def matches(self, document: SourceDocument, episode: Episode) -> bool:
        return (
            self.document == document.identity
            and document.identity in episode.documents
            and document.patient_id == episode.patient_id
            and document.episode_id == episode.episode_id
            and document.recorded_at <= episode.index_time
            and document.canonical_text[self.char_start:self.char_end] == self.quote
        )


class StructuredReference(Contract):
    kind: Literal["structured"]
    resource: DocumentIdentity
    field_pointer: Annotated[
        str, Field(strict=True, max_length=400, pattern=r"^(?:/(?:[^/~]|~[01])*)+$")
    ]
    field_value_sha256: Sha256


type Provenance = Annotated[TextReference | StructuredReference, Field(discriminator="kind")]


class BooleanValue(Contract):
    kind: Literal["boolean"]
    value: StrictBool


class IntegerValue(Contract):
    kind: Literal["integer"]
    value: FactInteger
    unit: FactUnit

    @model_validator(mode="after")
    def check_percent(self) -> "IntegerValue":
        if self.unit == "basis_points" and not 0 <= self.value <= 10_000:
            raise ValueError("percentage is outside 0 to 100 percent")
        return self


class RangeValue(Contract):
    kind: Literal["range"]
    lower: FactInteger
    upper: FactInteger
    unit: FactUnit

    @model_validator(mode="after")
    def check_range(self) -> "RangeValue":
        if self.lower > self.upper:
            raise ValueError("range lower bound follows upper bound")
        if self.unit == "basis_points" and not 0 <= self.lower <= self.upper <= 10_000:
            raise ValueError("percentage range is outside 0 to 100 percent")
        return self


class DateValue(Contract):
    kind: Literal["date"]
    value: date


class TextValue(Contract):
    kind: Literal["text"]
    value: EvidenceValueText


type FactValue = Annotated[
    BooleanValue | IntegerValue | RangeValue | DateValue | TextValue,
    Field(discriminator="kind"),
]
type PredicateValue = Annotated[
    BooleanValue | IntegerValue | DateValue | TextValue,
    Field(discriminator="kind"),
]


class FactContext(Contract):
    subject_scope: Literal["patient", "relative", "other", "unknown"]
    event_status: Literal["observed", "completed", "planned", "hypothetical", "unknown"]
    event_id: Identifier | None = None
    service_id: Identifier | None = None
    site: Site | None = None
    laterality: Laterality | None = None
    levels: Annotated[tuple[Level, ...], Field(max_length=12)] | None = None


class FactCandidate(Contract):
    fact_key: FactKey
    value: FactValue
    effective_date: date | None
    provenance: Provenance
    context: FactContext
    negated: StrictBool
    hedged: StrictBool


class ExtractionBatch(Contract):
    episode_id: Identifier
    requirement_id: Identifier
    facts: Annotated[tuple[FactCandidate, ...], Field(max_length=100)] = ()
    abstain_reason: Literal["no_evidence", "uncertain", "budget", "unavailable"] | None = None

    @model_validator(mode="after")
    def check_result(self) -> "ExtractionBatch":
        if bool(self.facts) == bool(self.abstain_reason):
            raise ValueError("return facts or one abstention reason")
        return self


class VerificationVerdict(StrEnum):
    SUPPORTED = "supported"
    AMBIGUOUS = "ambiguous"
    CONTRADICTED = "contradicted"
    UNVERIFIED = "unverified"


class EvidenceVerification(Contract):
    verdict: VerificationVerdict
    reason: FactKey
    verifier_version: Identifier
    verified_at: AwareDatetime


class EvidenceAcknowledgement(Contract):
    actor_id: Identifier
    acknowledged_at: AwareDatetime


class ExtractionTrace(Contract):
    extractor_id: Identifier
    extractor_version: Identifier
    prompt_version: Identifier | None
    model_sha256: Sha256 | None


class AtomicFact(Contract):
    fact_id: Identifier
    episode_id: Identifier
    candidate: FactCandidate
    extraction: ExtractionTrace
    verification: EvidenceVerification
    acknowledgement: EvidenceAcknowledgement | None = None

    @model_validator(mode="after")
    def check_review(self) -> "AtomicFact":
        if self.acknowledgement:
            if self.verification.verdict != VerificationVerdict.SUPPORTED:
                raise ValueError("only supported facts can be acknowledged as evidence")
            if self.acknowledgement.acknowledged_at < self.verification.verified_at:
                raise ValueError("acknowledgement precedes verification")
        return self
