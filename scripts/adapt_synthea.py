"""Reduce verified local Synthea FHIR output to synthetic age and gender only."""

import argparse
import json
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any

from before_care.generator.cohort import Background, BackgroundPool


def patient_records(path: Path, as_of: date) -> list[Background]:
    samples = []
    for item in sorted(path.glob("*.json")):
        bundle = json.loads(item.read_text(encoding="utf-8"))
        for node in bundle.get("entry", []):
            resource: dict[str, Any] = node.get("resource", {})
            if resource.get("resourceType") != "Patient" or not resource.get("birthDate"):
                continue
            birth = date.fromisoformat(resource["birthDate"])
            years = (
                as_of.year - birth.year - int((as_of.month, as_of.day) < (birth.month, birth.day))
            )
            if 45 <= years <= 78:
                samples.append(Background(age=years, gender=resource.get("gender", "unknown")))
    return sorted(samples, key=lambda item: (item.age, item.gender))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fhir", type=Path, required=True)
    parser.add_argument("--jar", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    jar_digest = sha256(args.jar.read_bytes()).hexdigest()
    if jar_digest != "38678aab1e667d26671163824aad60ee5e30fa366f3d59d5ea5765ebb5702432":
        parser.exit(1, "Synthea jar does not match the pinned release digest.\n")
    rows = patient_records(args.fhir, date(2026, 11, 1))
    pool = BackgroundPool(
        schema_version=1,
        provenance="synthea_v3.4.0_sanitized",
        generator_seed=20261124,
        source_sha256=jar_digest,
        records=tuple(rows),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(pool.model_dump_json(indent=2) + "\n")
    print(f"Sanitized {len(rows)} synthetic background samples to age and gender.")


if __name__ == "__main__":
    main()
