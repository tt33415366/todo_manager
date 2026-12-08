from html import unescape

import pytest
from fastapi.testclient import TestClient

from todo_manager.config import ConfigError, load_settings


@pytest.fixture
def signed_in(web):
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def test_config_page_shows_the_effective_settings(web, signed_in):
    html = signed_in.get("/config").text

    assert "0.0.0.0" in html and "8866" in html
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


def _file(web):
    return web.settings.config_path.read_text(encoding="utf-8")


def test_saving_updates_file_keeps_comments_and_applies_live_values(web, owner):
    response = owner.post(
        "/config", host="0.0.0.0", port="8866",
        public_url="https://todo.example.com", poll_interval_seconds="30",
    )

    assert response.status_code == 303
    text = _file(web)
    assert 'public_url = "https://todo.example.com"' in text
    assert "poll_interval_seconds = 30" in text
    assert "# Address the server listens on." in text
    assert web.app.state.settings.public_url == "https://todo.example.com"
    assert web.app.state.settings.poll_interval_seconds == 30
    assert "Saved." in owner.get("/config?saved=1").text


def test_clearing_public_url_comments_it_out_again(web, owner):
    owner.post("/config", host="0.0.0.0", port="8866", public_url="https://a.example", poll_interval_seconds="15")
    owner.post("/config", host="0.0.0.0", port="8866", public_url="", poll_interval_seconds="15")

    assert '# public_url = ""' in _file(web)
    assert web.app.state.settings.public_url is None


@pytest.mark.parametrize("url", ["https://new.example", ""])
def test_save_edits_the_active_url_and_preserves_the_example(web, owner, url):
    path = web.settings.config_path
    example = '# public_url = "https://example.invalid"'
    path.write_text(f'{example}\npublic_url = "https://old.example"\n', encoding="utf-8")
    cli = {"data_dir": web.settings.data_dir}
    web.app.state.settings = load_settings(cli, env={})

    response = owner.post("/config", host="0.0.0.0", port="8866", public_url=url, poll_interval_seconds="15")

    assert response.status_code == 303
    assert example in path.read_text(encoding="utf-8").splitlines()
    assert load_settings(cli, env={}).public_url == web.app.state.settings.public_url == (url or None)


def test_invalid_untouched_setting_blocks_save_before_disk_or_live_update(web, owner):
    path = web.settings.config_path
    previous = _file(web).replace("local_no_login = false", 'local_no_login = "invalid"')
    path.write_text(previous, encoding="utf-8")

    response = owner.post(
        "/config", host="0.0.0.0", port="8866", public_url="https://new.example", poll_interval_seconds="15",
    )

    assert response.status_code == 422 and "local_no_login" in response.text
    assert _file(web) == previous
    assert web.app.state.settings.public_url is None


def test_host_and_port_changes_wait_for_restart(web, owner):
    owner.post("/config", host="127.0.0.1", port="9001", public_url="", poll_interval_seconds="15")

    assert web.app.state.settings.port == 8866 and web.app.state.settings.host == "0.0.0.0"
    html = owner.get("/config").text
    assert 'id="pending-restart"' in html and "host, port" in html
    assert "port = 9001" in _file(web)


def test_no_pending_notice_when_file_matches_running(owner):
    assert 'id="pending-restart"' not in owner.get("/config").text


def test_deleted_port_previews_the_startup_default(web, owner):
    cli = {"data_dir": web.settings.data_dir}
    path = web.settings.config_path
    path.write_text("port = 9000\n", encoding="utf-8")
    web.app.state.settings = load_settings(cli, env={})
    path.write_text("", encoding="utf-8")

    response = owner.get("/config")

    assert response.status_code == 200
    restart = load_settings(cli, env={})
    assert restart.port == 8866
    assert f'value="{restart.port}"' in response.text
    assert "Pending restart: port" in response.text
    assert "Running: 9000" in response.text
    assert web.app.state.settings.port == 9000


@pytest.mark.parametrize("line", ["port = 0", 'port = "9001"'])
def test_invalid_file_value_shows_the_startup_error(web, owner, line):
    cli = {"data_dir": web.settings.data_dir}
    web.settings.config_path.write_text(line, encoding="utf-8")
    with pytest.raises(ConfigError, match="port") as error:
        load_settings(cli, env={})

    response = owner.get("/config")

    assert response.status_code == 422
    assert str(error.value) in unescape(response.text)
    assert 'id="pending-restart"' not in response.text


