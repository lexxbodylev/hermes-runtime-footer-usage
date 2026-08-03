#!/usr/bin/env python3
"""Install a compact real-usage footer into a compatible Hermes checkout.

The patch adds a `usage_remaining` runtime-footer field rendered as:
    model · context% · Usage 94% · Aug 10

It is intentionally fail-closed: unknown source layouts are not modified.
No credentials are read, printed, copied, or sent over the network.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

PACKAGE_VERSION = "1.0.0"
MARKER = "# hermes-runtime-footer-usage v1"


class PatchError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, old: str, new: str, description: str) -> str:
    count = text.count(old)
    if count != 1:
        raise PatchError(f"{description}: expected one matching source block, found {count}")
    return text.replace(old, new, 1)


def footer_extension() -> str:
    return '''_DEFAULT_USAGE_CACHE_SECONDS = 300
# Provider account limits change slowly relative to chat turns. Caching avoids
# adding a network round trip to every completed reply while keeping the footer live.
_USAGE_REMAINING_CACHE: dict[str, tuple[float, str]] = {}


# hermes-runtime-footer-usage v1
def _format_reset_date(reset_at: Any) -> str:
    """Render a provider-supplied reset date as ``Aug 10`` in local time."""
    if not reset_at:
        return ""
    try:
        local = reset_at.astimezone()
        return f"{local.strftime('%b')} {local.day}"
    except Exception:
        return ""


def _usage_remaining_footer(provider: Optional[str], refresh_seconds: Any) -> str:
    """Return one real account usage value plus its provider reset date.

    If a provider exposes multiple windows, the window with the latest real
    reset time is used. For Codex this normally selects the weekly allowance.
    """
    normalized = str(provider or "").strip().lower()
    if not normalized:
        return ""
    try:
        ttl = max(1, int(refresh_seconds))
    except (TypeError, ValueError):
        ttl = _DEFAULT_USAGE_CACHE_SECONDS

    now = time.monotonic()
    cached = _USAGE_REMAINING_CACHE.get(normalized)
    if cached and now - cached[0] < ttl:
        return cached[1]

    try:
        from agent.account_usage import fetch_account_usage

        snapshot = fetch_account_usage(normalized)
        windows = getattr(snapshot, "windows", ()) if snapshot else ()
        candidates = []
        for window in windows:
            used_percent = getattr(window, "used_percent", None)
            if used_percent is None:
                continue
            remaining = max(0, min(100, round(100 - float(used_percent))))
            candidates.append((remaining, getattr(window, "reset_at", None)))

        dated = [candidate for candidate in candidates if candidate[1] is not None]
        remaining, reset_at = (
            max(dated, key=lambda candidate: candidate[1])
            if dated
            else (candidates[0] if candidates else (None, None))
        )
        parts = [f"Usage {remaining}%"] if remaining is not None else []
        reset_date = _format_reset_date(reset_at)
        if reset_date:
            parts.append(reset_date)
        value = _SEP.join(parts)
    except Exception:
        # Account telemetry is optional: never block a completed response.
        return ""

    if value:
        _USAGE_REMAINING_CACHE[normalized] = (now, value)
    return value
'''


def patch_footer(text: str) -> tuple[str, bool]:
    """Return (patched_text, changed)."""
    if MARKER in text and 'f"Usage {remaining}%"' in text:
        return text, False
    if "def _usage_remaining_footer" in text:
        raise PatchError(
            "runtime_footer.py already contains a different usage-footer extension; "
            "review and merge manually rather than overwriting it"
        )

    text = replace_once(
        text,
        "import os\nfrom typing import Any, Iterable, Optional\n",
        "import os\nimport time\nfrom typing import Any, Iterable, Optional\n",
        "add time import",
    )
    text = replace_once(
        text,
        '_DEFAULT_FIELDS: tuple[str, ...] = ("model", "context_pct", "cwd")\n_SEP = " · "\n',
        '_DEFAULT_FIELDS: tuple[str, ...] = ("model", "context_pct", "cwd")\n_SEP = " · "\n' + footer_extension(),
        "add usage formatter",
    )
    text = replace_once(
        text,
        '''    context_length: Optional[int],
    cwd: Optional[str] = None,
    fields: Iterable[str] = _DEFAULT_FIELDS,
''',
        '''    context_length: Optional[int],
    cwd: Optional[str] = None,
    provider: Optional[str] = None,
    usage_refresh_seconds: int = _DEFAULT_USAGE_CACHE_SECONDS,
    fields: Iterable[str] = _DEFAULT_FIELDS,
''',
        "extend format_runtime_footer signature",
    )
    text = replace_once(
        text,
        '''        elif field == "cwd":
            rel = _home_relative_cwd(cwd or os.environ.get("TERMINAL_CWD", ""))
''',
        '''        elif field == "usage_remaining":
            usage = _usage_remaining_footer(provider, usage_refresh_seconds)
            if usage:
                parts.append(usage)
        elif field == "cwd":
            rel = _home_relative_cwd(cwd or os.environ.get("TERMINAL_CWD", ""))
''',
        "add usage_remaining field",
    )
    text = replace_once(
        text,
        '''    context_length: Optional[int],
    cwd: Optional[str] = None,
) -> str:
    """Top-level entry point used by gateway/run.py.
