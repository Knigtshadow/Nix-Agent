# Nous Portal free-model sync for OpenCode

Keeps the `nous-portal` provider in `~/.config/opencode/opencode.json` up to date
with the free models exposed by the local Nous Portal proxy
(`http://127.0.0.1:8645/v1/models`, run by `hermes proxy --provider nous`).

On every check it:

1. Fetches the proxy's model list.
2. Selects models that are free (`pricing.prompt`/`completion` are `"0"` or the
   id ends in `:free`).
3. Merges any newly available free models into `providers["nous-portal"].models`
   (existing entries and their custom names/limits are never overwritten).
4. Writes the config atomically only when something changed, so OpenCode's
   hot-reload picks it up without a restart.
5. Logs to `sync.log`.

Existing manual edits to the config are preserved.

## Usage

`/sdcard` is mounted `noexec`, so invoke the shell scripts with `bash`.

```sh
# Check once now
python3 sync_free_models.py --once

# Run continuously (default: every 6 hours)
bash start.sh

# Stop it
bash stop.sh
```

Configuration via environment variables:

- `NOUS_FREE_SYNC_INTERVAL` — seconds between checks in daemon mode (default `21600`).
- `NOUS_MODELS_URL` — override the models endpoint.
- `OPENCODE_CONFIG` — override the config path (default `~/.config/opencode/opencode.json`).
- `NOUS_PROVIDER_KEY` — provider key to update (default `nous-portal`).

Example, check hourly:

```sh
NOUS_FREE_SYNC_INTERVAL=3600 ./start.sh
```

`start.sh` starts a detached background process. There is no cron/systemd on
this host, so the daemon uses its own schedule. If the host is rebooted, run
`bash start.sh` again (or add it to your shell/Termux boot script).
