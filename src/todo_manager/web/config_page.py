from fastapi import Form, Request

from ..config import ConfigError, SettingsView, rejected_view, save_settings, view_settings
from .forms import see_other
from .render import render
from .router import mutating, protected


def _page(request: Request, view: SettingsView, saved: bool = False):
    settings = request.app.state.settings
    return render(
        request, "config.html", nav=True, active="config",
        settings=settings, database=settings.data_dir / "todo.db",
        values=view.values, overridden=view.overridden, pending=view.pending, error=view.error, saved=saved,
        status_code=422 if view.error else 200,
    )


@protected.get("/config")
def config_page(request: Request, saved: str = ""):
    view = view_settings(request.app.state.settings)
    return _page(request, view, saved=bool(saved) and not view.error)


@mutating.post("/config")
def save_config(
    request: Request,
    host: str = Form(""),
    port: str = Form(""),
    public_url: str = Form(""),
    poll_interval_seconds: str = Form(""),
    local_no_login: str | None = Form(None),
):
    settings = request.app.state.settings
    submitted = {
        "host": host, "port": port, "public_url": public_url,
        "poll_interval_seconds": poll_interval_seconds,
    }
    if local_no_login is not None:
        submitted["local_no_login"] = local_no_login
    try:
        request.app.state.settings = save_settings(settings, submitted)
    except ConfigError as problem:
        return _page(request, rejected_view(settings, submitted, str(problem)))
    return see_other("/config?saved=1")
