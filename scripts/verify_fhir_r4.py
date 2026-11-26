"""Validate generated synthetic bundles with a pinned, locally cached HL7 validator."""

import argparse
import json
import subprocess
from collections import Counter
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from before_care.generator.fhir import validate_fixture

JAR_SHA256 = "2686590539f0b3ba7683149b25d78249f6886c04e2c326e884c5049d8947df89"
PACKAGE_VERSIONS = (
    "hl7.fhir.r4.core#4.0.1",
    "hl7.fhir.xver-extensions#0.1.0",
    "hl7.terminology.r4#6.2.0",
    "hl7.fhir.uv.extensions.r4#5.2.0",
    "hl7.terminology#7.5.0",
    "hl7.terminology.r5#7.5.0",
    "hl7.fhir.uv.extensions#5.4.0",
)
CURRENCY = Path(__file__).resolve().parents[1] / "data/schemas/r4-validation-usd.json"
ERRORS = frozenset({"error", "fatal"})


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def summarize(outcome: Any, expected: int, control: str) -> dict[str, Any]:
    positive: Counter[str] = Counter()
    categories: Counter[str] = Counter()
    rejected = []
    for entry in outcome["entry"]:
        resource = entry["resource"]
        for issue in resource["issue"]:
            severity = issue["severity"]
            if severity in ERRORS:
                file_name = next(
                    extension["valueString"]
                    for extension in resource["extension"]
                    if extension["url"]
                    == "http://hl7.org/fhir/StructureDefinition/operationoutcome-file"
                )
                rejected.append((Path(file_name).stem, issue["details"]["text"]))
            else:
                positive[severity] += 1
                detail = issue.get("details", {}).get("text", "No description")
                categories[detail] += 1
    if len(outcome["entry"]) != expected + 1:
        raise ValueError("validator did not return one result per bundle and control")
    if len(rejected) != 1 or rejected[0][0] != control or "Claim.use" not in rejected[0][1]:
        raise ValueError("unexpected base R4 errors or negative-control failure")
    return {
        "base_fhir_version": "4.0.1",
        "validator_version": "7.0.6",
        "validated_bundles": expected,
        "bundle_errors": 0,
        "issue_severities_including_control": dict(positive) | {"error": 1},
        "non_error_diagnostics_including_control": dict(categories.most_common()),
        "negative_control": "missing Claim.use rejected",
        "terminology": "offline with no remote terminology server",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", required=True, type=Path)
    parser.add_argument("--exports", required=True, type=Path, action="append")
    parser.add_argument("--cache", type=Path, default=Path(".local/fhir"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cache = args.cache.resolve()
    jar = cache / "validator_cli.jar"
    if not jar.is_file() or digest(jar) != JAR_SHA256:
        raise SystemExit("Set up the pinned HL7 Validator before running this check.")
    for package in PACKAGE_VERSIONS:
        parts = cache / "home/.fhir/packages" / package / "package/package.json"
        expected_name, expected_version = package.split("#", 1)
        metadata = json.loads(parts.read_bytes()) if parts.is_file() else {}
        if (metadata.get("name"), metadata.get("version")) != (expected_name, expected_version):
            raise SystemExit(f"The validator cache is missing the pinned package {package}.")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    output = out / "base-validation.json"
    summary = out / "base-summary.json"
    log_path = out / "base-validation.log"
    failed = out / "base-validation.failed.json"
    if any(path.exists() for path in (output, summary, log_path, failed)):
        raise FileExistsError(f"Use a new base R4 validation directory: {out}")
    export_groups = [sorted(folder.glob("*.json")) for folder in args.exports]
    if any(not group for group in export_groups):
        raise SystemExit("Every requested export directory must contain local FHIR files.")
    exports = [path for group in export_groups for path in group]
    if not exports:
        raise SystemExit("At least one actual synthetic workbench FHIR export is required.")
    control = "CONTROL-MISSING-CLAIM-USE"
    with TemporaryDirectory(prefix="r4-inputs-", dir=out) as scratch:
        directory = Path(scratch)
        count = 0
        with args.cohort.open() as lines:
            for count, row in enumerate(lines, 1):
                validate_fixture(json.loads(row))
                (directory / f"cohort-{count:04}.json").write_text(row)
        for index, path in enumerate(exports, 1):
            bundle = json.loads(path.read_bytes())
            validate_fixture(bundle)
            (directory / f"exchange-{index:04}.json").write_text(json.dumps(bundle))
        bundle = json.loads(exports[0].read_bytes())
        if bundle["entry"][0]["resource"]["resourceType"] != "Claim":
            raise ValueError("the first exchange resource must be Claim")
        claim = bundle["entry"][0]["resource"]
        claim.pop("use")
        (directory / f"{control}.json").write_text(json.dumps(bundle))
        pending = directory / "validation-report.json"
        with log_path.open("x") as log:
            process = subprocess.run(
                [
                    "java",
                    f"-Duser.home={cache / 'home'}",
                    "-Dhttp.proxyHost=127.0.0.1",
                    "-Dhttp.proxyPort=9",
                    "-Dhttps.proxyHost=127.0.0.1",
                    "-Dhttps.proxyPort=9",
                    "-Xmx2200m",
                    "-jar",
                    str(jar),
                    str(directory / "*.json"),
                    "-version",
                    "4.0.1",
                    "-ig",
                    str(CURRENCY),
                    "-tx",
                    "n/a",
                    "-txCache",
                    "n/a",
                    "-output",
                    str(pending),
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
                timeout=180,
            )
        if process.returncode not in (0, 1) or not pending.is_file():
            raise RuntimeError("HL7 validation did not produce a report. See base-validation.log.")
        try:
            report = summarize(json.loads(pending.read_bytes()), count + len(exports), control)
        except ValueError as error:
            pending.replace(failed)
            raise ValueError(f"{error}. See {failed}.") from error
        pending.replace(output)
        report["report_sha256"] = digest(output)
    result = json.dumps(report, indent=2) + "\n"
    with summary.open("x") as stream:
        stream.write(result)
    print(result, end="")


if __name__ == "__main__":
    main()
