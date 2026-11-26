"""Shared types for JSON contracts exchanged across the simulation."""

from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

type Identifier = Annotated[
    str, Field(strict=True, min_length=3, max_length=80, pattern=r"^[A-Z][A-Z0-9_.:-]+$")
]
type ReleaseVersion = Annotated[
    str, Field(strict=True, max_length=32, pattern=r"^[0-9]+(?:\.[0-9]+){1,2}$")
]
type Sha256 = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]
type FactKey = Annotated[str, Field(strict=True, max_length=80, pattern=r"^[a-z][a-z0-9_]+$")]
type Cents = Annotated[int, Field(strict=True, ge=0, le=9_007_199_254_740_991)]
type BasisPoints = Annotated[int, Field(strict=True, ge=0, le=10_000)]
type PositiveVersion = Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]
type Jurisdiction = Annotated[
    str, Field(strict=True, pattern=r"^US-[A-Z]{2}-J[A-Z0-9]{1,4}$")
]


def require_synthetic(value: object) -> Literal[True]:
    if value is not True:
        raise ValueError("an explicit synthetic data flag is required")
    return True


type Synthetic = Annotated[Literal[True], BeforeValidator(require_synthetic)]


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, validate_default=True, allow_inf_nan=False
    )


class EffectiveInterval(Contract):
    effective_from: date
    effective_to_exclusive: date | None = None

    @model_validator(mode="after")
    def check_order(self) -> "EffectiveInterval":
        if (
            self.effective_to_exclusive is not None
            and self.effective_to_exclusive <= self.effective_from
        ):
            raise ValueError("effective end must be later than start")
        return self

    def includes(self, day: date) -> bool:
        return self.effective_from <= day and (
            self.effective_to_exclusive is None or day < self.effective_to_exclusive
        )


class Site(StrEnum):
    HOSPITAL_OUTPATIENT = "hospital_outpatient"
    AMBULATORY_SURGERY_CENTER = "ambulatory_surgery_center"
    OFFICE = "office"


class Laterality(StrEnum):
    LEFT = "left"
    RIGHT = "right"
    BILATERAL = "bilateral"
    MIDLINE = "midline"


class ProcedurePhase(StrEnum):
    DIAGNOSTIC_INITIAL = "diagnostic_initial"
    DIAGNOSTIC_CONFIRMATORY = "diagnostic_confirmatory"
    ABLATION_INITIAL = "ablation_initial"
    ABLATION_REPEAT = "ablation_repeat"
    OTHER = "other"


class Urgency(StrEnum):
    ROUTINE = "routine"
    EXPEDITED = "expedited"
    URGENT = "urgent"
