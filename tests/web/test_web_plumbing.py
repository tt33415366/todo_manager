from todo_manager.web.render import render_markdown


def test_markdown_renders_formatting_but_never_raw_html():
    html = str(render_markdown("**bold** <script>alert(1)</script>"))

    assert "<strong>bold</strong>" in html
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_markdown_does_not_create_javascript_links():
    html = str(render_markdown("[x](javascript:alert(1))"))

    assert 'href="javascript' not in html


def test_markdown_accepts_none():
    assert str(render_markdown(None)) == ""


def test_htmx_is_served_locally_without_a_login(web):
    response = web.http.get("/static/htmx.min.js")

    assert response.status_code == 200
    assert "htmx" in response.text


def test_only_the_mcp_endpoint_is_forwarded_to_the_mcp_app(web):
    assert web.http.post("/nope").status_code == 404
    assert web.http.post("/mcp/").status_code == 404
    assert web.http.post("/mcp").status_code == 401


def test_api_docs_are_not_exposed(web):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert web.http.get(path).status_code == 404
