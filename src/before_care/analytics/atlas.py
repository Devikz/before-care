"""Validate and render source-labeled public aggregate data."""

from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, HttpUrl, model_validator

from before_care.contracts import BasisPoints, Contract, FactKey, Identifier, Sha256

DATA = Path(__file__).resolve().parents[3] / "data/public_metrics/cms-opd-fy2024.json"
DATASETS = {
    "cms-opd": DATA,
    "ma-part-c": DATA.with_name("kff-ma-part-c-cy2024.json"),
    "payer-posted": DATA.with_name("kff-payer-posted-cy2025.json"),
    "marketplace-claims": DATA.with_name("kff-marketplace-claims-cy2024.json"),
}
type Count = Annotated[int, Field(strict=True, ge=0, le=9_007_199_254_740_991)]
type Precision = Literal[0, 1, 2]


class Definition(Contract):
    numerator: str
    denominator: str | None
    population: str
    unit_of_analysis: str | None = None
    partial_denial_handling: str | None = None
    appeal_definition: str | None = None


class CountMetric(Contract):
    metric_id: FactKey
    label: str
    kind: Literal["count"]
    count: Count
    definition: Definition
    approximate: bool = False


class RateMetric(Contract):
    metric_id: FactKey
    label: str
    kind: Literal["rate"]
    rate_bps: BasisPoints
    precision: Precision
    numerator_count: Count | None
    denominator_count: Count | None
    count_limitation: str | None = None
    definition: Definition

    @model_validator(mode="after")
    def check_rate(self) -> Self:
        numerator, denominator = self.numerator_count, self.denominator_count
        if (numerator is None) != (denominator is None):
            raise ValueError("a known rate fraction requires both underlying counts")
        if self.rate_bps % 10 ** (2 - self.precision):
            raise ValueError("rate does not match its reported precision")
        if numerator is None or denominator is None:
            if not self.count_limitation:
                raise ValueError("percent-only data requires a count limitation")
            return self
        if denominator <= 0 or numerator > denominator:
            raise ValueError("rate numerator exceeds its denominator or denominator equals zero")
        rounding = Decimal(1).scaleb(-self.precision)
        reported = (Decimal(numerator) * 100 / denominator).quantize(rounding, ROUND_HALF_UP)
        if reported != Decimal(self.rate_bps) / 100:
            raise ValueError("rate does not reconcile to the underlying counts")
        return self


type Metric = Annotated[CountMetric | RateMetric, Field(discriminator="kind")]


class PublicAggregate(Contract):
    schema_version: Literal[1]
    dataset_kind: Literal["public_aggregate"]
    source_id: Identifier
    publisher: str
    title: str
    source_url: HttpUrl
    source_pdf_sha256: Sha256 | None = None
    retrieved_at: AwareDatetime
    market: str
    population: str
    period: str
    geography: str
    scope_note: str
    redistribution: Literal["aggregate_citation", "local_pending_review"] = "aggregate_citation"
    metrics: Annotated[tuple[Metric, ...], Field(min_length=1, max_length=200)]

    @model_validator(mode="after")
    def check_metrics(self) -> Self:
        if len({metric.metric_id for metric in self.metrics}) != len(self.metrics):
            raise ValueError("atlas metric identifiers must be unique")
        return self


def load_public_aggregate(path: Path = DATA) -> PublicAggregate:
    return PublicAggregate.model_validate_json(path.read_bytes())


def render_public_aggregate(data: PublicAggregate) -> str:
    lines = [
        "Public statistics",
        f"{data.publisher} · {data.market} · {data.period} · {data.geography}",
        data.population,
        "",
    ]
    for metric in data.metrics:
        if isinstance(metric, CountMetric):
            value = f"{'≈' if metric.approximate else ''}{metric.count:,}"
        else:
            value = f"{Decimal(metric.rate_bps) / 100:.{metric.precision}f}%"
            if metric.numerator_count is not None and metric.denominator_count is not None:
                value += f" ({metric.numerator_count:,} / {metric.denominator_count:,})"
        lines.extend((f"{metric.label}  {value}", f"  {metric.definition.numerator}"))
        if metric.definition.denominator:
            lines.append(f"  Denominator — {metric.definition.denominator}")
        if metric.definition.unit_of_analysis:
            lines.append(f"  Unit — {metric.definition.unit_of_analysis}")
        if metric.definition.partial_denial_handling:
            lines.append(f"  Partial decisions — {metric.definition.partial_denial_handling}")
        if metric.definition.appeal_definition:
            lines.append(f"  Appeal — {metric.definition.appeal_definition}")
        if isinstance(metric, RateMetric) and metric.count_limitation:
            lines.append(f"  {metric.count_limitation}")
    lines.extend(("", data.scope_note, f"{data.title} — {data.source_url}"))
    return "\n".join(lines)
