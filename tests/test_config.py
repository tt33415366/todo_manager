import pytest

from todo_manager.config import ConfigError, load_settings


def test_generates_default_file_and_returns_defaults(tmp_path):
    settings = load_settings(cli={"data_dir": tmp_path}, env={})

    assert settings.config_path == tmp_path / "config.toml"
    assert settings.config_path.exists()
    assert (settings.host, settings.port, settings.public_url, settings.poll_interval_seconds) == (
        "0.0.0.0",
        8866,
        None,
        15,
    )


def test_precedence_cli_over_env_over_file(tmp_path):
    (tmp_path / "config.toml").write_text(
        'host = "192.0.2.10"\nport = 9000\npublic_url = "https://todo.example.com"\n',
        encoding="utf-8",
    )
    env = {"TODO_MANAGER_PORT": "9100"}

    from_file_and_env = load_settings(cli={"data_dir": tmp_path}, env=env)
    assert from_file_and_env.host == "192.0.2.10"
    assert from_file_and_env.port == 9100
    assert from_file_and_env.public_url == "https://todo.example.com"

    from_cli = load_settings(cli={"data_dir": tmp_path, "port": 9200, "host": None}, env=env)
    assert from_cli.port == 9200
    assert from_cli.host == "192.0.2.10"


def test_data_dir_and_config_path_from_env(tmp_path):
    custom_config = tmp_path / "elsewhere.toml"
    custom_config.write_text("port = 9300\n", encoding="utf-8")
    env = {"TODO_MANAGER_DATA_DIR": str(tmp_path / "data"), "TODO_MANAGER_CONFIG": str(custom_config)}

    settings = load_settings(env=env)

    assert settings.data_dir == tmp_path / "data"
    assert settings.config_path == custom_config
    assert settings.port == 9300


def test_empty_public_url_means_unset(tmp_path):
    (tmp_path / "config.toml").write_text('public_url = ""\n', encoding="utf-8")
    assert load_settings(cli={"data_dir": tmp_path}, env={}).public_url is None


def test_unknown_key_is_rejected(tmp_path):
    (tmp_path / "config.toml").write_text('data_dir = "x"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="data_dir"):
        load_settings(cli={"data_dir": tmp_path}, env={})


def test_invalid_port_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="port"):
        load_settings(cli={"data_dir": tmp_path}, env={"TODO_MANAGER_PORT": "abc"})


def test_invalid_toml_is_wrapped(tmp_path):
    (tmp_path / "config.toml").write_text("port = = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="config.toml"):
        load_settings(cli={"data_dir": tmp_path}, env={})


@pytest.mark.parametrize(
    "line, key",
    [
        ("port = 9000.7", "port"),
        ("port = true", "port"),
        ("host = 5", "host"),
        ('public_url = ["a"]', "public_url"),
        ('poll_interval_seconds = "15"', "poll_interval_seconds"),
    ],
)
def test_file_values_must_have_exact_types(tmp_path, line, key):
    (tmp_path / "config.toml").write_text(line + "\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=key):
        load_settings(cli={"data_dir": tmp_path}, env={})


@pytest.mark.parametrize(
    "env, key",
    [
        ({"TODO_MANAGER_PORT": "0"}, "port"),
        ({"TODO_MANAGER_PORT": "65536"}, "port"),
        ({"TODO_MANAGER_POLL_INTERVAL_SECONDS": "0"}, "poll_interval_seconds"),
    ],
)
def test_out_of_range_values_are_rejected(tmp_path, env, key):
    with pytest.raises(ConfigError, match=key):
        load_settings(cli={"data_dir": tmp_path}, env=env)


def test_os_error_is_wrapped(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(ConfigError, match="blocker"):
        load_settings(cli={"data_dir": blocker / "sub"}, env={})
    with pytest.raises(ConfigError, match="test_os_error_is_wrapped0"):
        load_settings(cli={"data_dir": tmp_path, "config": tmp_path}, env={})


def test_sources_record_where_each_value_came_from(tmp_path):
    (tmp_path / "config.toml").write_text("port = 9000\n", encoding="utf-8")
    settings = load_settings(
        cli={"data_dir": tmp_path, "host": "1.2.3.4"}, env={"TODO_MANAGER_POLL_INTERVAL_SECONDS": "20"},
    )

    assert settings.sources == {"host": "cli", "port": "file", "poll_interval_seconds": "env"}


def test_save_file_values_replaces_only_the_given_keys(tmp_path):
    from todo_manager.config import save_file_values

    load_settings(cli={"data_dir": tmp_path}, env={})
    path = tmp_path / "config.toml"
    save_file_values(path, {"port": 9100, "public_url": "https://a.example"})
    save_file_values(path, {"public_url": None})

    text = path.read_text(encoding="utf-8")
    assert "port = 9100" in text and '# public_url = ""' in text and "# How often open pages refresh" in text
    assert load_settings(cli={"data_dir": tmp_path}, env={}).port == 9100


def test_save_settings_applies_live_keys_and_leaves_restart_keys_pending(tmp_path):
    from todo_manager.config import save_settings, view_settings

    settings = load_settings(cli={"data_dir": tmp_path}, env={})

    updated = save_settings(settings, {"port": "9001", "poll_interval_seconds": "30", "local_no_login": "true"})

    assert (updated.port, updated.poll_interval_seconds, updated.local_no_login) == (8866, 30, True)
    view = view_settings(updated)
    assert view.values["port"] == 9001 and view.pending == ("port",)
    assert "local_no_login = true" in (tmp_path / "config.toml").read_text(encoding="utf-8")


def test_save_settings_skips_overridden_keys_and_rejects_bad_input_without_writing(tmp_path):
    from todo_manager.config import save_settings, view_settings

    settings = load_settings(cli={"data_dir": tmp_path, "port": 9000}, env={})
    before = settings.config_path.read_text(encoding="utf-8")

    save_settings(settings, {"port": "9500"})
    with pytest.raises(ConfigError, match="poll_interval_seconds"):
        save_settings(settings, {"poll_interval_seconds": "0"})

    assert settings.config_path.read_text(encoding="utf-8") == before
    assert "port" in view_settings(settings).overridden
