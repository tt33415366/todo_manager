from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from ..config import Settings
from ..domain.db import init_db, make_engine, sqlite_url
from .auth import AgentAuthMiddleware
from .mcp_app import build_mcp


def create_app(settings: Settings, engine: Engine | None = None) -> FastAPI:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = engine or make_engine(sqlite_url(settings.data_dir))
    init_db(engine)
    session_factory = sessionmaker(engine)

    mcp = build_mcp(session_factory)
    mcp_asgi = mcp.streamable_http_app()  # must be created before mcp.session_manager is used

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="todo-manager", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = session_factory

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    # Keep this catch-all mount last: routes added later (Web UI) must be registered before it.
    app.mount("/", AgentAuthMiddleware(mcp_asgi, session_factory, path="/mcp"))
    return app
