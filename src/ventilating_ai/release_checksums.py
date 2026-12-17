"""Create and verify SHA-256 manifests for release artifacts."""
from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

MANIFEST_NAME = "SHA256SUMS"
ARTIFACT_SUFFIXES = (".whl", ".tar.gz", ".json")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def artifact_files(directory: Path) -> list[Path]:
    return sorted(
        (path for path in directory.iterdir()
         if path.is_file() and not path.is_symlink() and path.name != MANIFEST_NAME
         and path.name.endswith(ARTIFACT_SUFFIXES)),
        key=lambda path: path.name,
    )


def write_manifest(directory: Path) -> Path:
    files = artifact_files(directory)
    if not files:
        raise ValueError("no wheel, source archive, or JSON SBOM found")
    lines = []
    for path in files:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.name}")
    manifest = directory / MANIFEST_NAME
    manifest.write_text("\n".join(lines) + "\n", encoding="ascii")
    return manifest


def verify_manifest(directory: Path) -> list[str]:
    manifest = directory / MANIFEST_NAME
    if not manifest.is_file():
        raise ValueError(f"missing {MANIFEST_NAME}")
    expected: dict[str, str] = {}
    for line_number, line in enumerate(manifest.read_text(encoding="ascii").splitlines(), 1):
        parts = line.split("  ", 1)
        if len(parts) != 2 or not HASH_RE.fullmatch(parts[0]):
            raise ValueError(f"invalid checksum entry on line {line_number}")
        digest, name = parts
        if not name or Path(name).name != name or name == MANIFEST_NAME or name in expected:
            raise ValueError(f"invalid or duplicate artifact name on line {line_number}")
        expected[name] = digest
    actual_names = {path.name for path in artifact_files(directory)}
    if actual_names != set(expected):
        missing = sorted(set(expected) - actual_names)
        unlisted = sorted(actual_names - set(expected))
        raise ValueError(f"manifest file list mismatch (missing={missing}, unlisted={unlisted})")
    for name, expected_digest in expected.items():
        actual_digest = hashlib.sha256((directory / name).read_bytes()).hexdigest()
        if actual_digest != expected_digest:
            raise ValueError(f"SHA-256 mismatch: {name}")
    return sorted(expected)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("write", "verify"))
    parser.add_argument("--directory", type=Path, default=Path("dist"))
    args = parser.parse_args(argv)
    try:
        if args.mode == "write":
            path = write_manifest(args.directory)
            print(f"Wrote {path}")
        else:
            names = verify_manifest(args.directory)
            print(f"Verified {len(names)} artifact(s)")
    except (OSError, UnicodeError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
