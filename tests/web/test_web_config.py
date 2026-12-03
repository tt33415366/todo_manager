import pytest


@pytest.fixture
def signed_in(web):
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def test_config_page_shows_the_effective_settings(web, signed_in):
    html = signed_in.get("/config").text

    assert "127.0.0.1" in html and "8765" in html
    assert str(web.settings.data_dir) in html and str(web.settings.config_path) in html
    assert "not set" in html
    assert "todo.db" in html
    assert web.owner_token not in html


def test_config_page_shows_public_url_when_set(web, signed_in):
    object.__setattr__(web.app.state.settings, "public_url", "https://todo.example.com")

    assert "https://todo.example.com" in signed_in.get("/config").text


def test_config_requires_login(web):
    assert web.http.get("/config").status_code == 303


def test_navigation_links_every_page(signed_in):
    html = signed_in.get("/config").text

    for href in ('href="/"', 'href="/history"', 'href="/config"'):
        assert href in html
