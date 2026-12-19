#!/usr/bin/env python3
"""Validate and extract the pinned Falcon archive without overwriting existing data."""
from __future__ import annotations

import hashlib
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "Falcon" / "falcon-master.zip"
DEST = ROOT / "Falcon" / "falcon-master"
EXPECTED_ROOT = "falcon-master"
MAX_ENTRIES = 500
MAX_MEMBER_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 200 * 1024 * 1024


def safe_member(name: str) -> PurePosixPath:
    if "\\" in name:
        raise ValueError(f"Backslash path rejected: {name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"Unsafe archive path: {name!r}")
    if path.parts[0] != EXPECTED_ROOT:
        raise ValueError(f"Unexpected archive root: {name!r}")
    return path


def main() -> None:
    if not ARCHIVE.is_file():
        raise SystemExit(f"Archive not found: {ARCHIVE}")
    if DEST.exists():
        raise SystemExit(f"Destination already exists; refusing overwrite: {DEST}")

    archive_digest = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
    print(f"QUARANTINE: {ARCHIVE.relative_to(ROOT)}")
    print(f"ARCHIVE_SHA256: {archive_digest}")

    with zipfile.ZipFile(ARCHIVE) as zf:
        infos = zf.infolist()
        if not infos or len(infos) > MAX_ENTRIES:
            raise SystemExit(f"Invalid entry count: {len(infos)}")
        names: set[str] = set()
        total = 0
        for info in infos:
            safe_member(info.filename)
            if info.filename in names:
                raise SystemExit(f"Duplicate archive member: {info.filename}")
            names.add(info.filename)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise SystemExit(f"Symlink entry rejected: {info.filename}")
            if info.flag_bits & 0x1:
                raise SystemExit(f"Encrypted member rejected: {info.filename}")
            if info.file_size > MAX_MEMBER_BYTES:
                raise SystemExit(f"Member exceeds size limit: {info.filename}")
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                raise SystemExit("Archive exceeds total uncompressed size limit")

        print(f"VALIDATOR: {len(infos)} entries; {total} uncompressed bytes; paths, duplicates, links, encryption and size limits checked")
        bad_member = zf.testzip()
        if bad_member is not None:
            raise SystemExit(f"CRC validation failed: {bad_member}")
        print("ZIP_CRC: PASS")

        with tempfile.TemporaryDirectory(prefix="falcon-quarantine-", dir=ROOT / "Falcon") as tmp:
            quarantine = Path(tmp)
            for info in infos:
                rel = safe_member(info.filename)
                target = quarantine.joinpath(*rel.parts)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                mode = (info.external_attr >> 16) & 0o777
                if mode:
                    target.chmod(mode & 0o755)

            extracted = quarantine / EXPECTED_ROOT
            required = ("LICENSE", "README.md", "Makefile", "include/falcon.hpp")
            missing = [item for item in required if not (extracted / item).is_file()]
            if missing:
                raise SystemExit(f"Required Falcon files missing: {', '.join(missing)}")

            files = sorted(p for p in extracted.rglob("*") if p.is_file())
            print(f"EXTRACTED_FILE_VALIDATION: {len(files)} files")
            for path in files:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                print(f"FILE_SHA256 {digest}  {path.relative_to(extracted)}")

            shutil.move(str(extracted), str(DEST))

    print(f"EXTRACTION: PASS — {len(files)} files placed under {DEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
