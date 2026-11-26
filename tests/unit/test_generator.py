from collections import Counter
from itertools import combinations

import pytest

from before_care.evidence import TextReference
from before_care.generator.cohort import Background, generate
from before_care.generator.fhir import create_bundle, validate_fixture


def test_operations_seed_changes_only_simulated_outputs() -> None:
    baseline = generate(20, 20261124)
    changed = generate(20, 20261124, operations_seed=21102026)
    assert baseline == generate(20, 20261124)
    assert any(a.operations != b.operations for a, b in zip(baseline, changed, strict=True))
    for a, b in zip(baseline, changed, strict=True):
        assert (a.episode, a.documents, a.facts, a.latent, a.statuses) == (
            b.episode,
            b.documents,
            b.facts,
            b.latent,
            b.statuses,
        )
        op = a.operations
        initial = op["initial_decision_day"]
        assert isinstance(initial, int)
        assert op["initial_nonapproval_14d"] == (
            op["initial_status"] in ("pended", "denied") and initial <= 14
        )
        if not op["service_performed"]:
            assert op["payer_cents_received"] == op["patient_cents_received"] == 0
            assert op["claim_status"] == "no_claim"


def test_split_as_of_and_facts_have_no_crossings() -> None:
    cases = generate(80)
    assert Counter(c.split for c in cases) == {
        "simulation_development": 48,
        "simulation_validation": 16,
        "simulation_stress": 16,
    }
    assert len({case.episode.patient_id for case in cases}) == len(cases)
    assert len({case.policy_version for case in cases}) == 2
    splits = {case.split for case in cases}
    for a, b in combinations(splits, 2):
        assert {c.template_family for c in cases if c.split == a}.isdisjoint(
            c.template_family for c in cases if c.split == b
        )
        assert {c.episode.index_time.date() for c in cases if c.split == a}.isdisjoint(
            c.episode.index_time.date() for c in cases if c.split == b
        )
    assert any(len(case.documents) > 1 for case in cases)
    for case in cases:
        sources = {doc.identity: doc for doc in case.documents}
        assert set(case.episode.documents) == {
            doc.identity for doc in case.documents if doc.recorded_at <= case.episode.index_time
        }
        assert "pended" not in sources[case.episode.documents[0]].original_text.casefold()
        for fact in case.facts:
            ref = fact.candidate.provenance
            assert isinstance(ref, TextReference) and ref.matches(
                sources[ref.document], case.episode
            )
            assert ref.document in case.episode.documents


def test_fhir_fails_closed_on_unresolved_reference_and_duplicates() -> None:
    case = generate(1, pool=[Background(age=70, gender="unknown")])[0]
    assert case.patient["age"] == 70
    bundle = create_bundle(case)
    validate_fixture(bundle)
    bundle["entry"].append(bundle["entry"][0])
    with pytest.raises(ValueError, match="duplicate"):
        validate_fixture(bundle)
    bundle["entry"].pop()
    bundle["entry"][2]["resource"]["beneficiary"]["reference"] = "Patient/SYN-MISSING"
    with pytest.raises(ValueError, match="unresolved"):
        validate_fixture(bundle)
