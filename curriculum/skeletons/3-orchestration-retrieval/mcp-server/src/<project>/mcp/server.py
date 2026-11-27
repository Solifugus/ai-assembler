"""The project's tools over MCP, from the same functions the API calls.

Stage 3, task "Expose the tools over MCP" (lesson 3, §3). MCP is the open protocol
agents and editors speak; one server makes the same operations available to Claude
Code, to an IDE and to any agent, and each tool has a typed input and output schema
drawn from its signature. Tools call the service functions in-process, never the HTTP
API, so one process holds one truth. Every tool is idempotent: a client that retries
must not create duplicates.

To write: `build_mcp_server()` creates an `MCPServer`, registers at least two tools
with typed parameters and a Pydantic return type (the SDK derives both schemas), and
returns it. Serve it on stdio from your CLI (`<project> mcp`) and drive it from a client
that is not your UI: `claude mcp add <project> -- uv run <project> mcp`.
"""

from mcp.server import MCPServer


def build_mcp_server() -> MCPServer:
    """The server with its tools registered."""
    raise NotImplementedError("stage 3: tools with typed schemas, idempotent")
