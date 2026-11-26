from pathlib import Path

import pytest

from before_care.extraction.baseline import extract_baseline
from before_care.extraction.benchmark import load_targets
from before_care.extraction.evaluation import (
    BASELINE_TRACE,
    Score,
    paired_f1_interval,
    research_assessment,
    status_metrics,
)
from before_care.extraction.retrieval import scoped_windows
from before_care.policy_contracts import RequirementStatus

ROOT = Path(__file__).resolve().parents[2]


def test_requirement_scoring_uses_review_simulation_only_after_verification() -> None:
    example = next(
        target
        for target in load_targets(ROOT / "evaluation/development")
        if target.requirement.requirement_id == "FCT-07" and target.gold
    )
    batch = extract_baseline(
        example.episode,
        example.requirement,
        scoped_windows(example.episode, example.documents, example.requirement),
    )
    before, after, stats = research_assessment(example, batch, BASELINE_TRACE)
    assert before == RequirementStatus.NOT_DOCUMENTED_UNVERIFIED
    assert after == RequirementStatus.MET
    assert stats == {"supported": 1}


def test_metrics_keep_false_met_denominators_and_pair_clusters() -> None:
    met, absent = RequirementStatus.MET, RequirementStatus.NOT_DOCUMENTED
    baseline = (Score("a", met, absent), Score("a", absent, met), Score("b", met, met))
    full = (Score("a", met, met), Score("a", absent, absent), Score("b", met, met))
    summary = status_metrics(baseline)
    assert summary["false_met"] == {
        "count": 1,
        "gold_nonmet_denominator": 1,
        "predicted_met_denominator": 2,
        "among_gold_nonmet": 1.0,
        "among_predicted_met": 0.5,
    }
    assert status_metrics(())["met_recall"] is None
    result = paired_f1_interval(full, baseline, n_boot=100)
    assert result["clusters"] == 2 and result["resamples"] == 100
    assert result == paired_f1_interval(full, baseline, n_boot=100)
    with pytest.raises(ValueError, match="share a patient"):
        paired_f1_interval(full, baseline[::-1], n_boot=100)


def test_clustered_interval_retains_zero_denominator_samples() -> None:
    from before_care.extraction.evaluation import clustered_rate_interval

    impossible = clustered_rate_interval([("a", 0, 0), ("b", 0, 0)], n_boot=100)
    assert impossible["estimate"] is None and impossible["undefined_resamples"] == 100
    shared = clustered_rate_interval([("a", 1, 1), ("a", 1, 1), ("b", 0, 2)], n_boot=100)
    assert shared["clusters"] == 2 and shared["estimate"] == 0.5
    assert shared["percentile_ci_95"] == [0, 1]


def test_direct_comparator_only_returns_an_offline_status(monkeypatch) -> None:
    from before_care.extraction.direct_research import compare_direct
    from before_care.extraction.local_model import LocalModel

    target = load_targets(ROOT / "evaluation/development")[0]
    model = LocalModel()

    def model_reply(path, payload):
        assert path == "/api/chat" and "tools" not in payload
        assert payload["format"]["required"] == ["status"]
        assert payload["options"]["num_predict"] == 60
        return {"message": {"content": '{"status":"met"}'}, "done_reason": "stop"}

    monkeypatch.setattr(model, "_request", model_reply)
    predicted, elapsed = compare_direct(
        model, target, scoped_windows(target.episode, target.documents, target.requirement)
    )
    assert predicted is RequirementStatus.MET and elapsed >= 0
