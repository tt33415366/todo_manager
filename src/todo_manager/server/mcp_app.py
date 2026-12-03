from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.orm import Session, sessionmaker

from . import tools_lists, tools_tasks
from .workflow import WORKFLOW_TEXT


def build_mcp(session_factory: sessionmaker[Session]) -> FastMCP:
    mcp = FastMCP(
        "todo-manager",
        instructions=WORKFLOW_TEXT,
        stateless_http=True,
        json_response=True,
        streamable_http_path="/mcp",
        # Agents connect from other hosts; the bearer token is the access control.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    tools_lists.register(mcp, session_factory)
    tools_tasks.register(mcp, session_factory)
    return mcp
