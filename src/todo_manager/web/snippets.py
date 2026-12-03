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
