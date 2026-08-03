#!/usr/bin/env python3
"""Restore files backed up by install.py.

Refuses to overwrite a file changed since installation unless --force is passed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="backup directory containing manifest.json")
    parser.add_argument("--force", action="store_true", help="restore even if files changed after install")
    args = parser.parse_args()

    manifest_path = args.backup / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError(f"manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    targets = manifest.get("targets") or []
    if not targets:
        raise RuntimeError("manifest has no patch targets")

    for item in targets:
        target = Path(item["target"])
        backup = Path(item["backup"])
        if not target.is_file() or not backup.is_file():
            raise RuntimeError(f"missing target or backup: {target}")
        current = sha256(target)
        if current != item["after_sha256"] and not args.force:
            raise RuntimeError(
                f"refusing to overwrite modified file: {target}; use --force only after review"
            )

    for item in targets:
        shutil.copy2(Path(item["backup"]), Path(item["target"]))
        if sha256(Path(item["target"])) != item["before_sha256"]:
            raise RuntimeError(f"checksum mismatch after restore: {item['target']}")

    print("Rollback complete.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
