# Hermes Runtime Footer — Real Usage + Reset Date

Adds a compact trailing footer to [Hermes Agent](https://hermes-agent.nousresearch.com/):

```text
gpt-5.6-terra · 47% · Usage 94% · Aug 10
```

| Segment | Source |
|---|---|
| `gpt-5.6-terra` | Actual runtime model |
| `47%` | Actual context utilization |
| `Usage 94%` | Remaining account usage, calculated from provider telemetry |
| `Aug 10` | Real provider reset date (`reset_at`) |

The `Usage` field is optional and fail-open: a completed answer is never delayed or failed by quota telemetry. Values are cached for 300 seconds per provider. If no reliable account telemetry or reset date is available, that segment is omitted rather than invented.

For providers exposing multiple usage windows, the installer selects the window with the latest real reset date (normally Codex weekly usage) to keep the footer compact.

## Security properties

- No API keys, OAuth tokens, cookies, sessions, or chat messages are read or emitted by these scripts.
- `install.py` makes a rollback backup before changing code.
- Source transformations are **fail-closed**. If the expected Hermes source layout is not found exactly once, the installer exits without changing it.
- `uninstall.py` refuses to overwrite code modified after installation unless `--force` is explicit.
- No network calls are made by the installer/configurator.

## Compatibility

Tested against the Hermes Agent runtime-footer source layout available in August 2026. Hermes internals can change; always use `--dry-run` first. A failed preflight means the source should be reviewed and the patch adapted — do **not** weaken the safety checks.

The code patch survives gateway restarts, but a container/image recreation can replace `/opt/hermes`. For a durable deployment, bake this patch into a custom image or bind-mount the patched files.

## Install in Docker

> Run these commands on the Docker **host**. Replace `<container>` with the Hermes container name or ID. Running as root is needed only because `/opt/hermes` is normally root-owned.

```bash
# From this repository's directory:
docker cp . <container>:/tmp/hermes-runtime-footer-usage

# 1. Validate exact source compatibility; changes nothing.
docker exec -it -u 0 <container> \
  python3 /tmp/hermes-runtime-footer-usage/install.py \
  --hermes-root /opt/hermes \
  --backup-dir /opt/data/backups \
  --dry-run

# 2. Apply code patch and create a rollback backup.
docker exec -it -u 0 <container> \
  python3 /tmp/hermes-runtime-footer-usage/install.py \
  --hermes-root /opt/hermes \
  --backup-dir /opt/data/backups

# 3. Enable the field in Hermes config.
#    This creates a timestamped config backup, but PyYAML rewrites formatting/comments.
#    Add --telegram-cwd-marker to display a trailing /workspace marker only in Telegram.
docker exec -it -u 0 <container> \
  /opt/hermes/.venv/bin/python /tmp/hermes-runtime-footer-usage/configure.py \
  /opt/data/config.yaml
```

Restart the gateway using your normal supervisor or `/restart` in Telegram, then send a short message to verify the footer.

### Non-Docker install

```bash
python3 install.py --hermes-root /opt/hermes --backup-dir /opt/data/backups --dry-run
python3 install.py --hermes-root /opt/hermes --backup-dir /opt/data/backups
/opt/hermes/.venv/bin/python configure.py /opt/data/config.yaml
```

Use the actual Hermes root and config path for your installation.

## Manual config

If you do not want `configure.py` to rewrite YAML formatting, merge [`config_snippet.yaml`](config_snippet.yaml) into your Hermes config manually:

```yaml
display:
  runtime_footer:
    enabled: true
    fields:
      - model
      - context_pct
      - usage_remaining
    usage_refresh_seconds: 300
```

Important: `fields` must be a YAML list, **not** a quoted string such as `'[model, context_pct, usage_remaining]'`.

### Optional Telegram visual end marker

Telegram does not offer arbitrary text colours through its Bot API. Some Telegram clients render a leading-slash working directory such as `/workspace` in blue as a command-like entity. This package supports that effect as an explicit **Telegram-only** suffix:

```bash
/opt/hermes/.venv/bin/python configure.py /opt/data/config.yaml --telegram-cwd-marker
```

Or merge [`config_telegram_cwd_marker.yaml`](config_telegram_cwd_marker.yaml) after the base snippet. It produces a Telegram footer like:

```text
gpt-5.6-terra · 47% · Usage 94% · Aug 10 · /workspace
```

This is not a colour guarantee outside Telegram, and it intentionally does **not** become the global default. The marker exposes the agent's working directory; omit it if that path is sensitive.

## Rollback

`install.py` prints a backup directory, for example:

```text
/opt/data/backups/hermes-runtime-footer-usage-20260804T120000Z
```

Restore it with:

```bash
docker exec -it -u 0 <container> \
  python3 /tmp/hermes-runtime-footer-usage/uninstall.py \
  /opt/data/backups/hermes-runtime-footer-usage-20260804T120000Z
```

Then remove `usage_remaining` from `display.runtime_footer.fields` (or restore the config backup created by `configure.py`) and restart the gateway.

## What changes

- `gateway/runtime_footer.py`
  - adds a cached `usage_remaining` footer field;
  - calls existing local `agent.account_usage.fetch_account_usage` telemetry;
  - renders `Usage <remaining>% · <real reset date>`;
  - passes the configured provider as a fallback when a turn does not report one.
- `gateway/run.py`
  - passes the turn provider into runtime-footer rendering.

## Verification after install

```bash
# Confirm config shape
docker exec -it <container> python3 - <<'PY'
from pathlib import Path
import yaml
cfg = yaml.safe_load(Path('/opt/data/config.yaml').read_text())
print(cfg['display']['runtime_footer'])
PY

# Confirm code compiles without creating bytecode in the Hermes image
docker exec -it <container> python3 - <<'PY'
from pathlib import Path
for file in ('/opt/hermes/gateway/runtime_footer.py', '/opt/hermes/gateway/run.py'):
    compile(Path(file).read_text(), file, 'exec')
print('syntax OK')
PY
```

## License

[MIT](LICENSE)
