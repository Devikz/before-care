"""Read the pinned CMS workbook and fit a descriptive, unidentified claims cohort."""

import re
from dataclasses import asdict, dataclass
from hashlib import sha256
from io import BytesIO
from math import log10, sqrt
from pathlib import Path
from statistics import mean, variance
from xml.etree.ElementTree import Element
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring  # type: ignore[import-untyped]

SOURCE = "https://download.cms.gov/marketplace-puf/2026/transparency-in-coverage-puf.zip"
SOURCE_SHA = "bcdc435e97bcd954d885a69e3332c28a414a4600dccb715e4d521b403a730193"
HEADERS = {
    "B": "Exchange_Type",
    "C": "State",
    "E": "Issuer_ID",
    "N": "Issuer_Claims_Received_In_Network",
    "P": "Issuer_Claims_Denied_In_Network",
}


@dataclass(frozen=True)
class Counts:
    denied: int
    received: int

    @property
    def rate(self) -> float:
        return self.denied / self.received


@dataclass(frozen=True)
class EmpiricalBayes:
    alpha: float
    beta: float

    @property
    def center(self) -> float:
        return self.alpha / (self.alpha + self.beta)

    def posterior_mean(self, sample: Counts) -> float:
        return (self.alpha + sample.denied) / (self.alpha + self.beta + sample.received)

    def predictive_limits(self, n: float, z: float = 1.959963984540054) -> tuple[float, float]:
        size = self.alpha + self.beta
        margin = z * sqrt(self.center * (1 - self.center) * (size + n) / (n * (size + 1)))
        return max(0.0, self.center - margin), min(1.0, self.center + margin)


def _cells(row: Element, strings: tuple[str, ...]) -> dict[str, str]:
    result = {}
    for cell in row.findall("{*}c"):
        coord, value = cell.attrib["r"], cell.findtext("{*}v")
        if value is None:
            continue
        column = coord.rstrip("0123456789")
        if column in HEADERS:
            result[column] = strings[int(value)] if cell.get("t") == "s" else value
    return result


def load_marketplace_counts(path: Path) -> tuple[list[Counts], dict[str, int]]:
    package = path.read_bytes()
    if sha256(package).hexdigest() != SOURCE_SHA:
        raise ValueError("CMS workbook archive has an unrecognized hash")
    with ZipFile(BytesIO(package)) as zipped:
        inner = zipped.read("Transparency_in_Coverage_PUF.xlsx")
    with ZipFile(BytesIO(inner)) as workbook:
        workbook_xml = fromstring(workbook.read("xl/workbook.xml"), forbid_dtd=True)
        sheets = workbook_xml.findall(".//{*}sheet")
        if sheets[1].attrib["name"] != "Transparency 2026 - Ind QHP":
            raise ValueError("missing expected CMS individual medical QHP worksheet")
        strings = tuple(
            "".join(node.itertext())
            for node in fromstring(workbook.read("xl/sharedStrings.xml"), forbid_dtd=True)
        )
        sheet = fromstring(workbook.read("xl/worksheets/sheet2.xml"), forbid_dtd=True)
    rows = sheet.findall(".//{*}row")
    if _cells(rows[2], strings) != HEADERS:
        raise ValueError("CMS claims workbook columns changed")
    unique: dict[tuple[str, str], tuple[str, str]] = {}
    for source_row in rows[3:]:
        row = _cells(source_row, strings)
        if row.get("B") != "FFE":
            continue
        identity = (row["C"], row["E"])
        pair = (row.get("N", ""), row.get("P", ""))
        if unique.setdefault(identity, pair) != pair:
            raise ValueError("inconsistent counts across plans for an issuer-state pair")
    selections = {"candidate_issuer_states": len(unique), "unknown_counts": 0, "low_volume": 0}
    counts = []
    for received, denied in unique.values():
        if not (re.fullmatch(r"[0-9]+", received) and re.fullmatch(r"[0-9]+", denied)):
            selections["unknown_counts"] += 1
            continue
        pair_counts = Counts(int(denied), int(received))
        if pair_counts.denied > pair_counts.received:
            raise ValueError("reported denied claims exceed claims received")
        if pair_counts.received <= 1000:
            selections["low_volume"] += 1
            continue
        counts.append(pair_counts)
    return counts, selections


