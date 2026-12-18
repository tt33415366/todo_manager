from fastapi import Request

from ..server.workflow import AGENTS_MD_TEXT
from .addresses import default_url, discover, host_of, is_loopback
from .render import render
from .router import protected
from .snippets import SERVER, build_snippets


def render_setup(request: Request, *, token: str | None = None, name: str | None = None):
    settings = request.app.state.settings
    browser_url = f"{request.url.scheme}://{request.headers.get('host', f'localhost:{settings.port}')}".rstrip("/")
    candidates = discover(settings.public_url, browser_url, settings.port)
    chosen = default_url(candidates, settings.public_url, browser_url)
    snippets = [
        {"id": s.id, "label": s.label, "hint": s.hint, "template": s.text, "rendered": s.text.replace(SERVER, chosen)}
        for s in build_snippets(token)
    ]
    response = render(
        request, "setup.html", nav=True, active="setup",
        token=token, name=name, candidates=candidates, chosen=chosen, snippets=snippets,
        server_sentinel=SERVER, workflow_text=AGENTS_MD_TEXT,
        chosen_is_loopback=is_loopback(host_of(chosen)),
        listens_on_loopback=is_loopback(settings.host),
    )
    if token:
        response.headers["Cache-Control"] = "no-store"
    return response


@protected.get("/setup")
def setup_page(request: Request):
    return render_setup(request)
