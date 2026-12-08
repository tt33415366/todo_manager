import json
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

ENV_PREFIX = "TODO_MANAGER_"
DEFAULT_DATA_DIR = Path.home() / ".todo-manager"
FILE_KEYS = {"host": str, "port": int, "public_url": str, "poll_interval_seconds": int, "local_no_login": bool}

DEFAULT_CONFIG_TEXT = """\
# todo-manager configuration.
# Precedence: command-line flags > TODO_MANAGER_* environment variables > this file > defaults.
# The data directory is not set here; use --data-dir or TODO_MANAGER_DATA_DIR.

# Address the server listens on. "0.0.0.0" accepts connections from other devices.
# Use "127.0.0.1" to allow only this machine.
host = "0.0.0.0"
port = 8866

# URL Agents use to reach this server, e.g. "https://todo.example.com".
# Leave unset to pick an address on the setup guide page.
# public_url = ""

# How often open pages refresh, in seconds.
poll_interval_seconds = 15

# Let requests from this machine (not through a reverse proxy) use the web UI without signing in.
# Remote devices still need the Owner Token. Agents on /mcp always need an Agent Token.
local_no_login = false
"""


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    config_path: Path
    host: str = "0.0.0.0"
    port: int = 8866
    public_url: str | None = None
    poll_interval_seconds: int = 15
    local_no_login: bool = False
    # Where each key's value came from: "cli", "env" or "file"; keys left at their default are absent.
    sources: Mapping[str, str] = field(default_factory=dict, compare=False)


