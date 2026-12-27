"""Python tools, on the persistent environment at /opt/python/venv or any virtualenv."""

import json
import shlex
from typing import Annotated, Any

from fastmcp import FastMCP
from pydantic import Field

from ..context import WORKSPACE, Context, absolute
from ..docker_manager import KaliError
from ..session_manager import ExecutionResult
from .terminal import Timeout

DEFAULT_VENV = "/opt/python/venv"
Venv = Annotated[str | None, Field(description="Path of a virtualenv. Default: the shared persistent environment, which has NumPy, SymPy, Pandas, Matplotlib, SciPy, scikit-learn, Requests, BeautifulSoup, Pillow and Jupyter.")]


def _environment(venv: str | None) -> dict[str, str]:
    path = absolute(venv) if venv else DEFAULT_VENV
    return {
        "VIRTUAL_ENV": path,
        "PATH": f"{path}/bin:/root/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONUNBUFFERED": "1",
    }


def _python(venv: str | None) -> str:
    return _environment(venv)["VIRTUAL_ENV"] + "/bin/python"


def register(mcp: FastMCP, context: Context) -> None:
    @mcp.tool
    async def python_execute(
        code: Annotated[str, Field(min_length=1)],
        timeout: Timeout = None,
        cwd: str = WORKSPACE,
        venv: Venv = None,
        stdin: str | None = None,
    ) -> ExecutionResult:
        """Run Python code in a fresh interpreter in Kali and return what it prints, or its
        traceback. Print what you want to see. Variables do not carry over to the next call;
        to keep them, run python3 in a terminal session. Save charts to a file with savefig."""
        env = {**_environment(venv), "PYTHONPATH": absolute(cwd)}
        return await context.run([_python(venv)], script=code, cwd=cwd, env=env, stdin=stdin, timeout=timeout)

    @mcp.tool
    async def python_run_script(
        path: Annotated[str, Field(description="Script to run; relative paths start at /workspace.")],
        args: list[str] = [],
        timeout: Timeout = None,
        cwd: Annotated[str | None, Field(description="Default: the script's own directory.")] = None,
        venv: Venv = None,
        env: dict[str, str] | None = None,
        stdin: str | None = None,
        background: Annotated[bool, Field(description="Run it in a terminal session of its own and return at once with the session_id.")] = False,
    ) -> ExecutionResult:
        """Run an existing Python script in Kali."""
        script = absolute(path)
        directory = absolute(cwd) if cwd else script.rpartition("/")[0] or "/"
        environment = {**_environment(venv), **(env or {})}
        argv = [_python(venv), script, *args]
        if background:
            if stdin is not None:
                raise KaliError("stdin cannot be combined with background. Use terminal_send_input.")
            return await context.run_in_background(path, shlex.join(argv), directory, environment)
        return await context.run(argv, cwd=directory, env=environment, stdin=stdin, timeout=timeout)

    @mcp.tool
    async def python_install_dependencies(
        packages: Annotated[list[str], Field(description="Requirement specifiers, e.g. ['polars', 'httpx>=0.27'].")] = [],
        requirements_file: str | None = None,
        venv: Venv = None,
        upgrade: bool = False,
        timeout: Annotated[float, Field(gt=0, le=7200)] = 600,
    ) -> ExecutionResult:
        """Install Python packages with uv. They persist across container restarts and rebuilds."""
        if not packages and not requirements_file:
            raise KaliError("Give packages, a requirements_file, or both.")
        argv = ["uv", "pip", "install", "--python", _python(venv)]
        if upgrade:
            argv.append("--upgrade")
        if requirements_file:
            argv += ["--requirements", absolute(requirements_file)]
        return await context.run([*argv, *packages], timeout=timeout)

    @mcp.tool
    async def python_create_venv(
        path: Annotated[str, Field(description="Where to create it, e.g. /workspace/project/.venv.")],
        packages: list[str] = [],
        python_version: Annotated[str, Field(description="Any version uv can provide, e.g. 3.12; it is downloaded if needed.")] = "3.13",
        timeout: Annotated[float, Field(gt=0, le=7200)] = 600,
    ) -> ExecutionResult:
        """Create a virtualenv, with pip, and optionally install packages into it. Pass its path
        as venv to the other python tools, or activate it in a terminal session."""
        target = absolute(path)
        result = await context.run(["uv", "venv", "--seed", "--python", python_version, target], timeout=timeout)
        if packages and result.exit_code == 0:
            result = await context.run(["uv", "pip", "install", "--python", _python(target), *packages], timeout=timeout)
        return result

    @mcp.tool(annotations={"readOnlyHint": True})
    async def python_list_packages(venv: Venv = None) -> dict[str, Any]:
        """List the packages and versions installed in a Python environment."""
        result = await context.docker.agent(
            "exec", argv=["uv", "pip", "list", "--format", "json", "--python", _python(venv)], script=None,
            cwd="/", env=None, stdin=None, timeout=60, max_output=5_000_000, wait=70)
        if result["exit_code"] != 0:
            raise KaliError(result["stderr"].strip())
        packages = {p["name"]: p["version"] for p in json.loads(result["stdout"])}
        return {"python": _python(venv), "packages": packages, "count": len(packages)}
