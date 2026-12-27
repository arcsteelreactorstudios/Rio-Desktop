"""Filesystem tools, over the whole Kali filesystem. Relative paths start at /workspace."""

from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from pydantic import Field

from ..context import WORKSPACE, Context, absolute

Path = Annotated[str, Field(min_length=1, description="Absolute, or relative to /workspace. ~ is /root.")]
Permissions = Annotated[str | None, Field(pattern="^[0-7]{3,4}$", description="Octal mode, e.g. 755.")]
READ = {"readOnlyHint": True}
DESTRUCTIVE = {"destructiveHint": True}


def register(mcp: FastMCP, context: Context) -> None:
    agent = context.docker.agent

    @mcp.tool(annotations=READ)
    async def file_list(
        path: Path = WORKSPACE,
        recursive: bool = False,
        pattern: Annotated[str | None, Field(description="Only names matching this wildcard, e.g. *.py.")] = None,
        show_hidden: bool = True,
        limit: Annotated[int, Field(ge=1, le=10000)] = 500,
    ) -> dict[str, Any]:
        """List a directory with type, size, mode and modification time."""
        return await agent("list", path=absolute(path), recursive=recursive, pattern=pattern,
                           show_hidden=show_hidden, limit=limit)

    @mcp.tool(annotations=READ)
    async def file_read(
        path: Path,
        format: Annotated[Literal["text", "base64", "json", "yaml", "csv"], Field(description="json, yaml and csv are parsed and returned as data; base64 is for binary files.")] = "text",
        offset: Annotated[int, Field(ge=0, description="Lines (text), rows (csv) or bytes (base64) to skip.")] = 0,
        limit: Annotated[int | None, Field(ge=1, description="Lines, rows or bytes to return. Default: 2000 lines or rows, 1 MB.")] = None,
    ) -> dict[str, Any]:
        """Read a file. If next_offset is set there is more; pass it as offset to continue."""
        return await agent("read", path=absolute(path), format=format, offset=offset, limit=limit)

    @mcp.tool(annotations=DESTRUCTIVE)
    async def file_write(
        path: Path,
        content: Annotated[str | None, Field(description="Text to write, or base64 with format='base64'.")] = None,
        data: Annotated[Any, Field(description="Instead of content: a value to save as format json, yaml or csv (a list of objects).")] = None,
        format: Literal["text", "base64", "json", "yaml", "csv"] = "text",
        mode: Annotated[Literal["overwrite", "append", "create"], Field(description="'create' fails if the file exists.")] = "overwrite",
        permissions: Permissions = None,
    ) -> dict[str, Any]:
        """Create or write a file. Missing parent directories are created."""
        return await agent("write", path=absolute(path), content=content, data=data, format=format,
                           mode=mode, permissions=permissions)

    @mcp.tool(annotations=DESTRUCTIVE)
    async def file_edit(
        path: Path,
        old_text: Annotated[str, Field(description="Exact text to replace. Must be unique unless replace_all is set.")],
        new_text: str,
        replace_all: bool = False,
    ) -> dict[str, Any]:
        """Replace text in a file, leaving the rest untouched."""
        return await agent("edit", path=absolute(path), old_text=old_text, new_text=new_text, replace_all=replace_all)

    @mcp.tool(annotations=DESTRUCTIVE)
    async def file_delete(path: Path, recursive: bool = False) -> dict[str, Any]:
        """Delete a file, symlink or directory. A directory with contents needs recursive=true."""
        return await agent("delete", path=absolute(path), recursive=recursive)

    @mcp.tool
    async def file_copy(source: Path, destination: Path, overwrite: bool = False) -> dict[str, Any]:
        """Copy a file or a whole directory. If destination is a directory, copies into it."""
        return await agent("copy", source=absolute(source), destination=absolute(destination),
                           overwrite=overwrite, wait=3600)

    @mcp.tool(annotations=DESTRUCTIVE)
    async def file_move(source: Path, destination: Path, overwrite: bool = False) -> dict[str, Any]:
        """Move or rename a file or directory. If destination is a directory, moves into it."""
        return await agent("move", source=absolute(source), destination=absolute(destination),
                           overwrite=overwrite, wait=3600)

    @mcp.tool(annotations=READ)
    async def file_search(
        path: Path = WORKSPACE,
        name: Annotated[str | None, Field(description="Wildcard for file names, e.g. *.conf.")] = None,
        content: Annotated[str | None, Field(description="Regular expression to find inside files.")] = None,
        ignore_case: bool = False,
        limit: Annotated[int, Field(ge=1, le=5000)] = 200,
    ) -> dict[str, Any]:
        """Search a directory tree by file name, by content, or both."""
        return await agent("search", path=absolute(path), name=name, content=content,
                           ignore_case=ignore_case, limit=limit, wait=600)

    @mcp.tool
    async def directory_create(path: Path, permissions: Permissions = None) -> dict[str, Any]:
        """Create a directory and any missing parents. Fine if it already exists."""
        return await agent("mkdir", path=absolute(path), permissions=permissions)

    @mcp.tool(annotations=READ)
    async def file_metadata(path: Path, checksum: Annotated[bool, Field(description="Add the SHA-256.")] = False) -> dict[str, Any]:
        """Inspect a file: size, owner, permissions, times, link target and detected content type."""
        return await agent("metadata", path=absolute(path), checksum=checksum, wait=600)

    @mcp.tool
    async def archive_create(
        sources: Annotated[list[Path], Field(min_length=1)],
        archive: Annotated[str, Field(description="Target ending in .zip, .tar, .tar.gz, .tgz, .tar.bz2 or .tar.xz.")],
    ) -> dict[str, Any]:
        """Pack files and directories into an archive."""
        return await agent("archive_create", sources=[absolute(s) for s in sources], archive=absolute(archive), wait=3600)

    @mcp.tool
    async def archive_extract(archive: Path, destination: Path) -> dict[str, Any]:
        """Unpack a zip or tar archive into a directory, which is created if missing."""
        return await agent("archive_extract", archive=absolute(archive), destination=absolute(destination), wait=3600)
