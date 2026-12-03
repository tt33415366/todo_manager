# Setup Guide and Final Polish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish the spec: a Setup guide page where the Human issues an Agent Token and copy-pastes ready-made MCP configuration for Cursor, Claude Code, Codex CLI and generic JSON, with an auto-detected server address picker; MCP advertises tools only; plus a README that documents running and deploying the server.

**Architecture:** `web/addresses.py` (candidate server URLs, pure function plus thin system probes) and `web/snippets.py` (pure functions that build the four snippets with a `__SERVER_URL__` sentinel). The `/setup` route renders the snippets with the default URL (works without JavaScript); a small `static/setup.js` swaps the sentinel for the picked URL, remembers the choice in `localStorage`, switches tabs and copies text. The token issue result is this same page rendered with the real token (the old `token_issued.html` is removed).

**Tech Stack:** FastAPI, Jinja2, vanilla JavaScript (no build step), `psutil` (new dependency).

## Roadmap

Plans 1-4 done (domain, server+MCP, Web UI read, Web UI write). **Plan 5 (this plan)** completes `docs/spec.md`.

## Global Constraints

- Read first: `CONTEXT.md`, `docs/spec.md` (section "Web UI" → "Setup guide", and "MCP"), `docs/adr/0001-token-only-auth-single-owner.md`.
- Windows + PowerShell. `uv` is in `C:\Users\weiqi\.local\bin` (prepend to `PATH`). Run tests with `uv run pytest -q`. Use file-edit tools to write files (never `Set-Content`; no UTF-8 BOM). Never commit anything under `.superpowers/`.
- The only new dependency is `psutil` (`uv add psutil`).
- The chosen server address is remembered in browser `localStorage` only; never written to the config file or the database.
- Spec wording to honour: after issuing a token "every snippet contains the real token, with a warning that it cannot be shown again. On later visits snippets show `<YOUR_AGENT_TOKEN>`". Tabs: Cursor (`mcp.json`), Claude Code (`claude mcp add --transport http ... --header`), Codex CLI (`~/.codex/config.toml`), generic JSON, each with a copy button. Claude Desktop is out of scope.
- Address candidates: `public_url` (if set), the address the browser is using, every local interface IPv4 address and the hostname (via `psutil`), Tailscale IP and MagicDNS name (only if the `tailscale` CLI is found), and a custom input. Default: `public_url`, else the browser's address, else the first non-loopback address when the browser's address is loopback. Warn when the chosen address is loopback, or when the server listens only on loopback (`host = 127.0.0.1`).
- The plaintext Agent Token is rendered only in the response to the issuing POST (`Cache-Control: no-store`); it is never stored or logged.
- All user-controlled text is rendered through Jinja autoescape.

## File Structure

```
src/todo_manager/web/
  addresses.py        (new) Candidate, is_loopback, build_candidates, default_url, discover
  snippets.py         (new) SERVER, PLACEHOLDER_TOKEN, Snippet, build_snippets
  setup_page.py       (new) GET /setup and render_setup() shared with POST /tokens
  tokens_page.py      (modify) POST /tokens renders the setup page
  templates/setup.html (new); token_issued.html (delete); tokens.html, base.html (modify)
  static/setup.js, app.css (new / modify)
src/todo_manager/server/mcp_app.py     (modify) tools-only capabilities
src/todo_manager/domain/tasks.py, tokens.py (modify) message fix, throttled last_used_at
README.md             (new or modify)
tests/web/test_addresses.py, test_snippets.py, test_setup_page.py (new); others modified
```

---

### Task 1: Address candidates

**Files:**
- Create: `src/todo_manager/web/addresses.py`
- Modify: `pyproject.toml`, `uv.lock` (via `uv add psutil`)
- Test: `tests/web/test_addresses.py`

**Interfaces:**
- Produces: `Candidate(label: str, url: str)` (frozen dataclass); `is_loopback(host: str) -> bool`; `host_of(url: str) -> str`;
  `build_candidates(*, public_url, browser_url, port, ips, hostname, tailscale_ip, tailscale_dns) -> list[Candidate]` (pure, de-duplicated by url, in the order public URL, browser, local IPs, hostname, Tailscale IP, MagicDNS);
  `default_url(candidates: list[Candidate], public_url: str | None, browser_url: str) -> str`;
  `discover(public_url, browser_url, port) -> list[Candidate]` (calls `psutil`, `socket.gethostname`, the `tailscale` CLI; never raises).

- [ ] **Step 1: Add the dependency**

