"""Read-only views of the Kali system."""

import asyncio
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from pydantic import Field

from ..context import Context, absolute

READ = {"readOnlyHint": True}


def register(mcp: FastMCP, context: Context) -> None:
    agent = context.docker.agent

    @mcp.tool(annotations=READ)
    async def system_information() -> dict[str, Any]:
        """Describe the machine: Kali release, kernel, user, CPUs, memory, uptime, Python, shells."""
        return await agent("system")

    @mcp.tool(annotations=READ)
    async def resource_monitor() -> dict[str, Any]:
        """Measure what Kali is using now: CPU, memory, disk, network traffic, process count."""
        usage, disk = await asyncio.gather(context.docker.stats(), agent("disk", path=None))
        return {**usage, "filesystems": disk["filesystems"]}

    @mcp.tool(annotations=READ)
    async def process_information(
        pid: Annotated[int | None, Field(description="Show this process in detail instead of a list.")] = None,
        filter: Annotated[str | None, Field(description="Only processes whose command line contains this.")] = None,
        sort: Literal["cpu", "memory", "pid"] = "cpu",
        limit: Annotated[int, Field(ge=1, le=1000)] = 50,
    ) -> dict[str, Any]:
        """List running processes, or inspect one. Stop processes with `kill` in the terminal."""
        return await agent("processes", pid=pid, filter=filter, sort=sort, limit=limit)

    @mcp.tool(annotations=READ)
    async def disk_information(
        path: Annotated[str | None, Field(description="Also measure what takes up space below this directory.")] = None,
    ) -> dict[str, Any]:
        """Show disk space on Kali's filesystems."""
        return await agent("disk", path=absolute(path) if path else None, wait=600)

    @mcp.tool(annotations=READ)
    async def network_information(
        check_host: Annotated[str, Field(description="Host for the DNS and connection check.")] = "kali.org",
    ) -> dict[str, Any]:
        """Show interfaces, routes, DNS servers and listening ports, and test internet access."""
        return await agent("network", host=check_host)
