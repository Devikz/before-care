"""Run the pinned HL7 Validator offline and retain every profile error."""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

PACKAGES = {"pas": "hl7.fhir.us.davinci-pas#2.0.1", "us-core": "hl7.fhir.us.core#6.1.0"}
INPUTS = {"pas": "bundles", "us-core": "us-core"}
EXPECTED_SHA = "2686590539f0b3ba7683149b25d78249f6886c04e2c326e884c5049d8947df89"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def summarize(raw: Path, inputs: Path) -> dict[str, Any]:
    outcome = json.loads(raw.read_bytes())
    if outcome["resourceType"] != "Bundle":
        raise ValueError("Expected a multi-file HL7 validation result.")
    cases, errors = {}, []
    severities: Counter[str] = Counter()
    for item in outcome["entry"]:
        resource = item["resource"]
        name = next(
            Path(extension["valueString"]).name
            for extension in resource["extension"]
            if extension["url"].endswith("operationoutcome-file")
        )
        counts = Counter(issue["severity"] for issue in resource["issue"])
        severities.update(counts)
        cases[name] = dict(counts)
        for issue in resource["issue"]:
            if issue["severity"] in {"error", "fatal"}:
                errors.append(
                    {
                        "file": name,
                        "severity": issue["severity"],
                        "diagnostic": issue["details"]["text"],
                        "expression": issue.get("expression", []),
                    }
                )
    if set(cases) != {p.name for p in inputs.glob("*.json")}:
        raise ValueError("The validator output did not match the candidate inventory.")
    return {
        "resource_files": len(cases),
        "error_free_files": sum(
            "error" not in counts and "fatal" not in counts for counts in cases.values()
        ),
        "severity_counts": dict(severities),
        "files": cases,
        "errors": errors,
        "raw_sha256": digest(raw),
    }


def validate(cache: Path, results: Path, group: str) -> dict[str, Any]:
    java_home = cache / "home"
    package = PACKAGES[group]
    spec = java_home / ".fhir/packages" / package / "package/package.json"
    name, ver = package.split("#")
    pinned = json.loads(spec.read_bytes())
    if (pinned.get("name"), pinned.get("version")) != (name, ver):
        raise ValueError(f"The validator profile package differs from {package}.")
    jar = cache / "validator_cli.jar"
    if digest(jar) != EXPECTED_SHA:
        raise ValueError("The pinned HL7 validator digest did not match.")
    inputs = results / INPUTS[group]
    if len(list(inputs.glob("*.json"))) < 2:
        raise ValueError("This study requires at least two exported fixtures per profile.")
    report = results / f"{group}-validation.json"
    log = results / f"{group}-validation.log"
    summary = results / f"{group}-summary.json"
    if any(path.exists() for path in (report, log, summary)):
        raise FileExistsError(f"Use a new validation directory for {group}: {results}")
    with TemporaryDirectory(prefix="validation-", dir=results) as temp:
        pending = Path(temp) / report.name
        with log.open("x") as stream:
            process = subprocess.run(
                [
                    "java",
                    f"-Duser.home={java_home}",
                    "-Dhttp.proxyHost=127.0.0.1",
                    "-Dhttp.proxyPort=9",
                    "-Dhttps.proxyHost=127.0.0.1",
                    "-Dhttps.proxyPort=9",
                    "-Xmx2800m",
                    "-jar",
                    str(jar),
                    str(inputs / "*.json"),
                    "-version",
                    "4.0.1",
                    "-ig",
                    package,
                    "-tx",
                    "n/a",
                    "-txCache",
                    "n/a",
                    "-output",
                    str(pending),
                ],
                stdout=stream,
                stderr=subprocess.STDOUT,
                check=False,
                timeout=300,
            )
        if process.returncode not in (0, 1) or not pending.is_file():
            raise RuntimeError(f"The validator did not produce a complete output. See {log}.")
        if f"Load {package}" not in log.read_text():
            raise RuntimeError(f"The log did not record the exact package {package}.")
        info = summarize(pending, inputs)
        pending.replace(report)
    info["package"] = package
    (results / f"{group}-summary.json").write_text(json.dumps(info, indent=2) + "\n")
    print(
        f"{package}: {info['resource_files']} files, "
        f"{info['error_free_files']} error-free, {len(info['errors'])} total errors.",
        flush=True,
    )
    return info


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path(".local/fhir"))
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--group", choices=(*PACKAGES, "both"), default="both")
    args = parser.parse_args()
    groups = tuple(PACKAGES) if args.group == "both" else (args.group,)
    for group in groups:
        validate(args.cache.resolve(), args.results.resolve(), group)


if __name__ == "__main__":
    main()
