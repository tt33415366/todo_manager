from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from ..config import Settings
from ..domain.db import init_db, make_engine, sqlite_url
from ..web import install_web
from ..web.render import make_templates
from ..web.session import load_secret
from .auth import AgentAuthMiddleware
from .mcp_app import build_mcp


class McpOnly:
    """Forwards only the MCP endpoint to the wrapped app; every other path is a plain 404."""

    def __init__(self, app, path: str = "/mcp"):
        self.app = app
        self.path = path

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] == "http" and scope["path"].removeprefix(scope.get("root_path", "")) != self.path:
            await send({
                "type": "http.response.start",
                "status": 404,
                "headers": [(b"content-type", b"text/plain; charset=utf-8")],
            })
            await send({"type": "http.response.body", "body": b"Not found"})
            return
        await self.app(scope, receive, send)


def create_app(settings: Settings, engine: Engine | None = None) -> FastAPI:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = engine or make_engine(sqlite_url(settings.data_dir))
    init_db(engine)
    with Session(engine) as session:
        secret = load_secret(session)
        session.commit()
    session_factory = sessionmaker(engine)

    mcp = build_mcp(session_factory)
    mcp_asgi = mcp.streamable_http_app()  # must be created before mcp.session_manager is used

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="todo-manager", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.session_secret = secret
    app.state.display_tz = None  # None = the server's local time zone
    app.state.templates = make_templates()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    install_web(app)

    # Keep this catch-all mount last: every route added above is matched first.
    app.mount("/", McpOnly(AgentAuthMiddleware(mcp_asgi, session_factory)))
    return app
