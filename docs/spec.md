# ToDo Manager — Specification

Vocabulary is defined in [CONTEXT.md](../CONTEXT.md). Authentication rationale is in [ADR 0001](adr/0001-token-only-auth-single-owner.md).

## Users, network, auth

- One Human owner using the web UI; any number of Agents using MCP, possibly from remote devices.
- Both the web UI and MCP are network-reachable and token-protected:
  - The Human signs in to the UI once with the Owner Token; a cookie keeps the session.
  - Each Agent has its own Agent Token, bound to a name at issue time and individually revocable. The name on every Activity comes from the token, never from the Agent's own claim.
- Tokens are stored only as hashes. The Owner Token is printed once on first start; `todo-manager reset-owner-token` issues a new one.
- No built-in TLS; deployments use Tailscale or a reverse proxy (documented).

## Structure and status

- Fixed three levels: Project → List → Task. Tasks have no sub-tasks and no dependencies; they are ordered within a List (move up / move down).
- A built-in `Inbox` Project receives Lists created without a Project. Projects have only an `archived` flag — no Deadline, no Retrospective.
- Task status: `open`, `in_progress`, `done`, `deferred` (reason required).
  - `in_progress` is a soft marker, not a lock: anyone may still change the Task, but the response notes "currently being worked on by X".
- List status: `open`, `done`, `abandoned` (reason required).
  - A List can become `done` only when every Task is `done` or `deferred`; otherwise the request is rejected with the remaining Tasks listed.
  - Completing the last Task never auto-completes the List; the Agent is prompted to write the Retrospective and close it.
  - A List with no Tasks can be marked `done` directly.
  - Tasks cannot be added to, or moved into, a List that is not `open`. Likewise a Task cannot be moved out of, reordered within, or (by an Agent) deleted from a List that is not `open`; the Human may still delete Tasks there.
- Progress = done ÷ (all Tasks − deferred), with the deferred count shown separately, e.g. `5/8 · 2 deferred`. Lists without Tasks show only their status.
- Reopen: `done`, `deferred` and `abandoned` items can return to `open`; the Retrospective is kept and stays editable. Each reopen is an Activity.
- Move: a Task moves to another `open` List, or a List moves to another Project. Identity and history are kept, a "moved from X" Activity is added, and a `deferred` Task becomes `open`.
- Delete: an Agent may delete only Tasks it created that are still `open`. All other deletion is done by the Human in the UI and is a hard delete.
- Deadline: optional, day precision, on Lists and Tasks. An unfinished item past its Deadline is shown as Overdue; nothing else happens automatically.
- Planned day: optional, day precision, on Lists only (`planned_day`). It is independent of the Deadline, which the Schedule never changes ([ADR 0002](adr/0002-planned-day-separate-from-deadline.md)). A List has at most one Planned day; only `open` Lists can be placed, moved or unplanned. It is kept when the List becomes `done` or `abandoned`, and Reopen restores it. It may be in the past or after the Deadline; this is flagged in the UI, never rejected. Placing, moving and unplanning are Activity actions `list.planned` and `list.unplanned`, with the Human as Actor.
- Created and completed timestamps are recorded automatically; every change is an append-only Activity (what, which Actor, when).

## Content

- Every List and Task has a Brief (written before work, optional) and a Retrospective (written after), both Markdown.
- An Agent marking a List `done` must supply a Retrospective. For Tasks it is encouraged, not required. The Human may skip it in the UI.
- Retrospective template (guidance in tool descriptions only, not validated): **Outcome**, **Deviations** (vs. the Brief, and why), **Lessons**, **Follow-ups**. Follow-ups are text only; nothing is created automatically. Each Follow-up is written as `Decision:` (a choice the Human must make, with a recommendation and the latest useful time), `Tracked as #N:` (work already on that List or Task), or `Note:` (anything else). A waiting Task stays open and records who or what it waits on, what is needed, and when to check again.

## MCP

- Streamable HTTP transport, bearer Agent Token, tools only (no resources or prompts).
- Tools:
  - Project: `list_projects`, `create_project`
  - List: `list_lists` (filter by Project and status), `get_list` (includes Tasks), `create_list` (may include Tasks), `update_list` (Brief, Deadline, Project), `complete_list` (Retrospective required), `abandon_list` (reason required), `reopen_list`
  - Task: `add_tasks` (append or insert at a position), `update_task`, `start_task`, `complete_task` (Retrospective optional), `defer_task` (reason required), `reopen_task`, `move_task`, `delete_task`
- Two workflow texts: the MCP `instructions` field (when to create a List, when to start / complete / defer / abandon, the Retrospective template, waiting-Task records, and the three Follow-up kinds), and a shorter Agent workflow text offered as a copyable snippet on the setup guide page (the standing rules for `AGENTS.md`: reuse the existing List when resuming, add Tasks when the scope expands, complete after verification, record a waiting Task, write Follow-ups as Decision / Tracked as / Note, report at the end). Per-tool usage lives in tool descriptions only.

## Web UI

Server-rendered (Jinja2 + HTMX). Overview and List detail poll every `poll_interval_seconds` (default 15) and refresh only the card area.

