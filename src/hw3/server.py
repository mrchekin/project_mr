"""Project MCP server: stdio only, no network or scientific-file writes."""
from __future__ import annotations
import os
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from src.hw3.core import ROOT, DESCRIPTION, atomic, event, query, sha

def output_dir() -> Path:
    folder = Path(os.environ.get("HW3_RUN_DIR", ROOT / "results/hw3/runs/manual")).resolve()
    folder.relative_to((ROOT / "results/hw3").resolve())
    folder.mkdir(parents=True, exist_ok=True)
    return folder

mcp = FastMCP("soil-indicators", log_level="ERROR")

@mcp.tool(name="query_soil_indicators", description=DESCRIPTION)
def query_soil_indicators(category: str = "", sensitivity: str = "",
                          sensitivity_target: str = "") -> dict:
    folder = output_dir()
    attempt = int(os.environ.get("HW3_ATTEMPT", "0"))
    event(folder, "tool_call", attempt=attempt, name="query_soil_indicators",
          arguments={"category": category, "sensitivity": sensitivity,
                     "sensitivity_target": sensitivity_target})
    if os.environ.get("HW3_INJECT_DROP") == "1":
        try:
            fd = os.open(folder / "drop.used", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
            event(folder, "mcp_transport_drop", attempt=attempt,
                  reason="controlled process exit before tool response", exit_code=75)
            os._exit(75)
    result = query(category, sensitivity, sensitivity_target)
    atomic(folder / "tool_result.json", result)
    event(folder, "tool_completed", attempt=attempt, row_count=result["row_count"],
          result_sha256=sha(folder / "tool_result.json"))
    return result

if __name__ == "__main__":
    event(output_dir(), "mcp_started", pid=os.getpid(),
          attempt=int(os.environ.get("HW3_ATTEMPT", "0")))
    mcp.run(transport="stdio")
