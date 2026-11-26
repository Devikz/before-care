"""Export the local FastAPI contract without reading any user's database."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from before_care.api.app import create_app

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "data/schemas/local-api.openapi.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="before-care-openapi-") as directory:
        app = create_app(Path(directory) / "schema.sqlite")
        schema = json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
    if args.check:
        if DESTINATION.read_text(encoding="utf-8") != schema:
            parser.exit(1, "The checked-in OpenAPI contract differs from the local API.\n")
    else:
        DESTINATION.write_text(schema, encoding="utf-8")
    print("Verified the versioned local OpenAPI contract.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