- **Overview**: `open` Lists only, grouped by Project, archived Projects hidden. Within a group, sorted by Deadline ascending with Overdue first and no-Deadline last. Each card shows Progress, Deadline, and which Tasks are `in_progress` and by whom.
- **History** (`/history`): closed Lists (`done` and `abandoned`) in two views sharing the same filters: Project, From and To (both endpoint dates included, matched against the local Closed day), and a toggle that hides `abandoned` Lists. The view is kept in the URL (`/history?view=gantt`); anything else is the Day list. Clicking a List shows its Brief, Retrospective, every Task with status and Retrospective, and the List's Activity.
  - **Day list** (default): groups Lists by Closed day, newest day first, with one heading per day and entries ordered by closing time, newest first. For a Done List, its Closed day is also its Finished day on the Calendar. Year and month headers mark the start of each period. `abandoned` Lists are shown greyed with their reason.
  - **Gantt**: the same Lists on one time axis, ordered by the start of their Work span (Lists without one by closing time), each followed by its Tasks in position order, collapsed until that row is opened. A List with no Tasks does not open. Stints are rebuilt from Activity: a Stint runs from `task.started` to the next `task.completed` or `task.deferred`, a `task.started` by another Actor, or the List's final close, and is labelled with the Actor who started it. A Task finished without a running Stint, and a List with no Stints, get a point marker instead. Stints follow a Task through a Move; deleted Tasks are not drawn. The axis covers whole local days from the earliest drawn start (never before From) to the latest Closed day; work that started before From, and point markers before From, are cut at the left edge and marked. Each Stint and Task marker is listed as text under the Task title with its Actor, times and outcome; colour repeats the outcome. `abandoned` Lists are greyed and show their reason, and List and Task rows link to their pages. Read-only, no JavaScript.
- **Schedule** (`/schedule`, web UI only, no MCP tools): a Backlog and a Calendar sharing one `view` (`week` or `month`) and one `date`, kept in the URL (`/schedule?view=month&date=2026-12-01`). Invalid values fall back to `week` and today. Weeks start on Monday.
  - Backlog groups `open` Lists in non-archived Projects by Deadline. Overdue Lists appear first, followed by Lists due within the displayed week or month. “Missed plans” shows Lists whose Planned day has passed and whose non-overdue Deadline falls outside that window. Lists without a Deadline appear last. Each List appears once, with a “Missed <date>” or “Planned <date>” mark when it has a Planned day. Within each group, cards are ordered by Deadline.
  - Calendar: each cell shows the count of `open` Lists on that day plus a muted done count. `open` Lists sit on their Planned day, while `done` Lists sit on their Finished day (the local day of `closed_at`, planned or not); `abandoned` and archived-Project Lists never do. Hover or focus opens a popover (titles cut at 28 characters, at most 5 lines, then `+N more`); clicking a cell goes to the day page. Touch devices have no hover, so a tap just follows the cell link.
  - Placing: drag a Backlog row onto a day cell (HTML5 drag). Each Backlog row also has a "Plan…" disclosure with a date field that plans the List without dragging (works on touch and keyboard). Dragging works only from Backlog rows; planned Lists remain listed there, so dragging again moves them. Dropping sends `POST /schedule/plan` (form fields `list_id`, `day` where blank means unplan, `view`, `date`, `next`); an HTMX request gets the refreshed fragment back, otherwise it redirects to `next` (a `/schedule` path) or `/schedule`. Polling does not interrupt a drag, close an open popover, or collapse an open "Plan…" disclosure.
  - Day page (`/schedule/day/YYYY-MM-DD`): that day's Lists grouped by Project (title link, Project, Deadline, status, Progress); `open` Lists have "Move to date" and "Unplan". Unplanning and moving to a date are done only here. The heading shows the date. A card whose Calendar day falls after its Deadline shows “Planned after Deadline” or “Finished after Deadline” according to its placement. An empty day shows “No Lists for this day”.
  - `GET /fragments/schedule` returns the Backlog and Calendar area for polling and updates.
- **Tokens**: issue and revoke Agent Tokens.
- **Setup guide**:
  - Issuing an Agent Token happens here; right after issue, every snippet contains the real token, with a warning that it cannot be shown again. On later visits snippets show `<YOUR_AGENT_TOKEN>`. The Tokens page's "Issue" action leads here.
  - Tabs for Cursor (`mcp.json`), Claude Code (`claude mcp add --transport http ... --header`), Codex CLI (`~/.codex/config.toml`) and generic JSON, each with a copy button. Claude Desktop is out of scope for now.
  - Server address picker with candidates: `public_url` (if set), the address the browser is using, every local interface IPv4 address and the hostname (via `psutil`), Tailscale IP and MagicDNS name (only if the `tailscale` CLI is found), and a custom input. Default: `public_url`, else the browser's address, else the first non-loopback address when the browser's address is loopback. The choice is remembered in browser localStorage, never written to the config file.
  - Warnings when the chosen address is loopback, or when the server listens only on loopback (`host = 127.0.0.1`), since remote Agents cannot connect.
  - The copyable Agent workflow text (for `AGENTS.md`, Cursor rules, `CLAUDE.md`).
- **Config**: read-only view of the effective configuration.

## Tech stack and operation

- Python, managed with `uv`. One FastAPI process serves both the UI and MCP (official MCP Python SDK). SQLite via SQLAlchemy.
- `todo-manager serve [--host] [--port] [--data-dir] [--config]`.
- Config file: TOML, default `<data-dir>/config.toml`, generated with comments on first start if missing. Keys: `host`, `port`, `public_url`, `poll_interval_seconds`. Tokens never go in the file.
  - `data_dir` is set only by `--data-dir` or `TODO_MANAGER_DATA_DIR` (default `~/.todo-manager`), because the config file itself lives inside it.
- Precedence: command-line flags > `TODO_MANAGER_*` environment variables > config file > defaults.
- Backup: copy the SQLite file.