def read_file_values(config_path: Path) -> dict[str, object]:
    try:
        if not config_path.exists():
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(DEFAULT_CONFIG_TEXT, encoding="utf-8")
        with config_path.open("rb") as file:
            file_values = tomllib.load(file)
    except OSError as error:
        raise ConfigError(f"Cannot read or create {config_path}: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"Invalid TOML in {config_path}: {error}") from error

    unknown = sorted(set(file_values) - set(FILE_KEYS))
    if unknown:
        raise ConfigError(f"Unknown keys in {config_path}: {', '.join(unknown)}")
    return file_values


_BOOLEANS = {"true": True, "1": True, "yes": True, "on": True, "false": False, "0": False, "no": False, "off": False}


def parse_text_value(key: str, raw: object) -> object:
    if FILE_KEYS[key] is bool:
        if isinstance(raw, bool):
            return raw
        try:
            return _BOOLEANS[str(raw).strip().lower()]
        except KeyError:
            raise ConfigError(f"Invalid value for {key}: {raw!r}") from None
    try:
        return FILE_KEYS[key](raw)
    except (TypeError, ValueError) as error:
        raise ConfigError(f"Invalid value for {key}: {raw!r}") from error


def check_ranges(values: Mapping[str, object]) -> None:
    for key, minimum, maximum in (("port", 1, 65535), ("poll_interval_seconds", 1, None)):
        if key in values and not (minimum <= values[key] <= (maximum or values[key])):
            raise ConfigError(f"Invalid value for {key}: {values[key]!r} (must be >= {minimum}" + (f" and <= {maximum})" if maximum else ")"))


def save_file_values(config_path: Path, values: Mapping[str, object]) -> None:
    """Rewrite only the given keys in the config file, keeping every comment and other line."""
    try:
        text = config_path.read_text(encoding="utf-8")
        for key, value in values.items():
            line = f'# {key} = ""' if value is None else f"{key} = {json.dumps(value)}"
            text, count = re.subn(
                rf"^#?[ \t]*{key}[ \t]*=.*$", lambda _: line, text, count=1, flags=re.MULTILINE,
            )
            if not count:
                text = text.rstrip("\n") + f"\n{line}\n"
        config_path.write_text(text, encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"Cannot write {config_path}: {error}") from error


EDITABLE = ("host", "port", "public_url", "poll_interval_seconds", "local_no_login")
RESTART_KEYS = ("host", "port")


@dataclass(frozen=True)
class SettingsView:
    """What the config page shows: `values` for the form, `overridden` keys that a flag or environment
    variable fixes, and `pending` keys whose saved value differs from the running one until a restart."""

    values: dict[str, object]
    overridden: frozenset[str]
    pending: tuple[str, ...] = ()
    error: str | None = None


def _overridden(settings: Settings) -> frozenset[str]:
    return frozenset(key for key in FILE_KEYS if settings.sources.get(key) in ("cli", "env"))


def _editable_values(settings: Settings) -> dict[str, object]:
    return {key: getattr(settings, key) for key in EDITABLE}


def _resolve_file_settings(settings: Settings) -> Settings:
    """Resolve the current file and defaults under the process's CLI and environment overrides."""
    sources = {key: settings.sources[key] for key in _overridden(settings)}
    values = {key: getattr(settings, key) for key in sources}
    for key, raw in read_file_values(settings.config_path).items():
        if key in sources:
            continue
        expected = FILE_KEYS[key]
        if type(raw) is not expected:
            raise ConfigError(
                f"Invalid value for {key} in {settings.config_path}: expected {expected.__name__}, got {raw!r}"
            )
        values[key] = raw
        sources[key] = "file"

    check_ranges(values)
    if not values.get("public_url"):
        values.pop("public_url", None)
    return Settings(data_dir=settings.data_dir, config_path=settings.config_path, sources=sources, **values)


def view_settings(settings: Settings) -> SettingsView:
    """Preview a restart with the current config file and the same launch overrides."""
    overridden = _overridden(settings)
    try:
        preview = _resolve_file_settings(settings)
    except ConfigError as problem:
        return SettingsView(_editable_values(settings), overridden, error=str(problem))
    values = _editable_values(preview)
    pending = tuple(key for key, value in values.items() if value != getattr(settings, key))
    return SettingsView(values, overridden, pending)


def rejected_view(settings: Settings, submitted: Mapping[str, str], error: str) -> SettingsView:
    """Show the running values with the rejected input put back in the form."""
    overridden = _overridden(settings)
    values = _editable_values(settings)
    values.update({key: raw for key, raw in submitted.items() if key not in overridden})
    return SettingsView(values, overridden, (), error)


def save_settings(settings: Settings, submitted: Mapping[str, str]) -> Settings:
    """Validate the submitted text values, write them to the config file and return the settings with the
    changes that apply without a restart. Keys that are overridden or not submitted are left alone."""
    overridden = _overridden(settings)
    updates: dict[str, object] = {}
    for key, raw in submitted.items():
        if key in overridden:
            continue
        raw = raw.strip()
        if key == "public_url":
            updates[key] = raw or None
        elif not raw:
            raise ConfigError(f"Invalid value for {key}: it is required")
        else:
            updates[key] = parse_text_value(key, raw)
    check_ranges(updates)
    save_file_values(settings.config_path, updates)
    return replace(settings, **{key: value for key, value in updates.items() if key not in RESTART_KEYS})


def load_settings(
    cli: Mapping[str, object] | None = None,
    env: Mapping[str, str] | None = None,
) -> Settings:
    cli = {key: value for key, value in (cli or {}).items() if value is not None}
    env = os.environ if env is None else env

    data_dir = Path(cli.get("data_dir") or env.get(ENV_PREFIX + "DATA_DIR") or DEFAULT_DATA_DIR).expanduser()
    config_path = Path(
        cli.get("config") or env.get(ENV_PREFIX + "CONFIG") or data_dir / "config.toml"
    ).expanduser()

    overrides: dict[str, object] = {}
    sources: dict[str, str] = {}
    for key in FILE_KEYS:
        env_value = env.get(ENV_PREFIX + key.upper())
        if key in cli:
            overrides[key] = parse_text_value(key, cli[key])
            sources[key] = "cli"
        elif env_value is not None:
            overrides[key] = parse_text_value(key, env_value)
            sources[key] = "env"

    launch_settings = Settings(data_dir=data_dir, config_path=config_path, sources=sources, **overrides)
    return _resolve_file_settings(launch_settings)
