# ToDo Manager

A task tracker for one Human and any number of AI Agents. Work is organised as Project → List → Task. Each List and Task has a Brief (written before work) and a Retrospective (written after), and every change is recorded as an Activity. The Human uses a web UI signed in with the Owner Token; Agents connect over MCP with their own Agent Tokens. See [CONTEXT.md](CONTEXT.md) for the vocabulary and [docs/spec.md](docs/spec.md) for the full specification.

The **Schedule** page (`/schedule`) offers a Backlog of Open Lists ordered by Deadline and a week/month Calendar. Dragging a List onto a day sets its Planned day, which is separate from the Deadline (see [ADR 0002](docs/adr/0002-planned-day-separate-from-deadline.md)). The Schedule is a web UI feature only and adds no MCP tools.

## Quick start

```powershell
uv sync
uv run todo-manager serve
```

To run with plain `python` without installing the project, install the dependencies listed in `pyproject.toml` into your environment (Python 3.11+), then point `PYTHONPATH` at `src`:

```powershell
$env:PYTHONPATH = "src"
python -m todo_manager.cli serve
```

Running `python src/todo_manager/cli.py` directly does not work because the package uses relative imports.

On the first start the Owner Token is printed once; store it. The web UI opens in your browser (pass `--no-browser` to skip that). Sign in, then open **Setup** to issue an Agent Token and copy the MCP configuration for your Agent.

## Configuration

`serve` flags: `--host`, `--port`, `--data-dir`, `--config`, `--public-url`, `--local-no-login`, `--no-browser`.

The config file is TOML, by default `<data-dir>/config.toml`; it is generated with comments on first start if missing. Keys:

| Key | Default | Meaning |
| --- | --- | --- |
| `host` | `"0.0.0.0"` | Address to listen on |
| `port` | `8866` | Port to listen on |
| `public_url` | unset | URL Agents use to reach the server, e.g. `https://todo.example.com` |
| `poll_interval_seconds` | `15` | How often open pages refresh |
| `local_no_login` | `false` | Let a [Local request](CONTEXT.md) use the web UI without signing in (see Security model) |

Unknown keys are rejected. Precedence: command-line flags > `TODO_MANAGER_*` environment variables (`TODO_MANAGER_HOST`, `TODO_MANAGER_PORT`, `TODO_MANAGER_PUBLIC_URL`, `TODO_MANAGER_POLL_INTERVAL_SECONDS`, `TODO_MANAGER_LOCAL_NO_LOGIN`, `TODO_MANAGER_CONFIG`) > config file > defaults.

After editing the file by hand, open the Config page to preview what a restart with the same flags and environment would load. Removing a key restores its default unless a flag or environment variable supplies its value. The page shows the running value beside each pending change and reports configuration errors that would prevent startup.

The data directory is set only by `--data-dir` or `TODO_MANAGER_DATA_DIR` (default `~/.todo-manager`), because the config file lives inside it. It holds `config.toml`, `todo.db` and `session_secret`.

## Reaching the server from other devices

The default `host` is `0.0.0.0`, so other devices can connect. Set `host = "127.0.0.1"` (or pass `--host 127.0.0.1`) to accept only this machine. There is no built-in TLS, so use one of:

- **Tailscale**: connect via the Tailscale IP or MagicDNS name. The Setup page lists them when the `tailscale` CLI is installed.
- **Reverse proxy with TLS**: proxy to the server and set `public_url` to the external URL.

Session cookies get the `Secure` flag only when the request scheme is `https`. `serve` starts uvicorn with its default proxy-header handling and has no flag for it: `X-Forwarded-Proto` is honoured only for connections from `127.0.0.1` or `::1`, or from addresses listed in the `FORWARDED_ALLOW_IPS` environment variable (read by uvicorn). So the proxy should run on the same host and send `X-Forwarded-Proto: https`, or you set `FORWARDED_ALLOW_IPS` to the proxy's address. Otherwise sign-in still works but the cookie is not marked `Secure`.

## Security model

- The Owner Token signs the Human in to the web UI; each Agent has its own Agent Token, bound to a name and individually revocable.
- With `local_no_login` on, a Local request (TCP peer is loopback and no `X-Forwarded-For`, `Forwarded` or `X-Forwarded-Host` header) is signed in automatically; CSRF checks still apply. It affects the web UI only; `/mcp` always needs an Agent Token. Anyone who can make direct connections from this machine, including other local programs and users, gets Human access. The Config page can toggle it and the change applies to new requests immediately; turning it off does not end browser sessions already signed in this way (run `reset-owner-token` to invalidate them).
- Tokens are stored only as SHA-256 hashes. Plaintext is shown once, when issued.
- `uv run todo-manager reset-owner-token [--data-dir] [--config]` issues a new Owner Token, which also invalidates existing browser sessions.
- Session cookies and CSRF tokens are signed with the key in `<data-dir>/session_secret`. Deleting it generates a new key and signs everyone out.
- Logging out only clears the browser cookie; it does not revoke anything server-side.

## Backup

Copy `todo.db` from the data directory. The database uses SQLite WAL mode, so stop the server first, or also copy `todo.db-wal` and `todo.db-shm` if they exist. Optionally copy `session_secret`; without it, the Human has to sign in again after a restore.

Databases created before the Schedule existed are upgraded automatically: a `planned_day` column is added to Lists on start.

## MCP

The endpoint is exactly `/mcp` (no trailing slash; any other path outside the web UI returns 404), using Streamable HTTP with `Authorization: Bearer <Agent Token>`. Only tools are advertised, no resources or prompts:

- Project: `list_projects`, `create_project`
- List: `list_lists`, `get_list`, `create_list`, `update_list`, `complete_list`, `abandon_list`, `reopen_list`
- Task: `add_tasks`, `update_task`, `start_task`, `complete_task`, `defer_task`, `reopen_task`, `move_task`, `delete_task`

## Development

```powershell
uv run pytest -q
```