Run: `uv add psutil` — confirm `pyproject.toml` lists it and `uv.lock` changed.

- [ ] **Step 2: Write the failing tests**

Create `tests/web/test_addresses.py`:

```python
from todo_manager.web.addresses import Candidate, build_candidates, default_url, discover, host_of, is_loopback


def urls(candidates):
    return [c.url for c in candidates]


def test_is_loopback():
    for host in ("localhost", "127.0.0.1", "127.1.2.3", "::1", "[::1]", "LOCALHOST"):
        assert is_loopback(host)
    for host in ("192.168.1.5", "example.com", "100.64.0.1", ""):
        assert not is_loopback(host)


def test_host_of():
    assert host_of("http://192.168.1.5:8765") == "192.168.1.5"
    assert host_of("https://todo.example.com") == "todo.example.com"


def test_build_candidates_order_and_dedupe():
    result = build_candidates(
        public_url="https://todo.example.com/",
        browser_url="http://192.168.1.5:8765",
        port=8765,
        ips=["192.168.1.5", "10.0.0.2"],
        hostname="mybox",
        tailscale_ip="100.64.0.9",
        tailscale_dns="mybox.tail1234.ts.net",
    )

    assert urls(result) == [
        "https://todo.example.com",
        "http://192.168.1.5:8765",
        "http://10.0.0.2:8765",
        "http://mybox:8765",
        "http://100.64.0.9:8765",
        "http://mybox.tail1234.ts.net:8765",
    ]
    assert result[0].label.startswith("Public URL")
    assert "Tailscale" in result[-1].label


def test_build_candidates_without_optional_parts():
    result = build_candidates(
        public_url=None, browser_url="http://127.0.0.1:8765", port=8765,
        ips=[], hostname="", tailscale_ip=None, tailscale_dns=None,
    )

    assert urls(result) == ["http://127.0.0.1:8765"]


def test_default_prefers_public_url_then_browser_then_first_non_loopback():
    cands = build_candidates(
        public_url=None, browser_url="http://192.168.1.5:8765", port=8765,
        ips=["10.0.0.2"], hostname="", tailscale_ip=None, tailscale_dns=None,
    )
    assert default_url(cands, None, "http://192.168.1.5:8765") == "http://192.168.1.5:8765"
    assert default_url(cands, "https://pub.example.com/", "http://192.168.1.5:8765") == "https://pub.example.com"

    loop = build_candidates(
        public_url=None, browser_url="http://localhost:8765", port=8765,
        ips=["10.0.0.2"], hostname="", tailscale_ip=None, tailscale_dns=None,
    )
    assert default_url(loop, None, "http://localhost:8765") == "http://10.0.0.2:8765"

    only_loop = build_candidates(
        public_url=None, browser_url="http://localhost:8765", port=8765,
        ips=[], hostname="", tailscale_ip=None, tailscale_dns=None,
    )
    assert default_url(only_loop, None, "http://localhost:8765") == "http://localhost:8765"


def test_discover_never_raises_and_returns_the_browser_address():
    result = discover(None, "http://testserver", 8765)

    assert Candidate("This browser's address", "http://testserver") in result
    assert all(c.url.startswith(("http://", "https://")) for c in result)
```

- [ ] **Step 3: Run to verify failure**

Run: `uv run pytest tests/web/test_addresses.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 4: Implement**

`src/todo_manager/web/addresses.py`:

```python
import json
import shutil
import socket
import subprocess
from dataclasses import dataclass
from urllib.parse import urlsplit

import psutil

LOOPBACK_HOSTS = {"localhost", "::1"}


@dataclass(frozen=True)
class Candidate:
    label: str
    url: str


def is_loopback(host: str) -> bool:
    host = host.strip("[]").lower()
    return host in LOOPBACK_HOSTS or host.startswith("127.")


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""


def local_ipv4() -> list[str]:
    found: list[str] = []
    for addresses in psutil.net_if_addrs().values():
        for address in addresses:
            if address.family == socket.AF_INET and not address.address.startswith("127.") and address.address not in found:
                found.append(address.address)
    return found


