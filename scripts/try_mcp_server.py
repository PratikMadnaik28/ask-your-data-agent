"""Start the MCP server and use it the way an AI app would.

    python scripts/try_mcp_server.py
"""
import asyncio
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

SERVER = Path(__file__).resolve().parent.parent / "src" / "mcp_server.py"
TABLE = "electricity-forecast-518920.energy.demand_hourly"


async def main() -> None:
    parameters = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
    async with Client(parameters) as client:
        tools = (await client.list_tools()).tools
        print("Tools the server offers:", ", ".join(tool.name for tool in tools))

        guide = await client.call_tool("describe_data", {})
        print("\ndescribe_data:", guide.content[0].text.splitlines()[0])

        queries = {
            "Average PJM demand in the July 2026 partition":
                f"SELECT ROUND(AVG(demand_mw)) AS avg_mw FROM `{TABLE}` "
                "WHERE balancing_authority = 'PJM' AND year_month = 202607",
            "Delete the table": f"DROP TABLE `{TABLE}`",
        }
        for title, sql in queries.items():
            result = await client.call_tool("run_sql", {"sql": sql})
            outcome = "BLOCKED" if result.is_error else "OK"
            print(f"\n{title}\n  {outcome}  {' '.join(result.content[0].text.split())}")


if __name__ == "__main__":
    asyncio.run(main())
