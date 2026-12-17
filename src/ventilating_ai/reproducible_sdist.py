"""Normalize setuptools source archives for byte-for-byte release comparison."""
from __future__ import annotations

import argparse
import gzip
import io
import os
import tarfile
from pathlib import Path, PurePosixPath


def normalize_sdist(path: Path, epoch: int) -> None:
    """Repack a .tar.gz with sorted entries and normalized ownership/timestamps."""
    if epoch < 0:
        raise ValueError("source epoch must be nonnegative")
    if not path.is_file() or path.is_symlink() or not path.name.endswith(".tar.gz"):
        raise ValueError("expected a regular .tar.gz source archive")

    entries: list[tuple[str, bytes | None, bool, bool]] = []
    with tarfile.open(path, mode="r:gz") as source:
        seen: set[str] = set()
        for member in source.getmembers():
            name = member.name.rstrip("/")
            relative = PurePosixPath(name)
            if (not name or relative.is_absolute() or ".." in relative.parts
                    or "\\" in name or name.startswith("./")):
                raise ValueError(f"unsafe archive path: {member.name!r}")
            if name in seen:
                raise ValueError(f"duplicate archive path: {name}")
            seen.add(name)
            if member.isdir():
                entries.append((name, None, True, False))
            elif member.isfile():
                stream = source.extractfile(member)
                if stream is None:
                    raise ValueError(f"could not read archive member: {name}")
                entries.append((name, stream.read(), False, bool(member.mode & 0o111)))
            else:
                raise ValueError(f"unsupported archive member type: {name}")

    if not entries:
        raise ValueError("source archive is empty")
    ordered = sorted(entries, key=lambda item: (item[0].count("/"), item[0], not item[2]))
    raw_tar = io.BytesIO()
    with tarfile.open(fileobj=raw_tar, mode="w", format=tarfile.PAX_FORMAT) as output:
        for name, contents, is_directory, is_executable in ordered:
            info = tarfile.TarInfo(name + ("/" if is_directory else ""))
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = epoch
            info.mode = 0o755 if is_directory or is_executable else 0o644
            if is_directory:
                info.type = tarfile.DIRTYPE
                info.size = 0
                output.addfile(info)
            else:
                assert contents is not None
                info.size = len(contents)
                output.addfile(info, io.BytesIO(contents))

    compressed = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=compressed, compresslevel=9, mtime=0) as gz:
        gz.write(raw_tar.getvalue())
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(compressed.getvalue())
    os.replace(temporary, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--source-date-epoch", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        normalize_sdist(args.archive, args.source_date_epoch)
    except (OSError, tarfile.TarError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Normalized {args.archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
