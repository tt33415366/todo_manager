from mcp import types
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
    _advertise_tools_only(mcp)
    return mcp


def _advertise_tools_only(mcp: FastMCP) -> None:
    # The SDK derives `initialize` capabilities from the registered request handlers, so dropping
    # the prompt/resource/completion handlers is what stops them being advertised. This touches a
    # private attribute; tests/server/test_mcp_capabilities.py guards it.
    handlers = mcp._mcp_server.request_handlers
    for request_type in (
        types.ListPromptsRequest,
        types.GetPromptRequest,
        types.ListResourcesRequest,
        types.ListResourceTemplatesRequest,
        types.ReadResourceRequest,
        types.CompleteRequest,
    ):
        handlers.pop(request_type, None)
