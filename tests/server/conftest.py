from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from todo_manager.config import load_settings
from todo_manager.domain.db import make_engine, sqlite_url
from todo_manager.domain.tokens import issue_agent_token
from todo_manager.server.app import create_app

_OWN = object()


@dataclass
class ToolResult:
    is_error: bool
    text: str
    data: dict


class McpClient:
    def __init__(self, http, token):
        self.http = http
        self.token = token

    def rpc(self, method, params=None, token=_OWN):
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        bearer = self.token if token is _OWN else token
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return self.http.post("/mcp", json=payload, headers=headers)

    def call(self, name, /, **arguments) -> ToolResult:
        body = self.rpc("tools/call", {"name": name, "arguments": arguments}).json()["result"]
        text = "".join(part.get("text", "") for part in body["content"])
        return ToolResult(body["isError"], text, body.get("structuredContent") or {})

    def tool_names(self) -> set[str]:
        return {tool["name"] for tool in self.rpc("tools/list").json()["result"]["tools"]}


@pytest.fixture
def server(tmp_path):
    settings = load_settings(cli={"data_dir": tmp_path}, env={})
    engine = make_engine(sqlite_url(tmp_path))
    app = create_app(settings, engine)
    # A non-localhost Host header proves remote access works.
    with TestClient(app, base_url="http://todo.example.com") as http:
        yield SimpleNamespace(http=http, engine=engine)
    engine.dispose()


@pytest.fixture
def connect(server):
    def make(name):
        with Session(server.engine) as session:
            row, token = issue_agent_token(session, name)
            session.commit()
            token_id = row.id
        return McpClient(server.http, token), token_id

    return make


@pytest.fixture
def claude(connect):
    return connect("claude")[0]


@pytest.fixture
def codex(connect):
    return connect("codex")[0]