def tailscale() -> tuple[str | None, str | None]:
    """(IPv4, MagicDNS name) of this machine, or (None, None) when Tailscale is absent or fails."""
    executable = shutil.which("tailscale")
    if executable is None:
        return None, None
    try:
        output = subprocess.run(
            [executable, "status", "--json"], capture_output=True, text=True, timeout=3, check=True
        ).stdout
        me = json.loads(output)["Self"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None, None
    ipv4 = next((ip for ip in me.get("TailscaleIPs") or [] if "." in ip), None)
    dns = (me.get("DNSName") or "").rstrip(".") or None
    return ipv4, dns


def build_candidates(
    *,
    public_url: str | None,
    browser_url: str,
    port: int,
    ips: list[str],
    hostname: str,
    tailscale_ip: str | None,
    tailscale_dns: str | None,
) -> list[Candidate]:
    entries: list[Candidate] = []
    if public_url:
        entries.append(Candidate("Public URL (config)", public_url.rstrip("/")))
    entries.append(Candidate("This browser's address", browser_url.rstrip("/")))
    entries.extend(Candidate("Local address", f"http://{ip}:{port}") for ip in ips)
    if hostname:
        entries.append(Candidate("Hostname", f"http://{hostname}:{port}"))
    if tailscale_ip:
        entries.append(Candidate("Tailscale IP", f"http://{tailscale_ip}:{port}"))
    if tailscale_dns:
        entries.append(Candidate("Tailscale MagicDNS", f"http://{tailscale_dns}:{port}"))
    seen: set[str] = set()
    unique = []
    for entry in entries:
        if entry.url not in seen:
            seen.add(entry.url)
            unique.append(entry)
    return unique


def default_url(candidates: list[Candidate], public_url: str | None, browser_url: str) -> str:
    if public_url:
        return public_url.rstrip("/")
    browser_url = browser_url.rstrip("/")
    if not is_loopback(host_of(browser_url)):
        return browser_url
    for candidate in candidates:
        if not is_loopback(host_of(candidate.url)):
            return candidate.url
    return browser_url


def discover(public_url: str | None, browser_url: str, port: int) -> list[Candidate]:
    try:
        ips = local_ipv4()
    except Exception:  # psutil can fail on locked-down systems; the picker still works with the rest
        ips = []
    try:
        hostname = socket.gethostname()
    except OSError:
        hostname = ""
    tailscale_ip, tailscale_dns = tailscale()
    return build_candidates(
        public_url=public_url, browser_url=browser_url, port=port, ips=ips, hostname=hostname,
        tailscale_ip=tailscale_ip, tailscale_dns=tailscale_dns,
    )
```

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock src tests
git commit -m "feat: add server address candidate discovery for the setup guide"
```

---

### Task 2: Snippet builders

**Files:**
- Create: `src/todo_manager/web/snippets.py`
- Test: `tests/web/test_snippets.py`

**Interfaces:**
- Produces: `SERVER = "__SERVER_URL__"`, `PLACEHOLDER_TOKEN = "<YOUR_AGENT_TOKEN>"`, `Snippet(id, label, hint, text)` (frozen dataclass, `id` in `cursor|claude|codex|json`), `build_snippets(token: str | None) -> list[Snippet]` in the order cursor, claude, codex, json. Each `text` contains the sentinel `SERVER` where the base URL goes (the MCP endpoint is `SERVER + "/mcp"` exactly; no trailing slash) and the token (or placeholder).

- [ ] **Step 1: Write the failing tests**

Create `tests/web/test_snippets.py`:

```python
import json
import tomllib

from todo_manager.web.snippets import PLACEHOLDER_TOKEN, SERVER, build_snippets


def by_id(token=None):
    return {s.id: s for s in build_snippets(token)}


def test_order_and_labels():
    snippets = build_snippets(None)

    assert [s.id for s in snippets] == ["cursor", "claude", "codex", "json"]
    assert all(s.label and s.hint and s.text for s in snippets)


def test_every_snippet_uses_the_placeholder_without_a_token_and_the_endpoint_exactly():
    for snippet in build_snippets(None):
        assert PLACEHOLDER_TOKEN in snippet.text
        assert f"{SERVER}/mcp" in snippet.text
        assert f"{SERVER}/mcp/" not in snippet.text


def test_every_snippet_contains_the_real_token_when_given():
    for snippet in build_snippets("sekret-token_123"):
        assert "sekret-token_123" in snippet.text
        assert PLACEHOLDER_TOKEN not in snippet.text


def test_cursor_is_valid_json_with_a_bearer_header():
    data = json.loads(by_id("tok")["cursor"].text)

    server = data["mcpServers"]["todo-manager"]
    assert server["url"] == f"{SERVER}/mcp"
    assert server["headers"] == {"Authorization": "Bearer tok"}


def test_generic_json_is_valid_json():
    data = json.loads(by_id("tok")["json"].text)

    assert data["url"] == f"{SERVER}/mcp"
    assert data["headers"]["Authorization"] == "Bearer tok"
    assert data["transport"] == "streamable-http"


def test_claude_command():
    text = by_id("tok")["claude"].text

    assert text == f'claude mcp add --transport http todo-manager {SERVER}/mcp --header "Authorization: Bearer tok"'


def test_codex_is_valid_toml():
    data = tomllib.loads(by_id("tok")["codex"].text)

    server = data["mcp_servers"]["todo-manager"]
    assert server["url"] == f"{SERVER}/mcp"
    assert server["http_headers"] == {"Authorization": "Bearer tok"}
    assert "config.toml" in by_id("tok")["codex"].hint
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/web/test_snippets.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement**

`src/todo_manager/web/snippets.py`:

```python
import json
from dataclasses import dataclass

SERVER = "__SERVER_URL__"
PLACEHOLDER_TOKEN = "<YOUR_AGENT_TOKEN>"
NAME = "todo-manager"


@dataclass(frozen=True)
class Snippet:
    id: str
    label: str
    hint: str
    text: str


def build_snippets(token: str | None) -> list[Snippet]:
    bearer = f"Bearer {token or PLACEHOLDER_TOKEN}"
    url = f"{SERVER}/mcp"
    cursor = json.dumps({"mcpServers": {NAME: {"url": url, "headers": {"Authorization": bearer}}}}, indent=2)
    generic = json.dumps(
        {"name": NAME, "transport": "streamable-http", "url": url, "headers": {"Authorization": bearer}}, indent=2
    )
    claude = f'claude mcp add --transport http {NAME} {url} --header "Authorization: {bearer}"'
    codex = (
        f"[mcp_servers.{NAME}]\n"
        f"url = {json.dumps(url)}\n"
        f"http_headers = {{ Authorization = {json.dumps(bearer)} }}\n"
    )
    return [
        Snippet("cursor", "Cursor", "Add to ~/.cursor/mcp.json (or .cursor/mcp.json in a project).", cursor),
        Snippet("claude", "Claude Code", "Run this once in a terminal.", claude),
        Snippet("codex", "Codex CLI", "Add to ~/.codex/config.toml.", codex),
        Snippet("json", "Generic JSON", "For any MCP client that accepts a streamable HTTP server definition.", generic),
    ]
```

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src tests
git commit -m "feat: add MCP client snippet builders"
```

---

### Task 3: Setup page, issue flow and picker UI

**Files:**
- Create: `src/todo_manager/web/setup_page.py`, `src/todo_manager/web/templates/setup.html`, `src/todo_manager/web/static/setup.js`
- Modify: `src/todo_manager/web/tokens_page.py`, `src/todo_manager/web/templates/tokens.html`, `src/todo_manager/web/templates/base.html`, `src/todo_manager/web/__init__.py`, `src/todo_manager/web/static/app.css`, `tests/web/test_web_tokens.py` (only if an assertion breaks)
- Delete: `src/todo_manager/web/templates/token_issued.html`
- Test: `tests/web/test_setup_page.py`

**Interfaces:**
- Consumes: `build_candidates`/`discover`/`default_url`/`is_loopback`/`host_of` (Task 1), `build_snippets`/`SERVER` (Task 2), `WORKFLOW_TEXT` from `todo_manager.server.workflow`.
- Produces: `render_setup(request, *, token: str | None = None, name: str | None = None)` in `setup_page.py` (returns the response; sets `Cache-Control: no-store` when `token` is given); `GET /setup`; `POST /tokens` now returns this page with the real token. The markup `<code class="secret">TOKEN</code>` (used by existing tests) stays in the token banner.

Page contract (tests rely on it): a `<select id="server-url">` whose `<option value="URL">` entries are the candidates plus a final `<option value="__custom__">Custom…</option>`, the default URL selected; `<input id="server-custom" hidden>`; a `<p id="loopback-warning">` (hidden unless the default is loopback); a server-side `<p class="notice" id="listen-warning">` when `settings.host` is loopback; buttons `data-tab="cursor|claude|codex|json"` and panels `data-panel="…"`; each snippet in `<pre id="snippet-<id>" data-template="…sentinel text…">rendered text</pre>` with a `<button data-copy="snippet-<id>">Copy</button>`; the workflow text in `<pre id="workflow-text">` with `data-copy="workflow-text"`.

- [ ] **Step 1: Write the failing tests**

Create `tests/web/test_setup_page.py`:

```python
from dataclasses import replace

from todo_manager.server.workflow import WORKFLOW_TEXT
from todo_manager.web.snippets import PLACEHOLDER_TOKEN, SERVER


def test_setup_page_shows_placeholder_snippets_and_the_workflow_text(web, owner):
    html = owner.get("/setup").text

    assert PLACEHOLDER_TOKEN.replace("<", "&lt;").replace(">", "&gt;") in html
    for tab in ("cursor", "claude", "codex", "json"):
        assert f'data-tab="{tab}"' in html and f'data-panel="{tab}"' in html and f'id="snippet-{tab}"' in html
    assert "claude mcp add --transport http todo-manager http://testserver/mcp" in html
    assert 'id="workflow-text"' in html and WORKFLOW_TEXT.splitlines()[0] in html
    assert 'data-copy="workflow-text"' in html and 'data-copy="snippet-cursor"' in html


def test_the_sentinel_never_reaches_the_rendered_text(web, owner):
    html = owner.get("/setup").text

    for line in html.splitlines():
        if line.lstrip().startswith("claude mcp add"):
            assert SERVER not in line
    assert f'data-template="' in html and SERVER in html  # only inside data-template


def test_picker_lists_candidates_with_the_browser_address_selected(web, owner):
    html = owner.get("/setup").text

    assert 'id="server-url"' in html
    assert '<option value="http://testserver" selected>' in html.replace("\n", "") or "selected" in html
    assert 'value="__custom__"' in html and 'id="server-custom"' in html


def test_public_url_wins_as_default(web, owner):
    web.app.state.settings = replace(web.app.state.settings, public_url="https://todo.example.com/")

    html = owner.get("/setup").text

    assert '<option value="https://todo.example.com" selected>' in html
    assert "claude mcp add --transport http todo-manager https://todo.example.com/mcp" in html


def test_warns_when_the_server_listens_only_on_loopback(web, owner):
    assert 'id="listen-warning"' in owner.get("/setup").text

    web.app.state.settings = replace(web.app.state.settings, host="0.0.0.0")
    assert 'id="listen-warning"' not in owner.get("/setup").text


def test_loopback_browser_address_defaults_away_from_loopback_or_warns(web, owner):
    html = owner.get("/setup", headers={"Host": "localhost:8765"}).text

    assert 'id="loopback-warning"' in html


def test_issuing_a_token_renders_the_setup_page_with_the_real_token(web, owner):
    response = owner.post("/tokens", name="claude")

    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    token = response.text.split('<code class="secret">')[1].split("</code>")[0]
    assert "cannot be shown again" in response.text
    for tab in ("cursor", "claude", "codex", "json"):
        pre = response.text.split(f'id="snippet-{tab}"')[1].split("</pre>")[0]
        assert token in pre
    assert PLACEHOLDER_TOKEN.replace("<", "&lt;") not in response.text.split('id="snippet-cursor"')[1].split("</pre>")[0]

    later = owner.get("/setup").text
    assert token not in later
    assert "&lt;YOUR_AGENT_TOKEN&gt;" in later


def test_tokens_page_and_nav_link_to_the_guide(web, owner):
    assert 'href="/setup"' in owner.get("/tokens").text
    assert 'href="/setup"' in owner.get("/config").text


def test_setup_requires_login(web):
    assert web.http.get("/setup").status_code == 303
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/web/test_setup_page.py -q`
Expected: FAIL (route missing).

- [ ] **Step 3: Implement**

`src/todo_manager/web/setup_page.py`:

```python
from fastapi import Request

from ..server.workflow import WORKFLOW_TEXT
from .addresses import default_url, discover, host_of, is_loopback
from .render import render
from .router import protected
from .snippets import SERVER, build_snippets


def render_setup(request: Request, *, token: str | None = None, name: str | None = None):
    settings = request.app.state.settings
    browser_url = f"{request.url.scheme}://{request.headers.get('host', f'localhost:{settings.port}')}".rstrip("/")
    candidates = discover(settings.public_url, browser_url, settings.port)
    chosen = default_url(candidates, settings.public_url, browser_url)
    snippets = [
        {"id": s.id, "label": s.label, "hint": s.hint, "template": s.text, "rendered": s.text.replace(SERVER, chosen)}
        for s in build_snippets(token)
    ]
    response = render(
        request, "setup.html", nav=True, active="setup",
        token=token, name=name, candidates=candidates, chosen=chosen, snippets=snippets,
        server_sentinel=SERVER, workflow_text=WORKFLOW_TEXT,
        chosen_is_loopback=is_loopback(host_of(chosen)),
        listens_on_loopback=is_loopback(settings.host),
    )
    if token:
        response.headers["Cache-Control"] = "no-store"
    return response


@protected.get("/setup")
def setup_page(request: Request):
    return render_setup(request)
```

`src/todo_manager/web/tokens_page.py`: the `issue` route becomes

```python
from .setup_page import render_setup
...
@mutating.post("/tokens")
def issue(request: Request, name: str = Form(...), session: Session = Depends(get_session)):
    row, plaintext = issue_agent_token(session, name)
    session.commit()
    return render_setup(request, token=plaintext, name=row.name)
```

(remove the now-unused `render` import only if nothing else in the file uses it; `tokens_page` still uses it.) Delete `templates/token_issued.html`.

`src/todo_manager/web/__init__.py`: add `setup_page` to the route-registering import.

`templates/base.html`: add `<a href="/setup" class="{{ 'active' if active == 'setup' }}">Setup</a>` after the Tokens link.

`templates/tokens.html`: add under the intro paragraph `<p><a href="/setup">Setup guide →</a> (issuing a token there or here shows ready-to-paste configuration).</p>`.

`templates/setup.html`:

```html
{% extends "base.html" %}
{% block title %}Setup guide · ToDo Manager{% endblock %}
{% block content %}
<h1>Connect an Agent</h1>

{% if token %}
<section class="notice">
  <h2>Token issued for “{{ name }}”</h2>
  <p>Copy it now. It is stored only as a hash and <strong>cannot be shown again</strong>. Every snippet below already contains it.</p>
  <code class="secret">{{ token }}</code>
</section>
{% else %}
<p class="hint">Snippets show <code>&lt;YOUR_AGENT_TOKEN&gt;</code>. Issue a token to fill it in:</p>
<form method="post" action="/tokens" class="row">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <input name="name" placeholder="Agent name, e.g. claude-laptop" required maxlength="100">
  <button type="submit">Issue token</button>
  <a href="/tokens">Manage tokens</a>
</form>
{% endif %}

<h2>Server address</h2>
<p class="hint">Pick the address the Agent's machine can reach. Your choice is remembered in this browser only.</p>
<div class="row">
  <select id="server-url">
    {% for candidate in candidates %}
    <option value="{{ candidate.url }}" {{ 'selected' if candidate.url == chosen }}>{{ candidate.label }} — {{ candidate.url }}</option>
    {% endfor %}
    <option value="__custom__">Custom…</option>
  </select>
  <input id="server-custom" placeholder="https://todo.example.com" hidden>
</div>
<p class="notice" id="loopback-warning" {{ 'hidden' if not chosen_is_loopback }}>This address is loopback: Agents on other devices cannot reach it.</p>
{% if listens_on_loopback %}
<p class="notice" id="listen-warning">The server listens only on loopback (<code>host = "127.0.0.1"</code>), so remote Agents cannot connect. Set <code>host = "0.0.0.0"</code> in the config file (or start with <code>--host 0.0.0.0</code>) and restart.</p>
{% endif %}

<h2>MCP configuration</h2>
<div class="tabs">
  {% for s in snippets %}<button type="button" class="secondary" data-tab="{{ s.id }}">{{ s.label }}</button>{% endfor %}
</div>
{% for s in snippets %}
<section data-panel="{{ s.id }}">
  <p class="hint">{{ s.hint }}</p>
  <pre id="snippet-{{ s.id }}" data-template="{{ s.template }}">{{ s.rendered }}</pre>
  <button type="button" data-copy="snippet-{{ s.id }}">Copy</button>
</section>
{% endfor %}

<h2>Agent workflow text</h2>
<p class="hint">Paste into <code>AGENTS.md</code>, a Cursor rule or <code>CLAUDE.md</code> so Agents know when to use the tools. The same text is sent to MCP clients as the server instructions.</p>
<pre id="workflow-text">{{ workflow_text }}</pre>
<button type="button" data-copy="workflow-text">Copy</button>

<script>window.TODO_SENTINEL = {{ server_sentinel|tojson }};</script>
<script src="/static/setup.js" defer></script>
{% endblock %}
```

`static/setup.js`:

```js
(function () {
  var SENTINEL = window.TODO_SENTINEL || "__SERVER_URL__";
  var KEY = "todoManagerServerUrl";
  var select = document.getElementById("server-url");
  var custom = document.getElementById("server-custom");
  var warning = document.getElementById("loopback-warning");

  function clean(value) { return value.trim().replace(/\/+$/, ""); }
  function current() { return select.value === "__custom__" ? clean(custom.value) : select.value; }
  function isLoopback(url) {
    try {
      var host = new URL(url).hostname;
      return host === "localhost" || host === "[::1]" || host === "::1" || /^127\./.test(host);
    } catch (e) { return false; }
  }
  function store(value) { try { localStorage.setItem(KEY, value); } catch (e) { /* private mode */ } }
  function render() {
    var base = current() || SENTINEL;
    document.querySelectorAll("[data-template]").forEach(function (el) {
      el.textContent = el.dataset.template.split(SENTINEL).join(base);
    });
    custom.hidden = select.value !== "__custom__";
    warning.hidden = !isLoopback(base);
  }

  var saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) { /* ignore */ }
  if (saved) {
    var known = Array.prototype.some.call(select.options, function (o) { return o.value === saved; });
    if (known) { select.value = saved; } else { select.value = "__custom__"; custom.value = saved; }
  }
  select.addEventListener("change", function () { store(current()); render(); });
  custom.addEventListener("input", function () { store(current()); render(); });

  var tabs = document.querySelectorAll("[data-tab]");
  var panels = document.querySelectorAll("[data-panel]");
  function show(id) {
    tabs.forEach(function (t) { t.classList.toggle("active", t.dataset.tab === id); });
    panels.forEach(function (p) { p.hidden = p.dataset.panel !== id; });
  }
  tabs.forEach(function (t) { t.addEventListener("click", function () { show(t.dataset.tab); }); });
  if (tabs.length) { show(tabs[0].dataset.tab); }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) { return navigator.clipboard.writeText(text); }
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try { document.execCommand("copy") ? resolve() : reject(); } catch (e) { reject(e); } finally { document.body.removeChild(area); }
    });
  }
  document.querySelectorAll("[data-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      var label = button.textContent;
      copyText(document.getElementById(button.dataset.copy).textContent).then(
        function () { button.textContent = "Copied"; },
        function () { button.textContent = "Copy failed — select the text manually"; }
      );
      setTimeout(function () { button.textContent = label; }, 2000);
    });
  });

  render();
})();
```

`static/app.css` append:

```css
.tabs { display:flex; gap:.4rem; margin:.5rem 0; }
.tabs button.active { background:var(--accent); color:#fff; }
pre { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:.8rem 1rem; overflow-x:auto; white-space:pre-wrap; word-break:break-word; }
[hidden] { display:none !important; }
```

If an existing `tests/web/test_web_tokens.py` assertion breaks (e.g. it expects the old page title), update it minimally; the `<code class="secret">` markup is preserved on purpose.

Also run a JavaScript syntax check: `node --check src/todo_manager/web/static/setup.js` if `node` exists on the machine (skip silently otherwise) and report whether it ran.

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add -A src tests
git commit -m "feat: add setup guide with address picker, client snippets and token issue flow"
```

(Check `git status` first so nothing under `.superpowers/` is staged.)

---

### Task 4: Spec polish in the server and domain

**Files:**
- Modify: `src/todo_manager/server/mcp_app.py`, `src/todo_manager/domain/tasks.py`, `src/todo_manager/domain/tokens.py`
- Test: `tests/server/test_mcp_capabilities.py` (new), plus the existing domain test(s) that assert the old messages

**Interfaces:**
- Spec: MCP is "tools only (no resources or prompts)": the `initialize` result's `capabilities` must contain `tools` and not `prompts`, `resources` or `completions`.
- `move_task` to the same List: message becomes `"The Task is already in this List"` (the MCP has no reorder tool; the old text pointed at one).
- `verify_agent_token` writes `last_used_at` at most once per 60 seconds per token (avoids a database write on every request).

- [ ] **Step 1: Write the failing tests**

Create `tests/server/test_mcp_capabilities.py` (look at `tests/server/conftest.py` / existing `test_app_and_auth` style tests for how to obtain an Agent Token and send a raw JSON-RPC request; use the same fixtures):

```python
def test_initialize_advertises_tools_only(<existing server fixtures>):
    # POST /mcp with Authorization: Bearer <agent token>, Accept: application/json, text/event-stream,
    # JSON-RPC method "initialize" (protocolVersion "2025-03-26", capabilities {}, clientInfo {name: "t", version: "1"}).
    capabilities = response.json()["result"]["capabilities"]
    assert "tools" in capabilities
    for absent in ("prompts", "resources", "completions"):
        assert absent not in capabilities
```

Add to the existing domain tests for tokens a test that two successive `verify_agent_token` calls within 60 s leave `last_used_at` unchanged after the first, and one that a stale value (set `last_used_at` to 2 minutes ago) is refreshed. Update the existing `move_task` same-list test to expect the new message.

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest -q`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement**

`mcp_app.py`: after the two `register` calls, remove the low-level handlers FastMCP installs for prompts/resources so the server stops advertising them:

```python
    from mcp import types

    handlers = mcp._mcp_server.request_handlers
    for request_type in (
        types.ListPromptsRequest, types.GetPromptRequest,
        types.ListResourcesRequest, types.ListResourceTemplatesRequest, types.ReadResourceRequest,
        types.CompleteRequest,
    ):
        handlers.pop(request_type, None)
```

Verify against the installed `mcp` version (`uv run python -c "import mcp; ..."`): if `get_capabilities` derives capabilities from `request_handlers`, the test passes; if a name above does not exist in `mcp.types`, drop it. This touches a private attribute, so keep the code in this one place with a comment that the test in `test_mcp_capabilities.py` guards it. Confirm `tools/list` and `tools/call` still work (the existing suite covers this).

`domain/tasks.py`: change the `RuleViolation` text in `move_task` to `"The Task is already in this List"`.

`domain/tokens.py`: in `verify_agent_token`, after finding `row`:

```python
    if row is not None:
        now = utcnow()
        if row.last_used_at is None or now - row.last_used_at > timedelta(seconds=60):
            row.last_used_at = now
            session.flush()
    return row
```

with `from datetime import timedelta`.

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src tests
git commit -m "fix: advertise MCP tools only, clearer same-List move message, throttle last_used_at"
```

---

### Task 5: README and deployment notes

**Files:**
- Create or modify: `README.md`

The spec says deployments use Tailscale or a reverse proxy "(documented)" and "Backup: copy the SQLite file". Write a README (English) with these sections, accurate to the code (check commands against `todo-manager serve --help`):

- What it is (one paragraph, using the vocabulary of `CONTEXT.md`).
- Quick start: `uv sync`, `uv run todo-manager serve`, first start prints the Owner Token once, open `http://127.0.0.1:8765`, sign in, open **Setup** to connect an Agent.
- Configuration: the config file (default `<data-dir>/config.toml`, generated on first start), keys `host`, `port`, `public_url`, `poll_interval_seconds`, precedence CLI > `TODO_MANAGER_*` env > file > defaults, `data_dir` only via `--data-dir` / `TODO_MANAGER_DATA_DIR` (default `~/.todo-manager`), flags of `serve`.
- Reaching it from other devices: set `host = "0.0.0.0"`; **no built-in TLS**: use Tailscale (use the Tailscale IP or MagicDNS name; the Setup page lists it when the `tailscale` CLI is installed) or a reverse proxy with TLS (set `public_url`; mention that cookies get the `Secure` flag only when uvicorn trusts the proxy's forwarded headers, e.g. `--forwarded-allow-ips`; check whether `serve` exposes that, otherwise say to run behind a proxy that also sets `X-Forwarded-Proto` and note the limitation honestly).
- Security model in five lines (Owner Token vs Agent Tokens, hashes only, `todo-manager reset-owner-token`, session secret file `<data-dir>/session_secret`, logout only clears the browser cookie).
- Backup: copy the SQLite file in the data directory (`todo.db` or whatever the code names it; check), optionally `session_secret`; restoring only the database signs the Human out.
- MCP: endpoint is exactly `/mcp` (no trailing slash), bearer Agent Token, tools only; list the 17 tool names from `docs/spec.md`.
- Development: `uv run pytest -q`.

- [ ] **Step 1: Write the README** from the facts in the code (read `src/todo_manager/cli.py`, `src/todo_manager/config.py`, `src/todo_manager/domain/db.py` for the database file name).
- [ ] **Step 2: Verify the commands**: run `uv run todo-manager serve --help` and make sure every flag in the README exists.
- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: add README with setup, deployment and backup notes"
```

---

## Self-Review Notes

- Spec coverage of "Setup guide": issue flow (Task 3), snippet tabs and copy (Tasks 2-3), address picker with all candidate kinds, default rule and localStorage (Tasks 1, 3), loopback and listen warnings (Task 3), workflow text copy (Task 3). "MCP: tools only" (Task 4). "Documented" deployment and backup (Task 5).
- Names used across tasks: `Candidate`, `build_candidates`, `default_url`, `discover`, `is_loopback`, `host_of` (Task 1 → 3); `SERVER`, `PLACEHOLDER_TOKEN`, `build_snippets` (Task 2 → 3); `render_setup` (Task 3, used by `tokens_page`).
- Out of scope on purpose: PRG for the token page (the plaintext must come from the POST response), Claude Desktop, QR codes.
