"""Write the local preview manifest and a reproducible offline ZIP."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "frontend/dist"
OUTPUT = ROOT / "artifacts/preview"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    output = parser.parse_args().output
    if not (BUILD / "index.html").is_file():
        raise SystemExit("Build the preview before packaging.")
    output.mkdir(parents=True, exist_ok=True)
    path = output / "before-care-preview.zip"
    manifest_path = output / "manifest.json"
    if path.exists() or manifest_path.exists():
        raise SystemExit(f"Choose an unused output directory. Existing preview at {output}.")
    assets = sorted(path for path in BUILD.rglob("*") if path.is_file())
    if any(path.is_symlink() for path in assets):
        raise SystemExit("Local preview assets must be ordinary files.")

    files: dict[str, str] = {}
    size = 0
    with ZipFile(path, "x", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for asset in assets:
            name = asset.relative_to(BUILD).as_posix()
            content = asset.read_bytes()
            size += len(content)
            files[name] = sha256(content).hexdigest()
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content, compress_type=ZIP_DEFLATED, compresslevel=9)

    manifest = {
        "schema_version": 1,
        "kind": "local_synthetic_preview",
        "files": files,
        "total_asset_bytes": size,
        "offline_zip_sha256": sha256(path.read_bytes()).hexdigest(),
    }
    with manifest_path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(manifest, indent=2) + "\n")
    print(f"Packaged {len(files)} assets, {size:,} bytes.")
    print(f"ZIP SHA-256 {manifest['offline_zip_sha256']}")


if __name__ == "__main__":
    main()