def test_preview_uses_the_environment_override_for_an_invalid_file_value(web, owner):
    cli = {"data_dir": web.settings.data_dir}
    env = {"TODO_MANAGER_PORT": "9100"}
    web.app.state.settings = load_settings(cli, env)
    web.settings.config_path.write_text('port = "bad"', encoding="utf-8")

    response = owner.get("/config")

    assert response.status_code == 200
    assert 'value="9100"' in response.text
    assert "Overridden by environment variable" in response.text
    assert 'id="pending-restart"' not in response.text
    assert load_settings(cli, env).port == 9100


@pytest.mark.parametrize(
    "field, value", [("port", "0"), ("port", "abc"), ("poll_interval_seconds", "0"), ("host", " ")],
)
def test_invalid_values_show_an_error_and_leave_the_file_alone(web, owner, field, value):
    before = _file(web)
    data = {"host": "0.0.0.0", "port": "8866", "public_url": "", "poll_interval_seconds": "15", field: value}

    response = owner.post("/config", **data)

    assert response.status_code == 422 and field in response.text
    assert _file(web) == before


def test_overridden_fields_are_disabled_and_ignored(web, owner):
    object.__setattr__(web.app.state.settings, "sources", {"port": "env"})

    html = owner.get("/config").text
    owner.post("/config", host="0.0.0.0", port="9999", public_url="", poll_interval_seconds="15")

    assert "Overridden by environment variable" in html and "disabled" in html
    assert "port = 9999" not in _file(web)


def test_saving_requires_csrf(signed_in):
    response = signed_in.post("/config", data={"host": "0.0.0.0", "port": "8866", "poll_interval_seconds": "15"})

    assert response.status_code == 403


def test_local_no_login_is_saved_and_applies_without_restart(web, owner):
    page = owner.get("/config").text
    assert 'name="local_no_login"' in page and "still need the Owner Token" in page

    owner.post(
        "/config", host="0.0.0.0", port="8866", public_url="", poll_interval_seconds="15", local_no_login="true",
    )

    assert "local_no_login = true" in _file(web)
    assert web.app.state.settings.local_no_login is True
    assert 'id="pending-restart"' not in owner.get("/config").text
    assert "checked" in owner.get("/config").text


def test_overridden_local_no_login_is_disabled_and_ignored(web, owner):
    object.__setattr__(web.app.state.settings, "sources", {"local_no_login": "cli"})

    owner.post(
        "/config", host="0.0.0.0", port="8866", public_url="", poll_interval_seconds="15", local_no_login="true",
    )

    assert "local_no_login = true" not in _file(web)
    assert "Overridden by command-line flag" in owner.get("/config").text


def test_manual_file_edit_of_a_live_key_shows_as_pending(web, owner):
    path = web.settings.config_path
    path.write_text(path.read_text(encoding="utf-8").replace("local_no_login = false", "local_no_login = true"), encoding="utf-8")

    html = owner.get("/config").text

    assert 'id="pending-restart"' in html and "local_no_login" in html
    assert "Running: off" in html


def test_checkbox_form_posts_false_then_true_when_checked(web, owner):
    base = {"csrf": owner.csrf, "host": "0.0.0.0", "port": "8866", "public_url": "", "poll_interval_seconds": "15"}

    web.http.post("/config", data={**base, "local_no_login": ["false", "true"]})
    assert web.app.state.settings.local_no_login is True

    web.http.post("/config", data={**base, "local_no_login": ["false"]})
    assert web.app.state.settings.local_no_login is False
    assert "local_no_login = false" in _file(web)


def test_turning_local_no_login_off_requires_login_again(web, owner):
    def local():
        return TestClient(web.app, follow_redirects=False, client=("127.0.0.1", 50000))

    fields = dict(host="0.0.0.0", port="8866", public_url="", poll_interval_seconds="15")
    owner.post("/config", local_no_login="true", **fields)
    assert local().get("/config").status_code == 200

    owner.post("/config", local_no_login="false", **fields)

    assert local().get("/config").status_code == 303
