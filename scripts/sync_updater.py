#!/usr/bin/env python3
"""Synchronize ``controller/updater/`` (source of truth) to ``updater/updater/``.

Deliberate differences handled automatically:
- ``config.py`` keeps ``TARGET: TargetType = TargetType.CONTROLLER`` in
  ``controller/updater/config.py`` and ``TARGET: TargetType = TargetType.AUTO``
  in ``updater/updater/config.py``.
- Line endings (CRLF vs LF) are normalized during comparison so cross-platform
  checkouts do not generate noise.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Tuple

CONTROLLER_TARGET_LINE = "TARGET: TargetType = TargetType.CONTROLLER"
AUTO_TARGET_LINE = "TARGET: TargetType = TargetType.AUTO"


def _default_dirs() -> Tuple[Path, Path]:
    controller_root = Path(__file__).resolve().parent.parent
    workspace_root = controller_root.parent
    return controller_root / "updater", workspace_root / "updater" / "updater"


def _iter_files(base_dir: Path) -> Dict[Path, Path]:
    files: Dict[Path, Path] = {}
    if not base_dir.is_dir():
        return files
    for path in sorted(base_dir.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        files[path.relative_to(base_dir)] = path
    return files


def _read_normalized(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def _transform_for_destination(rel_path: Path, text: str) -> str:
    if rel_path.as_posix() == "config.py":
        return text.replace(CONTROLLER_TARGET_LINE, AUTO_TARGET_LINE)
    return text


def inspect_drift(src_dir: Path, dst_dir: Path) -> Tuple[List[Path], List[Path], List[Path]]:
    """Return ``(missing_in_dst, modified_in_dst, stale_in_dst)`` relative paths."""
    src_files = _iter_files(src_dir)
    dst_files = _iter_files(dst_dir)

    missing: List[Path] = []
    modified: List[Path] = []
    stale: List[Path] = []

    for rel, src_path in src_files.items():
        expected = _transform_for_destination(rel, _read_normalized(src_path))
        dst_path = dst_files.get(rel)
        if dst_path is None:
            missing.append(rel)
        elif _read_normalized(dst_path) != expected:
            modified.append(rel)

    for rel in sorted(dst_files):
        if rel not in src_files:
            stale.append(rel)

    return missing, modified, stale


def sync_packages(src_dir: Path, dst_dir: Path) -> Tuple[List[Path], List[Path], List[Path]]:
    """Synchronize ``src_dir`` into ``dst_dir`` and return ``(added, updated, removed)``."""
    missing, modified, stale = inspect_drift(src_dir, dst_dir)
    src_files = _iter_files(src_dir)

    added: List[Path] = []
    updated: List[Path] = []
    removed: List[Path] = []

    for rel in missing + modified:
        content = _transform_for_destination(rel, _read_normalized(src_files[rel]))
        dst_path = dst_dir / rel
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        with open(dst_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        if rel in missing:
            added.append(rel)
        else:
            updated.append(rel)

    for rel in stale:
        dst_path = dst_dir / rel
        dst_path.unlink()
        removed.append(rel)

    return added, updated, removed


def main(argv: List[str] | None = None) -> int:
    default_src, default_dst = _default_dirs()
    parser = argparse.ArgumentParser(description="Check or synchronize controller/updater -> updater/updater.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Exit non-zero if packages have drifted (default).")
    mode.add_argument("--sync", action="store_true", help="Copy changes from controller/updater to updater/updater and prune stale files.")
    parser.add_argument("--src", type=Path, default=default_src, help=argparse.SUPPRESS)
    parser.add_argument("--dst", type=Path, default=default_dst, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if not args.src.is_dir():
        print(f"Source directory not found: {args.src}", file=sys.stderr)
        return 2
    if not args.dst.is_dir() and not args.sync:
        print(f"Destination directory not found: {args.dst}", file=sys.stderr)
        return 2

    if args.sync:
        added, updated, removed = sync_packages(args.src, args.dst)
        print(f"Synced updater packages: added={len(added)}, updated={len(updated)}, removed={len(removed)}")
        for label, items in (("ADD", added), ("UPD", updated), ("DEL", removed)):
            for rel in items:
                print(f"  [{label}] {rel.as_posix()}")
        return 0

    missing, modified, stale = inspect_drift(args.src, args.dst)
    if not (missing or modified or stale):
        print("OK: updater packages are in sync.")
        return 0

    print("DRIFT DETECTED between controller/updater and updater/updater:")
    for label, items in (("MISSING", missing), ("MODIFIED", modified), ("STALE", stale)):
        for rel in items:
            print(f"  [{label}] {rel.as_posix()}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
