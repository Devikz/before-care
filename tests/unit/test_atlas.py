from hashlib import sha256

import pytest
from pydantic import ValidationError

from before_care.analytics.atlas import (
    DATA,
    CountMetric,
    PublicAggregate,
    RateMetric,
    load_public_aggregate,
    render_public_aggregate,
)


def test_cms_counts_and_rates_preserve_reporting_stages() -> None:
    dataset = load_public_aggregate()
    metrics = {item.metric_id: item for item in dataset.metrics}
    assert dataset.dataset_kind == "public_aggregate"
    assert dataset.market == "Traditional Medicare fee-for-service"
    received = metrics["requests_received"]
    assert isinstance(received, CountMetric)
    assert received.count == 422435
    affirmative = metrics["provisional_affirmation"]
    assert isinstance(affirmative, RateMetric)
    assert (affirmative.rate_bps, affirmative.numerator_count, affirmative.denominator_count) == (
        7920,
        335656,
        423830,
    )
    overturn = metrics["level_one_overturn"]
    assert isinstance(overturn, RateMetric)
    assert overturn.rate_bps == 1840
    assert overturn.numerator_count is None and overturn.denominator_count is None
    assert len(sha256(DATA.read_bytes()).hexdigest()) == len(dataset.source_pdf_sha256)


def test_view_displays_provenance_counts_and_limits() -> None:
    rendered = render_public_aggregate(load_public_aggregate())
    assert all(
        term in rendered
        for term in (
            "Public statistics",
            "Federal fiscal year 2024",
            "Traditional Medicare",
            "79.2% (335,656 / 423,830)",
            "18.4%",
            "interval omitted",
            "cms.gov",
        )
    )


def test_bad_denominator_or_unlabeled_simulation_is_rejected() -> None:
    raw = load_public_aggregate().model_dump(mode="json")
    raw["metrics"][2]["denominator_count"] = 422435
    with pytest.raises(ValidationError, match="reconcile"):
        PublicAggregate.model_validate(raw)
    raw = load_public_aggregate().model_dump(mode="json")
    raw["dataset_kind"] = "synthetic"
    with pytest.raises(ValidationError, match="public_aggregate"):
        PublicAggregate.model_validate(raw)


def test_percent_only_data_requires_disclosure() -> None:
    raw = load_public_aggregate().model_dump(mode="json")
    raw["metrics"][-1]["count_limitation"] = None
    with pytest.raises(ValidationError, match="count limitation"):
        PublicAggregate.model_validate(raw)


def test_four_sources_stay_attributed_and_approved_fixture_stays_separate() -> None:
    from before_care.analytics.atlas import DATASETS

    atlas = {name: load_public_aggregate(path) for name, path in DATASETS.items()}
    assert len(atlas) == 4
    assert atlas["cms-opd"].redistribution == "aggregate_citation"
    assert all(
        data.redistribution == "local_pending_review"
        for name, data in atlas.items()
        if name != "cms-opd"
    )
    ma = {metric.metric_id: metric for metric in atlas["ma-part-c"].metrics}
    determinations, denials = ma["determinations"], ma["determinations_denied"]
    assert isinstance(determinations, CountMetric) and determinations.approximate
    assert isinstance(denials, RateMetric) and denials.numerator_count is None
    assert denials.rate_bps == 770
    reason = atlas["marketplace-claims"].metrics[-1]
    assert reason.definition.unit_of_analysis == "Denial reason"


def test_beta_binomial_requires_counts_and_shrinks_noisy_groups() -> None:
    from before_care.analytics.marketplace import Counts, fit_beta_binomial

    counts = [Counts(80, 1000), Counts(150, 1000), Counts(200, 1000), Counts(350, 1000)]
    fit = fit_beta_binomial(counts)
    assert fit.alpha > 0 and fit.beta > 0
    assert counts[0].rate < fit.posterior_mean(counts[0]) < fit.center
    assert fit.center < fit.posterior_mean(counts[-1]) < counts[-1].rate
    assert fit.predictive_limits(1000)[1] < fit.predictive_limits(100)[1]
    with pytest.raises(ValueError, match="requires"):
        fit_beta_binomial(counts[:2])
    with pytest.raises(ValueError, match="heterogeneity"):
        fit_beta_binomial([Counts(200, 1000)] * 3)
