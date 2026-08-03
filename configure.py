#!/usr/bin/env python3
"""Enable the compact runtime footer in an existing Hermes YAML configuration.

Makes a timestamped backup before writing. PyYAML rewrites formatting/comments,
so keep the generated backup if your config is hand-maintained.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    import yaml
except ModuleNotFoundError as exc:
    raise SystemExit("PyYAML is required (it is bundled with standard Hermes installs).") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="for example /opt/data/config.yaml")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--telegram-cwd-marker",
        action="store_true",
        help=(
            "append cwd only to Telegram footers; Telegram clients may render a "
            "leading-slash path such as /workspace in blue as a command-like entity"
        ),
    )
    args = parser.parse_args()
    path = args.config
    if not path.is_file():
        raise RuntimeError(f"config not found: {path}")

    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(loaded, dict):
        raise RuntimeError("top-level YAML value must be a mapping")
    display = loaded.setdefault("display", {})
    if not isinstance(display, dict):
        raise RuntimeError("display must be a mapping")
    base_fields = ["model", "context_pct", "usage_remaining"]
    display["runtime_footer"] = {
        "enabled": True,
        "fields": base_fields,
        "usage_refresh_seconds": 300,
    }
    if args.telegram_cwd_marker:
        platforms = display.setdefault("platforms", {})
        if not isinstance(platforms, dict):
            raise RuntimeError("display.platforms must be a mapping")
        telegram = platforms.setdefault("telegram", {})
        if not isinstance(telegram, dict):
            raise RuntimeError("display.platforms.telegram must be a mapping")
        telegram_footer = telegram.setdefault("runtime_footer", {})
        if not isinstance(telegram_footer, dict):
            raise RuntimeError("display.platforms.telegram.runtime_footer must be a mapping")
        telegram_footer["fields"] = [*base_fields, "cwd"]
    rendered = yaml.safe_dump(loaded, allow_unicode=True, sort_keys=False)
    if args.dry_run:
        print("DRY RUN: config is valid; no file changed.")
        return 0

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = path.with_name(f"{path.name}.before-runtime-footer-usage-{stamp}.bak")
    shutil.copy2(path, backup)
    path.write_text(rendered, encoding="utf-8")
    print(f"Config updated. Backup: {backup}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
