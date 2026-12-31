"""Share the safe SQL tool with any AI app through MCP.

MCP (Model Context Protocol) is a standard way to give tools to AI apps. The
server uses the same checks and read-only account as the agent.

    python src/mcp_server.py
"""
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from database import TABLE_GUIDE, QueryRejected, run_query

server = MCPServer(
    "us-electricity-demand",
    instructions="Read-only access to hourly US electricity demand. "
                 "Call describe_data first, then answer questions with run_sql.",
    log_level="WARNING",
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False)


@server.tool(annotations=READ_ONLY)
def describe_data() -> str:
    """Explain the electricity table: its columns, units and rules. Call this before run_sql."""
    return TABLE_GUIDE


@server.tool(annotations=READ_ONLY)
def run_sql(sql: str) -> dict:
    """Run one read-only BigQuery SELECT query on the electricity table. Returns at most 50 rows."""
    try:
        result = run_query(sql)
    except QueryRejected as reason:
        raise ToolError(str(reason)) from reason
    return {"rows": result.rows, "more_rows_exist": result.truncated}


if __name__ == "__main__":
    server.run()
