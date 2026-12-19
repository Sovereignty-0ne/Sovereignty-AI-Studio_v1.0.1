#!/usr/bin/env python3
"""Safely extract the pinned Falcon source archive into Falcon/falcon-master."""
from __future__ import annotations

import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "Falcon" / "falcon-master.zip"
DEST = ROOT / "Falcon" / "falcon-master"
EXPECTED_ROOT = "falcon-master"

def safe_member(name: str) -> PurePosixPath:
    p = PurePosixPath(name)
    if p.is_absolute() or not p.parts or any(part in ("", ".", "..") for part in p.parts):
        raise ValueError(f"Unsafe archive path: {name!r}")
    if p.parts[0] != EXPECTED_ROOT:
        raise ValueError(f"Unexpected archive root: {name!r}")
    return p

def main() -> None:
    if not ARCHIVE.is_file():
        raise SystemExit(f"Archive not found: {ARCHIVE}")
    with zipfile.ZipFile(ARCHIVE) as zf:
        infos = zf.infolist()
        if not infos:
            raise SystemExit("Archive is empty")
        for info in infos:
            safe_member(info.filename)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise SystemExit(f"Symlink entry rejected: {info.filename}")
            if info.file_size > 20 * 1024 * 1024:
                raise SystemExit(f"Unexpectedly large member: {info.filename}")
        with tempfile.TemporaryDirectory(prefix="falcon-extract-", dir=ROOT / "Falcon") as tmp:
            tmp_root = Path(tmp)
            for info in infos:
                rel = safe_member(info.filename)
                target = tmp_root.joinpath(*rel.parts)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
            extracted = tmp_root / EXPECTED_ROOT
            if not (extracted / "LICENSE").is_file() or not (extracted / "README.md").is_file():
                raise SystemExit("Extracted archive lacks expected LICENSE/README.md")
            if DEST.exists():
                raise SystemExit(f"Destination already exists; refusing overwrite: {DEST}")
            shutil.move(str(extracted), str(DEST))
    print(f"Extracted {len(infos)} ZIP entries into {DEST.relative_to(ROOT)}")

if __name__ == "__main__":
    main()
