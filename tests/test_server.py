import pytest
from mcp import Client

from shopee_mcp.server import server
from test_listings import row


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_tools_and_roundtrip(row):
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert set(tools) == {"validate_rows", "build_listings", "inspect_template", "fill_workbook"}
        assert tools["validate_rows"].annotations.read_only_hint
        assert tools["inspect_template"].annotations.read_only_hint
        assert not tools["build_listings"].annotations.read_only_hint
        assert not tools["fill_workbook"].annotations.read_only_hint
        checked = await client.call_tool("validate_rows", {"rows": [row]})
        assert checked.structured_content == {"ok": True, "errors": []}
        built = await client.call_tool("build_listings", {"rows": [row]})
        assert not built.is_error
        assert built.structured_content["variant_count"] == 14
        invalid = await client.call_tool("build_listings", {"rows": []})
        assert invalid.structured_content["ok"] is False
