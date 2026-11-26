import json
from datetime import date, datetime
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from before_care.episodes import CoverageRecord, Episode
from before_care.evidence import (
    AtomicFact,
    ExtractionBatch,
    RangeValue,
    SourceDocument,
    TextReference,
    normalize_document,
)
from before_care.finance_contracts import (
    AccumulatorSnapshot,
    BenefitCatalog,
    ClaimAllocation,
    FinanceAssumptionSet,
)
from before_care.policy_contracts import PolicyBundle

ROOT = Path(__file__).resolve().parents[2]
MODELS: dict[str, type[BaseModel]] = {
    model.__name__: model for model in (
        Episode, CoverageRecord, SourceDocument, ExtractionBatch, AtomicFact, PolicyBundle,
        BenefitCatalog, AccumulatorSnapshot, FinanceAssumptionSet, ClaimAllocation,
    )
}


@pytest.fixture
def golden() -> dict:
    return json.loads((ROOT / "tests/fixtures/contracts/golden.json").read_text())


@pytest.mark.parametrize("name", MODELS)
def test_golden_contract_round_trip(name: str, golden: dict) -> None:
    model = MODELS[name]
    parsed = model.model_validate(golden[name])
    assert model.model_validate_json(parsed.model_dump_json()) == parsed


def test_catalog_file_matches_fixture(golden: dict) -> None:
    raw = (ROOT / "policy/benefit-variants.json").read_bytes()
    assert BenefitCatalog.model_validate_json(raw) == BenefitCatalog.model_validate(
        golden["BenefitCatalog"]
    )


def test_policy_effective_date_is_half_open(golden: dict) -> None:
    raw = golden["PolicyBundle"]
    raw.update(effective_from="2025-07-17", effective_to_exclusive="2026-04-09")
    policy = PolicyBundle.model_validate(raw)
    assert not policy.includes(date(2025, 7, 16))
    assert policy.includes(date(2026, 4, 8))
    assert not policy.includes(date(2026, 4, 9))


def test_untrusted_candidate_cannot_self_verify(golden: dict) -> None:
    raw = golden["ExtractionBatch"]
    raw["facts"][0]["verification"] = {"verdict": "supported"}
    with pytest.raises(ValidationError, match="Extra inputs"):
        ExtractionBatch.model_validate(raw)


def test_abstention_excludes_returned_facts(golden: dict) -> None:
    raw = golden["ExtractionBatch"]
    raw["abstain_reason"] = "uncertain"
    with pytest.raises(ValidationError, match="facts or one abstention"):
        ExtractionBatch.model_validate(raw)
    raw["facts"] = []
    assert ExtractionBatch.model_validate(raw).abstain_reason == "uncertain"


@pytest.mark.parametrize("synthetic", [False, 1, "true", None])
def test_synthetic_marker_is_explicit(golden: dict, synthetic: object) -> None:
    raw = golden["Episode"]
    raw["synthetic"] = synthetic
    with pytest.raises(ValidationError, match="synthetic data flag"):
        Episode.model_validate(raw)


def test_episode_rejects_future_order_duplicate_documents_and_naive_time(golden: dict) -> None:
    raw = golden["Episode"]
    raw["request"]["ordered_at"] = "2026-04-09T15:00:00Z"
    with pytest.raises(ValidationError, match="after the episode snapshot"):
        Episode.model_validate(raw)
    raw["request"]["ordered_at"] = "2026-04-07T15:00:00Z"
    raw["documents"].append(raw["documents"][0])
    with pytest.raises(ValidationError, match="one visible version"):
        Episode.model_validate(raw)
    raw["documents"].pop()
    raw["index_time"] = "2026-04-08T15:00:00"
    with pytest.raises(ValidationError, match="timezone"):
        Episode.model_validate(raw)


def test_span_uses_unicode_code_points_and_checks_reference_scope(golden: dict) -> None:
    source = SourceDocument.model_validate(golden["SourceDocument"])
    episode = Episode.model_validate(golden["Episode"])
    batch = ExtractionBatch.model_validate(golden["ExtractionBatch"])
    reference = batch.facts[0].provenance
    assert isinstance(reference, TextReference)
    canonical, original_indices = normalize_document(source.original_text)
    start, end = reference.char_start, reference.char_end
    assert canonical == source.canonical_text
    assert source.original_text[original_indices[start]:original_indices[end]] == reference.quote
    assert reference.matches(source, episode)
    assert not reference.model_copy(
        update={"char_start": start + 1, "char_end": end + 1}
    ).matches(source, episode)
    assert not reference.matches(source.model_copy(update={"patient_id": "SYN-OTHER"}), episode)
    assert not reference.matches(source, episode.model_copy(update={"documents": ()}))
    assert not reference.matches(
        source.model_copy(update={"recorded_at": datetime.fromisoformat("2026-04-09T00:00:00Z")}),
        episode,
    )


