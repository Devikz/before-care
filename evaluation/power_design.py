"""Reproducible pre-experiment power and zero-event design calculations."""

from math import ceil, log, sqrt
from statistics import NormalDist


def zero_event_upper_bound(n: int, alpha: float = 0.05) -> float:
    return 1 - alpha ** (1 / n)


def required_per_group(
    p0: float, p1: float, alpha: float, power: float, design_effect: float = 1.0
) -> int:
    quantile = NormalDist().inv_cdf
    mean = (p0 + p1) / 2
    null_sd = sqrt(2 * mean * (1 - mean))
    alternative_sd = sqrt(p0 * (1 - p0) + p1 * (1 - p1))
    numerator = quantile(1 - alpha / 2) * null_sd + quantile(power) * alternative_sd
    return ceil(design_effect * (numerator / (p1 - p0)) ** 2)


def detectable_gap(
    baseline: float, n: int, alpha: float, power: float, design_effect: float
) -> float:
    low, high = baseline, 1.0
    for _ in range(40):
        alternative = (low + high) / 2
        required = required_per_group(baseline, alternative, alpha, power, design_effect)
        if required <= n:
            high = alternative
        else:
            low = alternative
    return high - baseline


def main() -> None:
    alpha, power = 0.05 / 2, 0.80
    design_effect = 1 + (5 - 1) * 0.05
    minimum = ceil(log(0.05) / log(0.99))
    print(f"Zero failures, 60 independent trials: upper bound {zero_event_upper_bound(60):.4%}")
    print(f"Minimum independent zero-failure trials for an upper bound at most 1%: {minimum}")
    print(f"H9 independent participants per group: {required_per_group(0.20, 0.25, alpha, power)}")
    clustered = required_per_group(0.20, 0.25, alpha, power, design_effect)
    print(f"H9 participants per group with full five-person clusters: {ceil(clustered / 5) * 5}")
    gap = detectable_gap(0.20, 250, alpha, power, design_effect)
    print(f"H9 detectable gap at 250 participants per group under clustering: {gap:.2%}")


if __name__ == "__main__":
    main()
