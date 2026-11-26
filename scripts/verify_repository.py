"""Validate local provenance and scan the exact index or release artifact."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from hashlib import sha256
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
HASH = re.compile(r"[0-9a-f]{64}")
PROMPT_ID = re.compile(r"^- \[[ x]\] (BC-\d{3})\b", re.MULTILINE)
SENSITIVE_PREFIXES = (
    ".git/",
    ".local/",
    "artifacts/",
    "data/curated/",
    "data/local/",
    "data/quarantine/",
    "data/raw/",
    "evaluation/heldout/sealed/",
    "models/",
    "policy/sources/raw/",
    "secrets/",
)
SENSITIVE_SUFFIXES = (
    ".pem", ".key", ".p12", ".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3",
    ".sqlite-wal", ".sqlite-shm", ".duckdb", ".parquet", ".gguf", ".safetensors", ".log",
)
PREVIEW_ASSET = re.compile(r"assets/[A-Za-z0-9_-]+\.(?:css|js|png|webp|woff2)")
INTERNAL_BUILD_MARKERS = (
    b"/api/v1/", b"sign-in.json", b"policy-signing.key", b"FACET-FACTS-2",
    b"evaluation/heldout/sealed", b"data/raw/",
)
PRIVATE_HANDOFF_FILES = {"AGENTS.md", "CLAUDE.md", "master_prompt.md", "progress.md", "project.md"}
CREDENTIAL_PATTERNS = {
    "private key": rb"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----",
    "GitHub token": rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{45,})\b",
    "AWS access key": rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
}
SOURCE_FIELDS = {
    "source_id", "title", "url", "retrieved_at", "publisher", "reporting_period",
    "license_or_terms", "permitted_use", "redistribution_allowed", "sha256",
    "transformation", "notes",
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def git(*args: str) -> bytes:
    return subprocess.check_output(("git", *args), cwd=ROOT)


def scan_file(name: str, content: bytes, *, public: bool) -> None:
    path = PurePosixPath(name)
    require(not path.is_absolute() and ".." not in path.parts, f"unsafe path: {name}")
    require(not name.startswith(SENSITIVE_PREFIXES), f"restricted path: {name}")
    require(not name.lower().endswith(SENSITIVE_SUFFIXES), f"restricted extension: {name}")
    require(
        not path.name.startswith(".env") or (path.name == ".env.example" and not public),
        f"restricted environment file: {name}",
    )
    if public:
        require(path.name not in PRIVATE_HANDOFF_FILES, f"internal handoff file: {name}")
    for label, pattern in CREDENTIAL_PATTERNS.items():
        require(re.search(pattern, content) is None, f"possible {label} in {name}")


def verify_stage() -> None:
    entries = git("ls-files", "--stage", "-z").decode().split("\0")
    count = 0
    for entry in filter(None, entries):
        metadata, name = entry.split("\t", 1)
        mode, object_id, stage = metadata.split()
        require(mode in {"100644", "100755"} and stage == "0", f"unsupported index entry: {name}")
        scan_file(name, git("cat-file", "blob", object_id), public=False)
        count += 1
    require(count > 0, "the Git index is empty")
    print(f"Staged index scan passed ({count} files, restricted paths and credential signatures).")


def verify_artifact(directory: Path, manifest: Path, archive: Path | None = None) -> None:
    require(directory.is_dir() and not directory.is_symlink(), "artifact directory is required")
    require(manifest.is_file(), "artifact hash manifest is required")
    inventory = json.loads(manifest.read_text())
    expected = inventory.get("files")
    require(isinstance(expected, dict) and bool(expected), "manifest must include a files map")

    files: dict[str, Path] = {}
    for path in sorted(directory.rglob("*")):
        require(not path.is_symlink(), f"artifact symlink: {path.relative_to(directory)}")
        if not path.is_dir():
            require(path.is_file(), f"unsupported artifact entry: {path.relative_to(directory)}")
            files[path.relative_to(directory).as_posix()] = path

    require(set(files) == set(expected), "artifact files differ from the approved inventory")
    is_preview = inventory.get("kind") == "local_synthetic_preview"
    if is_preview:
        require(
            {"index.html", "_headers", "THIRD_PARTY_NOTICES.txt"} <= files.keys(),
            "preview requires entry, headers and third-party notices",
        )
    for name, path in files.items():
        content = path.read_bytes()
        require(sha256(content).hexdigest() == expected[name], f"artifact hash mismatch: {name}")
        scan_file(name, content, public=True)
        if is_preview:
            require(
                name in {"index.html", "_headers", "THIRD_PARTY_NOTICES.txt"}
                or PREVIEW_ASSET.fullmatch(name) is not None,
                f"unexpected preview asset: {name}",
            )
            require(not any(marker in content for marker in INTERNAL_BUILD_MARKERS),
                    f"local-only application material in {name}")
    if archive is not None:
        require(archive.is_file() and not archive.is_symlink(), "release ZIP is required")
        require(sha256(archive.read_bytes()).hexdigest() == inventory.get("offline_zip_sha256"),
                "release ZIP hash differs from the manifest")
        with ZipFile(archive) as release:
            names = release.namelist()
            require(len(names) == len(expected) and set(names) == set(expected),
                    "release ZIP files differ from the reviewed inventory")
            for entry in release.infolist():
                require(entry.file_size == files[entry.filename].stat().st_size,
                        f"archive size differs: {entry.filename}")
                require(sha256(release.read(entry)).hexdigest() == expected[entry.filename],
                        f"archive content differs: {entry.filename}")
    print(f"Artifact integrity and restricted-file scan passed ({len(files)} files).")


def verify_foundation() -> None:
    prompt = (ROOT / "master_prompt.md").read_bytes()
    digest = sha256(prompt).hexdigest()
    progress = (ROOT / "progress.md").read_text()
    project = (ROOT / "project.md").read_text()
    require(digest in progress and digest in project, "master prompt hash differs from handoff")
    original = prompt.decode().split("### Phase 0", 1)[1].split("## 7. Resume", 1)[0].rstrip()
    current = progress.split("### Phase 0", 1)[1].split("\n\n## Engineering journal", 1)[0]
    normalized = re.sub(r"^- \[x\] (?=BC-)", "- [ ] ", current, flags=re.MULTILINE)
    require(normalized == original, "canonical checklist differs from master prompt")
    ids = PROMPT_ID.findall(current)
    require(len(ids) == len(set(ids)) == 34, "canonical task IDs are incomplete or duplicated")
    require(not git("remote"), "Git remote present during local development")
    require(not (ROOT / ".github" / "workflows").exists(), "hosted workflow present")

    register = json.loads((ROOT / "docs/source-register/manifest.json").read_text())
    require(register.get("schema_version") == 1, "unsupported source register schema")
    sources = register["sources"]
    source_ids = {source["source_id"] for source in sources}
    require(bool(sources) and len(source_ids) == len(sources), "missing or duplicate source IDs")
    for source in sources:
        source_id = source["source_id"]
        require(source.keys() >= SOURCE_FIELDS, f"incomplete source metadata: {source_id}")
        require(
            source["sha256"] is None or HASH.fullmatch(source["sha256"]) is not None,
            f"invalid source hash: {source['source_id']}",
        )
        require(
            source["redistribution_allowed"] in (True, False, None),
            f"invalid redistribution status: {source['source_id']}",
        )

    python = tomllib.loads((ROOT / "uv.lock").read_text())
    for package in python["package"]:
        if "registry" in package["source"]:
            archives = [package["sdist"]] if "sdist" in package else []
            archives.extend(package.get("wheels", []))
            require(bool(archives), f"missing Python archives: {package['name']}")
            for archive in archives:
                require(
                    re.fullmatch(r"sha256:[0-9a-f]{64}", archive["hash"]) is not None,
                    f"missing Python archive hash: {package['name']}",
                )
    node = json.loads((ROOT / "package-lock.json").read_text())
    manifest = json.loads((ROOT / "package.json").read_text())
    for group in ("dependencies", "devDependencies"):
        require(
            node["packages"][""].get(group, {}) == manifest.get(group, {}),
            f"npm lock drift in {group}",
        )
    for name, package in node["packages"].items():
        if name:
            require(package["integrity"].startswith("sha512-"), f"npm integrity missing: {name}")
    print(f"Foundation smoke passed (34 canonical tasks, {len(sources)} sources, two locks).")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--artifact")
    parser.add_argument("--manifest")
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()

    try:
        if args.staged:
            verify_stage()
        elif args.artifact is not None:
            require(bool(args.artifact and args.manifest), "artifact directory and manifest needed")
            verify_artifact(Path(args.artifact), Path(args.manifest), args.archive)
        else:
            verify_foundation()
    except (ValueError, OSError, KeyError, BadZipFile, subprocess.CalledProcessError) as error:
        print(f"Verification failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
