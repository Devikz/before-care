"""Verify a recorded Ollama registry manifest and its downloaded blob inventory."""

import argparse
import json
import re
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Any

from before_care.extraction.local_model import MODELS, ModelPin


def verify(manifest_path: Path, blobs: Path, pin: ModelPin) -> tuple[int, int]:
    raw = manifest_path.read_bytes()
    if sha256(raw).hexdigest() != pin.manifest_sha256:
        raise ValueError("candidate manifest hash does not match the pin")
    manifest: dict[str, Any] = json.loads(raw)
    files = [manifest["config"], *manifest["layers"]]
    total = 0
    weights_present = False
    for asset in files:
        digest = asset["digest"].removeprefix("sha256:")
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("unexpected model asset hash")
        path = blobs / f"sha256-{digest}"
        size = int(asset["size"])
        if path.is_symlink() or path.stat().st_size != size:
            raise ValueError("candidate asset length does not match the manifest")
        with path.open("rb") as asset_file:
            if file_digest(asset_file, "sha256").hexdigest() != digest:
                raise ValueError("candidate asset hash does not match the manifest")
        if asset["mediaType"] == "application/vnd.ollama.image.model":
            weights_present = digest == pin.weights_sha256
        total += size
    if not weights_present:
        raise ValueError("no pinned weights in the candidate manifest")
    return len(files), total


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", choices=tuple(MODELS))
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--blobs", type=Path, required=True)
    args = parser.parse_args()
    pin = MODELS[args.candidate]
    try:
        count, size = verify(args.manifest, args.blobs, pin)
    except (OSError, KeyError, ValueError) as error:
        parser.exit(2, f"Model verification failed: {error}\n")
    print(f"Verified {count} blobs for {pin.tag} ({size:,} bytes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