''',
        '''    context_length: Optional[int],
    cwd: Optional[str] = None,
    provider: Optional[str] = None,
) -> str:
    """Top-level entry point used by gateway/run.py.
''',
        "extend build_footer_line signature",
    )
    text = replace_once(
        text,
        '''    cfg = resolve_footer_config(user_config, platform_key)
    if not cfg.get("enabled"):
        return ""
    return format_runtime_footer(
''',
        '''    cfg = resolve_footer_config(user_config, platform_key)
    if not cfg.get("enabled"):
        return ""
    configured_model = (user_config or {}).get("model") or {}
    configured_provider = configured_model.get("provider") if isinstance(configured_model, dict) else None
    return format_runtime_footer(
''',
        "add provider fallback",
    )
    text = replace_once(
        text,
        '''        context_length=context_length,
        cwd=cwd,
        fields=cfg.get("fields") or _DEFAULT_FIELDS,
''',
        '''        context_length=context_length,
        cwd=cwd,
        provider=provider or configured_provider,
        usage_refresh_seconds=cfg.get("usage_refresh_seconds", _DEFAULT_USAGE_CACHE_SECONDS),
        fields=cfg.get("fields") or _DEFAULT_FIELDS,
''',
        "pass provider and refresh interval",
    )
    text = replace_once(
        text,
        '''    resolved = {"enabled": False, "fields": list(_DEFAULT_FIELDS)}
''',
        '''    resolved = {
        "enabled": False,
        "fields": list(_DEFAULT_FIELDS),
        "usage_refresh_seconds": _DEFAULT_USAGE_CACHE_SECONDS,
    }
''',
        "add default refresh interval",
    )
    text = replace_once(
        text,
        '''        if isinstance(global_cfg.get("fields"), list) and global_cfg["fields"]:
            resolved["fields"] = [str(f) for f in global_cfg["fields"]]

    if platform_key:
''',
        '''        if isinstance(global_cfg.get("fields"), list) and global_cfg["fields"]:
            resolved["fields"] = [str(f) for f in global_cfg["fields"]]
        if "usage_refresh_seconds" in global_cfg:
            resolved["usage_refresh_seconds"] = global_cfg["usage_refresh_seconds"]

    if platform_key:
''',
        "read global refresh interval",
    )
    text = replace_once(
        text,
        '''                if isinstance(plat_footer.get("fields"), list) and plat_footer["fields"]:
                    resolved["fields"] = [str(f) for f in plat_footer["fields"]]

    return resolved
''',
        '''                if isinstance(plat_footer.get("fields"), list) and plat_footer["fields"]:
                    resolved["fields"] = [str(f) for f in plat_footer["fields"]]
                if "usage_refresh_seconds" in plat_footer:
                    resolved["usage_refresh_seconds"] = plat_footer["usage_refresh_seconds"]

    return resolved
''',
        "read platform refresh interval",
    )
    return text, True


def patch_run(text: str) -> tuple[str, bool]:
    marker = 'provider=agent_result.get("provider"),'
    if marker in text:
        return text, False
    old = '''                    context_length=agent_result.get("context_length") or None,
                    cwd=os.environ.get("TERMINAL_CWD", ""),
                )
'''
    new = '''                    context_length=agent_result.get("context_length") or None,
                    cwd=os.environ.get("TERMINAL_CWD", ""),
                    provider=agent_result.get("provider"),
                )
'''
    return replace_once(text, old, new, "pass provider from gateway result"), True


def write_preserving_mode(path: Path, content: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(content)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes-root", type=Path, default=Path("/opt/hermes"))
    parser.add_argument("--backup-dir", type=Path, default=Path.cwd() / "backups")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    root = args.hermes_root.resolve()
    targets: dict[Path, Callable[[str], tuple[str, bool]]] = {
        root / "gateway" / "runtime_footer.py": patch_footer,
        root / "gateway" / "run.py": patch_run,
    }
    for target in targets:
        if not target.is_file():
            raise PatchError(f"Hermes target not found: {target}")

    planned: dict[Path, tuple[str, str, bool]] = {}
    for target, transform in targets.items():
        before = target.read_text(encoding="utf-8")
        after, changed = transform(before)
        compile(after, str(target), "exec")
        planned[target] = (before, after, changed)

    changed_targets = [path for path, (_, _, changed) in planned.items() if changed]
    if not changed_targets:
        print("Already installed; no files changed.")
        return 0
    print("Planned changes:")
    for path in changed_targets:
        print(f"  - {path}")
    if args.dry_run:
        print("DRY RUN: source was validated; no files changed.")
        return 0

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = args.backup_dir / f"hermes-runtime-footer-usage-{stamp}"
    backup.mkdir(parents=True, exist_ok=False)
    manifest = {"package_version": PACKAGE_VERSION, "targets": []}
    for target, (before, after, changed) in planned.items():
        if not changed:
            continue
        backup_file = backup / target.name
        shutil.copy2(target, backup_file)
        manifest["targets"].append(
            {
                "target": str(target),
                "backup": str(backup_file),
                "before_sha256": hashlib.sha256(before.encode()).hexdigest(),
                "after_sha256": hashlib.sha256(after.encode()).hexdigest(),
            }
        )
    (backup / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    try:
        for target, (_, after, changed) in planned.items():
            if changed:
                write_preserving_mode(target, after)
        for item in manifest["targets"]:
            target = Path(item["target"])
            if sha256(target) != item["after_sha256"]:
                raise PatchError(f"post-write checksum mismatch: {target}")
    except Exception:
        for item in manifest["targets"]:
            shutil.copy2(item["backup"], item["target"])
        raise

    print(f"Installed. Rollback backup: {backup}")
    print("Next: add config_snippet.yaml to your Hermes config, restart the gateway, and verify one reply.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PatchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
