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
