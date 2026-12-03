from fastapi import Request

from .render import render
from .router import protected


@protected.get("/config")
def config_page(request: Request):
    settings = request.app.state.settings
    return render(
        request, "config.html", nav=True, active="config",
        settings=settings, database=settings.data_dir / "todo.db",
    )
