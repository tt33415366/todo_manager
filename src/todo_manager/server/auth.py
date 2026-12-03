import json
from contextvars import ContextVar

from sqlalchemy.orm import Session, sessionmaker

from ..domain.actors import Actor
from ..domain.tokens import verify_agent_token

current_actor: ContextVar[Actor | None] = ContextVar("current_actor", default=None)


class AgentAuthMiddleware:
    """Authenticates every http request reaching the wrapped app with an Agent Token (fail closed).

    No path matching: the wrapped app's routing depends on root_path, so comparing paths here is bypassable.
    Non-http scopes (lifespan) pass through.
    """

    def __init__(self, app, session_factory: sessionmaker[Session]):
        self.app = app
        self.session_factory = session_factory

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        actor = self._authenticate(dict(scope["headers"]).get(b"authorization", b"").decode("latin-1"))
        if actor is None:
            body = json.dumps({"error": "A valid Agent Token is required"}).encode()
            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")],
            })
            await send({"type": "http.response.body", "body": body})
            return

        reset = current_actor.set(actor)
        try:
            await self.app(scope, receive, send)
        finally:
            current_actor.reset(reset)

    def _authenticate(self, header: str) -> Actor | None:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        with self.session_factory() as session:
            row = verify_agent_token(session, token.strip())
            session.commit()
            return Actor.agent(row.name) if row is not None else None
