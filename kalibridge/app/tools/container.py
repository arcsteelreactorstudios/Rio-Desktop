"""Tools for the Kali container as a whole."""

from typing import Annotated, Any

from fastmcp import FastMCP
from pydantic import Field

from ..context import Context


def register(mcp: FastMCP, context: Context) -> None:
    docker = context.docker

    @mcp.tool(annotations={"readOnlyHint": True})
    async def container_status() -> dict[str, Any]:
        """Show whether the Kali container is running and healthy, and its persistent volumes."""
        return await docker.status()

    @mcp.tool(annotations={"destructiveHint": True})
    async def container_restart() -> dict[str, Any]:
        """Restart Kali, or start it if it is stopped. Ends all terminal sessions and processes.
        Files, installed apt packages and Python packages are kept."""
        return await docker.restart()

    @mcp.tool(annotations={"readOnlyHint": True})
    async def container_logs(lines: Annotated[int, Field(ge=1, le=5000)] = 100) -> dict[str, Any]:
        """Read the container's log: startup, shutdown and package restoration."""
        return {"lines": await docker.logs(lines)}
