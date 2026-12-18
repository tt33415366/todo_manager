import re
from dataclasses import replace
from html.parser import HTMLParser

from todo_manager.server.workflow import AGENTS_MD_TEXT, WORKFLOW_TEXT
from todo_manager.web.addresses import build_candidates
from todo_manager.web.snippets import PLACEHOLDER_TOKEN, SERVER, build_snippets


class Page(HTMLParser):
    """Collects <pre> text and the (unescaped) data-template attribute per element id."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.pre_text: dict[str, str] = {}
        self.templates: dict[str, str] = {}
        self._current = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "pre":
            self._current = attrs.get("id")
            self.pre_text[self._current] = ""
            if "data-template" in attrs:
                self.templates[self._current] = attrs["data-template"]

    def handle_endtag(self, tag):
        if tag == "pre":
            self._current = None

    def handle_data(self, data):
        if self._current is not None:
            self.pre_text[self._current] += data


def test_setup_page_shows_placeholder_snippets_and_the_workflow_text(web, owner):
    html = owner.get("/setup").text

    assert PLACEHOLDER_TOKEN.replace("<", "&lt;").replace(">", "&gt;") in html
    for tab in ("cursor", "claude", "codex", "json"):
        assert f'data-tab="{tab}"' in html and f'data-panel="{tab}"' in html and f'id="snippet-{tab}"' in html
    assert "claude mcp add --transport http todo-manager http://testserver/mcp" in html
    assert Page(html).pre_text["workflow-text"] == AGENTS_MD_TEXT
    assert WORKFLOW_TEXT.splitlines()[0] not in html
    assert 'data-copy="workflow-text"' in html and 'data-copy="snippet-cursor"' in html


def test_the_sentinel_appears_only_in_data_template_attributes(web, owner):
    html = owner.get("/setup").text
    page = Page(html)

    for snippet in build_snippets(None):
        key = f"snippet-{snippet.id}"
        assert SERVER not in page.pre_text[key]
        assert "http://testserver/mcp" in page.pre_text[key]
        assert page.templates[key].count(SERVER) == 1
    assert SERVER not in page.pre_text["workflow-text"]
    stripped = re.sub(r'data-template="[^"]*"', "", html)
    stripped = re.sub(r"<script>window\.TODO_SENTINEL = .*?</script>", "", stripped)
    assert SERVER not in stripped


def test_data_template_round_trips_newlines_and_quotes(web, owner):
    html = owner.get("/setup").text
    page = Page(html)

    for snippet in build_snippets(None):
        assert page.templates[f"snippet-{snippet.id}"] == snippet.text
    cursor = build_snippets(None)[0].text
    assert "\n" in cursor and '"' in cursor
    assert "&#34;" in html  # quotes are entity-escaped inside the attribute


def test_picker_lists_candidates_with_the_browser_address_selected(web, owner):
    html = owner.get("/setup").text

    selects = re.findall(r'<option value="([^"]*)"(\s+selected)?>', html)
    assert [value for value, selected in selects if selected] == ["http://testserver"]
    assert selects[-1][0] == "__custom__"
    assert 'id="server-url"' in html and 'id="server-custom"' in html


def test_public_url_wins_as_default(web, owner):
    web.app.state.settings = replace(web.app.state.settings, public_url="https://todo.example.com/")

    html = owner.get("/setup").text

    assert '<option value="https://todo.example.com" selected>' in html
    assert "claude mcp add --transport http todo-manager https://todo.example.com/mcp" in html


def test_warns_when_the_server_listens_only_on_loopback(web, owner):
    web.app.state.settings = replace(web.app.state.settings, host="127.0.0.1")
    assert 'id="listen-warning"' in owner.get("/setup").text

    web.app.state.settings = replace(web.app.state.settings, host="0.0.0.0")
    assert 'id="listen-warning"' not in owner.get("/setup").text


def test_loopback_warning_is_visible_only_for_a_loopback_default(web, owner, monkeypatch):
    def only_the_browser_address(public_url, browser_url, port):  # no other interface, deterministic
        return build_candidates(
            public_url=public_url, browser_url=browser_url, port=port,
            ips=[], hostname="", tailscale_ip=None, tailscale_dns=None,
        )

    monkeypatch.setattr("todo_manager.web.setup_page.discover", only_the_browser_address)

    loopback = owner.get("/setup", headers={"Host": "localhost:8765"}).text
    remote = owner.get("/setup", headers={"Host": "192.168.1.5:8765"}).text

    assert re.search(r'<p class="notice" id="loopback-warning"\s*>', loopback)
    assert re.search(r'<option value="http://localhost:8765"\s+selected>', loopback)
    assert re.search(r'<p class="notice" id="loopback-warning"\s+hidden>', remote)
    assert re.search(r'<option value="http://192\.168\.1\.5:8765"\s+selected>', remote)


def test_issuing_a_token_renders_the_setup_page_with_the_real_token(web, owner):
    response = owner.post("/tokens", name="claude")

    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    token = response.text.split('<code class="secret">')[1].split("</code>")[0]
    assert "cannot be shown again" in response.text
    page = Page(response.text)
    for tab in ("cursor", "claude", "codex", "json"):
        assert token in page.pre_text[f"snippet-{tab}"]
        assert PLACEHOLDER_TOKEN not in page.pre_text[f"snippet-{tab}"]

    later = owner.get("/setup").text
    assert token not in later
    assert "&lt;YOUR_AGENT_TOKEN&gt;" in later


def test_tokens_page_and_nav_link_to_the_guide(web, owner):
    assert 'href="/setup"' in owner.get("/tokens").text
    assert 'href="/setup"' in owner.get("/config").text


def test_setup_requires_login(web):
    assert web.http.get("/setup").status_code == 303
