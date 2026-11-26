"""Export the canonical capability grants as a public-safe, offline reference."""

import argparse
import json
from pathlib import Path

from before_care.api.permissions import PERMISSIONS

OUTPUT = Path(__file__).resolve().parents[1] / "frontend/src/data/permission-matrix.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    data = json.dumps({role: sorted(grants) for role, grants in PERMISSIONS.items()}, indent=2)
    if options.check:
        if OUTPUT.read_text() != data + "\n":
            raise SystemExit("The public permission reference differs from canonical grants")
    else:
        OUTPUT.write_text(data + "\n")


if __name__ == "__main__":
    main()
