"""What the tools and the dashboard share: one Docker manager, one set of sessions."""

import posixpath
from dataclasses import dataclass

from .audit import AuditLog
from .config import Config
from .docker_manager import DockerManager
from .session_manager import ExecutionResult, SessionManager

WORKSPACE = "/workspace"


def absolute(path: str) -> str:
    """Resolve a path the way a shell sitting in /workspace would."""
    if path == "~" or path.startswith("~/"):
        path = "/root" + path[1:]
    return posixpath.normpath(posixpath.join(WORKSPACE, path))


@dataclass(frozen=True)
class Context:
    config: Config
    docker: DockerManager
    sessions: SessionManager
    audit: AuditLog

    async def run(self, argv: list[str], *, script: str | None = None, cwd: str = WORKSPACE,
                  env: dict[str, str] | None = None, stdin: str | None = None,
                  timeout: float | None = None) -> ExecutionResult:
        """Run one process to completion, outside any session."""
        timeout = timeout or self.config.default_timeout
        result = await self.docker.agent(
            "exec", argv=argv, script=script, cwd=absolute(cwd), env=env, stdin=stdin,
            timeout=timeout, max_output=self.config.max_output_chars, wait=timeout + 20,
        )
        timed_out = result.pop("timed_out")
        return ExecutionResult(
            **result, status="timed_out" if timed_out else "completed", cwd=absolute(cwd),
            truncated=bool(result["full_output_files"]),
            note=f"Stopped after {timeout:g} seconds. Raise timeout, or run it with background=true."
            if timed_out else None,
        )

    async def run_in_background(self, name: str, command: str, cwd: str | None,
                                env: dict[str, str] | None = None) -> ExecutionResult:
        """Run a command in a session of its own and return while it is still going."""
        session = await self.sessions.create(name[:60], cwd=absolute(cwd or WORKSPACE), env=env)
        return await session.execute(command, 1, self.config.max_output_chars, separate_stderr=False)