def fit_beta_binomial(counts: list[Counts]) -> EmpiricalBayes:
    if len(counts) < 3 or any(not 0 <= c.denied <= c.received or c.received <= 1 for c in counts):
        raise ValueError("empirical Bayes requires three or more comparable valid count pairs")
    rates = [value.rate for value in counts]
    center = mean(rates)
    sampling = mean(value.rate * (1 - value.rate) / (value.received - 1) for value in counts)
    dispersion = variance(rates) - sampling
    if not 0 < dispersion < center * (1 - center):
        raise ValueError("data do not identify positive beta-binomial heterogeneity")
    strength = center * (1 - center) / dispersion - 1
    return EmpiricalBayes(center * strength, (1 - center) * strength)


def summarize_marketplace(path: Path, svg: Path | None = None) -> dict[str, object]:
    counts, selections = load_marketplace_counts(path)
    prior = fit_beta_binomial(counts)
    included = Counts(sum(item.denied for item in counts), sum(item.received for item in counts))
    posterior = [prior.posterior_mean(item) for item in counts]
    if svg is not None:
        write_funnel(counts, prior, svg)
    return {
        "source": SOURCE,
        "source_sha256": SOURCE_SHA,
        "scope": "CY2024 individual medical QHPs on FFE with exact issuer-state in-network counts",
        **selections,
        "included_issuer_states": len(counts),
        "cohort_counts": asdict(included),
        "volume_weighted_rate": included.rate,
        "prior": asdict(prior),
        "issuer_state_center": prior.center,
        "posterior_mean_range": [min(posterior), max(posterior)],
        "interpretation": "Unadjusted dispersion across anonymous issuer-state groups.",
    }


def write_funnel(counts: list[Counts], prior: EmpiricalBayes, path: Path) -> None:
    x_min = int(log10(min(row.received for row in counts)))
    x_max = int(log10(max(row.received for row in counts))) + 1
    ymax = max(0.45, max(row.rate for row in counts) + 0.02, prior.predictive_limits(10**x_min)[1])

    def x(value: float) -> float:
        return 75 + 590 * (log10(value) - x_min) / (x_max - x_min)

    def y(value: float) -> float:
        return 345 - 263 * value / ymax

    x_grid = [10 ** (x_min + (x_max - x_min) * index / 60) for index in range(61)]
    limits = [(x(n), *[y(bound) for bound in prior.predictive_limits(n)]) for n in x_grid]
    boundary = " ".join(f"{axis:.2f},{value:.2f}" for axis, value, _ in limits)
    boundary += " " + " ".join(f"{axis:.2f},{value:.2f}" for axis, _, value in reversed(limits))
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 430" role="img" '
        'aria-labelledby="title summary">',
        '<title id="title">CY2024 Marketplace in-network claims denial funnel</title>',
        '<desc id="summary">Anonymous issuer-state proportions with a descriptive 95% '
        "beta-binomial predictive region, plotted against claim volume on a log scale.</desc>",
        '<rect width="720" height="430" fill="white"/>',
        '<g font-family="system-ui,sans-serif" fill="#142b32">',
        '<text x="75" y="31" font-size="19" font-weight="700">'
        "2024 in-network claims denials</text>",
        '<text x="75" y="54" font-size="13">Federal Marketplace · '
        + str(len(counts))
        + " issuer-state groups · CMS source data</text>",
        f'<polygon points="{boundary}" fill="#d2e4ed"/>',
    ]
    for step in range(0, int(ymax * 10) + 1):
        line = y(step / 10)
        svg.append(f'<path d="M75 {line}H665" stroke="#cad7de" stroke-width="1"/>')
        svg.append(
            f'<text x="63" y="{line + 4}" text-anchor="end" font-size="12">{step * 10}%</text>'
        )
    for power in range(x_min, x_max + 1):
        pos = x(10**power)
        svg.append(
            f'<text x="{pos}" y="365" text-anchor="middle" font-size="12">{10**power:,}</text>'
        )
    svg.append(f'<path d="M75 {y(prior.center)}H665" stroke="#24566d" stroke-dasharray="6 4"/>')
    for row in counts:
        svg.append(
            f'<circle cx="{x(row.received):.2f}" cy="{y(row.rate):.2f}" '
            'r="3" fill="#24566d" opacity=".65"/>'
        )
    svg.extend(
        (
            '<text x="370" y="392" text-anchor="middle" font-size="13">'
            "In-network claims received (log scale)</text>",
            '<text x="75" y="414" font-size="11">Shading shows approximate 95% predictive limits; '
            "dashes mark the fitted center. No case-mix adjustment.</text>",
            "</g></svg>",
        )
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(svg) + "\n", encoding="utf-8")
