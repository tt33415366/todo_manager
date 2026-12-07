from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles

from ..domain.errors import DomainError, NotFoundError, PermissionDenied
from .deps import LoginRequired
from .local import local_session
from .render import WEB_DIR, render
from .router import mutating, protected, public


def install_web(app: FastAPI) -> None:
    from . import config_page, history, list_forms, lists, login, overview, projects_page, schedule, setup_page, task_forms, tokens_page  # noqa: F401  (importing registers the routes)

    app.middleware("http")(local_session)
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    app.include_router(public)
    app.include_router(protected)
    app.include_router(mutating)

    @app.exception_handler(LoginRequired)
    async def login_required(request: Request, _exc: LoginRequired):
        if request.headers.get("HX-Request"):
            return Response(status_code=401, headers={"HX-Redirect": "/login"})
        if request.method != "GET":
            return RedirectResponse("/login", status_code=303)
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?next={quote(target, safe='')}", status_code=303)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, _exc: RequestValidationError):
        if request.method == "GET":
            return render(request, "error.html", status_code=404, message="Not Found")
        return render(request, "error.html", status_code=400, message="Invalid form data")

    @app.exception_handler(OverflowError)
    async def id_out_of_range(request: Request, _exc: OverflowError):
        return render(request, "error.html", status_code=404, message="Not Found")

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        if isinstance(exc, NotFoundError):
            status = 404
        elif isinstance(exc, PermissionDenied):
            status = 403
        else:
            status = 400
        remaining = getattr(exc, "details", {}).get("remaining_tasks", [])
        return render(request, "error.html", status_code=status, message=str(exc), remaining=remaining)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return render(request, "error.html", status_code=exc.status_code, message=str(exc.detail))
