from dataclasses import replace

from fastapi import Form, Request

from ..config import (
    ConfigError, check_ranges, parse_text_value, read_file_values, save_file_values,
)
from .forms import see_other
from .render import render
from .router import mutating, protected

EDITABLE = ("host", "port", "public_url", "poll_interval_seconds")
RESTART_KEYS = ("host", "port")


def _overridden(settings) -> set[str]:
    return {key for key in EDITABLE if settings.sources.get(key) in ("cli", "env")}


def _page(request: Request, values: dict, error: str | None = None, saved: bool = False):
    settings = request.app.state.settings
    overridden = _overridden(settings)
    pending = [] if error else [
        key for key in RESTART_KEYS if key not in overridden and values[key] != getattr(settings, key)
    ]
    return render(
        request, "config.html", nav=True, active="config",
        settings=settings, database=settings.data_dir / "todo.db",
        values=values, overridden=overridden, pending=pending, error=error, saved=saved,
        status_code=422 if error else 200,
    )


@protected.get("/config")
def config_page(request: Request, saved: str = ""):
    settings = request.app.state.settings
    overridden = _overridden(settings)
    values = {key: getattr(settings, key) for key in EDITABLE}
    error = None
    try:
        file_values = read_file_values(settings.config_path)
    except ConfigError as problem:
        file_values, error = {}, str(problem)
    for key in EDITABLE:
        if key not in overridden and key in file_values:
            values[key] = (file_values[key] or None) if key == "public_url" else file_values[key]
    return _page(request, values, error, saved=bool(saved) and not error)


@mutating.post("/config")
def save_config(
    request: Request,
    host: str = Form(""),
    port: str = Form(""),
    public_url: str = Form(""),
    poll_interval_seconds: str = Form(""),
):
    settings = request.app.state.settings
    overridden = _overridden(settings)
    submitted = {
        "host": host, "port": port, "public_url": public_url,
        "poll_interval_seconds": poll_interval_seconds,
    }
    values = {key: getattr(settings, key) for key in EDITABLE}
    updates: dict[str, object] = {}
    try:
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
    except ConfigError as problem:
        values.update({key: raw for key, raw in submitted.items() if key not in overridden})
        return _page(request, values, str(problem))

    request.app.state.settings = replace(
        settings,
        **{key: value for key, value in updates.items() if key not in RESTART_KEYS},
    )
    return see_other("/config?saved=1")
