"""Exercise tools/list and tools/call over an actual stdio MCP transport."""
import asyncio
import json
import os
from pathlib import Path
import sys
import uuid
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.hw3.core import atomic, query, sha

async def call(folder, drop):
    env = {**os.environ, "HW3_RUN_DIR": str(folder),
           "HW3_INJECT_DROP": "1" if drop else "0", "HW3_ATTEMPT": "0",
           "PYTHONDONTWRITEBYTECODE": "1"}
    params = StdioServerParameters(command=sys.executable,
                                  args=["-B", "-m", "src.hw3.server"], env=env, cwd=str(ROOT))
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            tools = await client.list_tools()
            assert len(tools.tools) == 1
            tool = tools.tools[0]
            assert tool.description and "sensitivity_target" in tool.inputSchema["properties"]
            result = await client.call_tool(tool.name, {})
            assert not result.isError
            assert json.loads((folder / "tool_result.json").read_text()) == query()
            return {"name": tool.name, "description": tool.description,
                    "inputSchema": tool.inputSchema}

async def main():
    folder = ROOT / "results/hw3/test_runs" / ("protocol_" + uuid.uuid4().hex)
    folder.mkdir(parents=True, exist_ok=True)
    schema = await call(folder, False)
    fault = folder.with_name(folder.name + "_drop")
    fault.mkdir(parents=True, exist_ok=True)
    failed = False
    try:
        await call(fault, True)
    except (Exception, BaseExceptionGroup):
        failed = True
    assert failed and (fault / "drop.used").exists()
    await call(fault, True)
    result = {"stdio_roundtrip": True, "drop_detected": failed,
              "new_connection_recovered": True, "schema": schema}
    atomic(ROOT / "results/hw3/protocol_result.json", result)
    print(json.dumps({"stdio_roundtrip": True, "drop_detected": failed,
                      "new_connection_recovered": True}, ensure_ascii=False))

if __name__ == "__main__":
    asyncio.run(main())
