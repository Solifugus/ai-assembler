"""Stage 3: the tools are typed, listed and idempotent, driven by the SDK's own client."""

from mcp import Client

from <project>.mcp.server import build_mcp_server


async def test_tools_are_listed_with_input_and_output_schemas():
    async with Client(build_mcp_server()) as client:
        tools = (await client.list_tools()).tools
    assert len(tools) >= 2
    for tool in tools:
        assert tool.input_schema is not None, f"{tool.name} has no input schema"
        assert tool.output_schema is not None, f"{tool.name} returns a bare value; use a model"


async def test_a_creating_tool_called_twice_creates_once():
    """Pick your creating tool and its arguments; the second call returns the same
    thing as the first rather than a second one."""
    async with Client(build_mcp_server()) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        creating = [name for name in tools if name.startswith(("create", "add", "register"))]
        assert creating, "name the creating tool create_*, add_* or register_*"
        # Replace with a real call, twice, and compare the results:
        # first = await client.call_tool(creating[0], {...}); second = ...; assert first == second
        raise AssertionError("call your creating tool twice and compare the results")
