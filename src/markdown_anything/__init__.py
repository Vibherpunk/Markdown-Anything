"""Markdown-Anything: Making the entire web agent-native."""

__version__ = "0.1.0"

from .mcp_server import MCPServer, run_mcp_server
from .models import (
    Action,
    DiscoverReport,
    FormAction,
    FormField,
    IMDFDocument,
    ResolutionTier,
)
from .tools import (
    ToolDispatcher,
    dispatch_tool,
    get_anthropic_tools,
    get_mcp_tools,
    get_openai_tools,
)

__all__ = [
    "__version__",
    "Action",
    "DiscoverReport",
    "FormAction",
    "FormField",
    "IMDFDocument",
    "MCPServer",
    "ResolutionTier",
    "ToolDispatcher",
    "dispatch_tool",
    "get_anthropic_tools",
    "get_mcp_tools",
    "get_openai_tools",
    "run_mcp_server",
]