def test_changed_document_and_changed_quote_hash_are_rejected(golden: dict) -> None:
    raw = golden["SourceDocument"]
    raw["original_text"] += "Changed."
    with pytest.raises(ValidationError, match="original document hash"):
        SourceDocument.model_validate(raw)
    quote = golden["ExtractionBatch"]["facts"][0]["provenance"]
    quote["quote"] = "80.0%"
    with pytest.raises(ValidationError, match="quote hash"):
        TextReference.model_validate(quote)


def test_review_does_not_accept_an_unverified_fact(golden: dict) -> None:
    raw = golden["AtomicFact"]
    raw["verification"]["verdict"] = "unverified"
    with pytest.raises(ValidationError, match="only supported facts"):
        AtomicFact.model_validate(raw)


@pytest.mark.parametrize("lower,upper", [(8000, 7000), (7000, 10100), (-1, 8000)])
def test_percentage_range_is_bounded_and_ordered(lower: int, upper: int) -> None:
    with pytest.raises(ValidationError):
        RangeValue.model_validate({"kind": "range", "unit": "basis_points",
                                   "lower": lower, "upper": upper})


def test_percent_integer_does_not_accept_fractional_basis_points(golden: dict) -> None:
    raw = golden["ExtractionBatch"]
    raw["facts"][0]["value"]["value"] = 7990.1
    with pytest.raises(ValidationError, match="valid integer"):
        ExtractionBatch.model_validate(raw)


def test_predicates_have_a_bounded_allowlisted_shape(golden: dict) -> None:
    raw = golden["PolicyBundle"]
    rule = raw["requirements"][0]
    predicate = rule["predicate"]
    rule["predicate"] = {"op": "unrecognized", "args": []}
    with pytest.raises(ValidationError, match="does not match any"):
        PolicyBundle.model_validate(raw)
    limited = predicate
    for _ in range(8):
        limited = {"op": "all", "args": [limited]}
    rule["predicate"] = limited
    with pytest.raises(ValidationError, match="allowed depth or node count"):
        PolicyBundle.model_validate(raw)
    rule["predicate"] = {"op": "all", "args": [{"op": "any", "args": [predicate] * 16}] * 8}
    with pytest.raises(ValidationError, match="allowed depth or node count"):
        PolicyBundle.model_validate(raw)


def test_predicate_keys_and_policy_ids_are_consistent(golden: dict) -> None:
    raw = golden["PolicyBundle"]
    rule = raw["requirements"][0]
    rule["fact_keys"] = ["unexpected_fact"]
    with pytest.raises(ValidationError, match="fact keys do not match"):
        PolicyBundle.model_validate(raw)
    rule["fact_keys"] = ["relief_bps"]
    raw["requirements"].append(rule)
    with pytest.raises(ValidationError, match="identifiers must be unique"):
        PolicyBundle.model_validate(raw)


def test_finance_probability_sum_and_unrecovered_service(golden: dict) -> None:
    raw = golden["FinanceAssumptionSet"]
    raw["unrecovered"]["probability_bps"] = 1000
    with pytest.raises(ValidationError, match="must sum"):
        FinanceAssumptionSet.model_validate(raw)
    raw["unrecovered"]["probability_bps"] = 700
    raw["unrecovered"]["service_completion_bps"] = 100
    with pytest.raises(ValidationError, match="no modeled service"):
        FinanceAssumptionSet.model_validate(raw)


@pytest.mark.parametrize("amount", [-1, 1.25, "100", True, 9_007_199_254_740_992])
def test_money_is_nonnegative_exact_and_portable(golden: dict, amount: object) -> None:
    raw = golden["AccumulatorSnapshot"]
    raw["oop_remaining_cents"] = amount
    with pytest.raises(ValidationError):
        AccumulatorSnapshot.model_validate(raw)


def test_claim_allocation_conserves_cents(golden: dict) -> None:
    raw = golden["ClaimAllocation"]
    raw["payer_responsibility_cents"] = 96000
    with pytest.raises(ValidationError, match="add to total"):
        ClaimAllocation.model_validate(raw)


def test_structured_provenance_requires_a_json_pointer(golden: dict) -> None:
    raw = golden["ExtractionBatch"]
    raw["facts"][0]["provenance"] = {
        "kind": "structured",
        "resource": golden["SourceDocument"]["identity"],
        "field_pointer": "/component/0/valueQuantity/value",
        "field_value_sha256": "a" * 64,
    }
    assert ExtractionBatch.model_validate(raw).facts[0].provenance.kind == "structured"
    raw["facts"][0]["provenance"]["field_pointer"] = "component/~4"
    with pytest.raises(ValidationError, match="String should match pattern"):
        ExtractionBatch.model_validate(raw)
