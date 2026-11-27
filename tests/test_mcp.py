"""The MCP server, driven by the SDK's client in-process: a client that is not our UI."""

from contextlib import asynccontextmanager

from mcp import Client

from assembler.mcp import build_mcp_server
from assembler.service import Assembler
from tests.conftest import GOOD_ANSWER
from tests.fakes import FakeProvider


@asynccontextmanager
async def connected(settings):
    """A client connected in-process. Entered inside each test so the SDK's task group
    opens and closes in one task, which anyio requires."""
    settings.default_provider = "fake"
    fake = FakeProvider(structured_texts=[GOOD_ANSWER])
    assembler = Assembler(settings, providers={"fake": fake})
    server = build_mcp_server(assembler, own_lifecycle=True)
    async with Client(server) as client:
        yield client


async def test_tools_are_listed_with_schemas(settings):
    async with connected(settings) as mcp_client:
        tools = {t.name: t for t in (await mcp_client.list_tools()).tools}
        assert {"list_stages", "create_project", "run_gate", "run_pipeline", "ask_tutor"} <= set(
            tools
        )
        assert tools["create_project"].input_schema["required"] == ["name", "root"]
        assert tools["run_gate"].output_schema is not None


async def test_stages_projects_and_gate_through_mcp(settings, project_dir):
    async with connected(settings) as mcp_client:
        stages = await mcp_client.call_tool("list_stages", {})
        assert stages.structured_content["result"][0]["id"] == "1-foundation"

        created = await mcp_client.call_tool(
            "create_project", {"name": "Demo", "root": str(project_dir)}
        )
        assert not created.is_error
        project = created.structured_content
        assert project["package"] == "demo"

        gate = await mcp_client.call_tool("run_gate", {"project_id": project["id"]})
        assert gate.structured_content["passed"] is False

        missing = await mcp_client.call_tool("run_gate", {"project_id": "nope"})
        assert missing.is_error


async def test_tutor_through_mcp(settings):
    async with connected(settings) as mcp_client:
        answer = await mcp_client.call_tool(
            "ask_tutor", {"stage_id": "1-foundation", "question": "SSE or WebSockets?"}
        )
        assert answer.structured_content["next_task"] == "streaming-endpoint"
        usage = await mcp_client.call_tool("usage", {})
        purposes = [u["purpose"] for u in usage.structured_content["recent"]]
        assert purposes == ["retrieval.query", "tutor.ask"]
