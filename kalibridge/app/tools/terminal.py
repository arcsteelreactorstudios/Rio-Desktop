"""Terminal tools: arbitrary commands, one-shot or in persistent sessions."""

from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from pydantic import Field

from ..context import Context, absolute
from ..docker_manager import KaliError
from ..session_manager import KEYS, ExecutionResult, Key, SessionInfo, clip, in_session, plain_text

SessionId = Annotated[str, Field(description="ID returned by terminal_create_session.")]
Timeout = Annotated[float | None, Field(gt=0, le=86400, description="Seconds to wait. Default: 50.")]


def register(mcp: FastMCP, context: Context) -> None:
    sessions, limit = context.sessions, context.config.max_output_chars

    @mcp.tool
    async def terminal_execute(
        command: Annotated[str, Field(min_length=1, description="Any shell code: pipes, redirection, loops, heredocs, several lines.")],
        session_id: Annotated[str | None, Field(description="Run in this persistent session. Without it, the command runs in a fresh shell and leaves no state behind.")] = None,
        timeout: Timeout = None,
        cwd: Annotated[str | None, Field(description="Directory to run in. In a session this moves the session there.")] = None,
        env: Annotated[dict[str, str] | None, Field(description="Extra environment variables. In a session they stay exported.")] = None,
        stdin: Annotated[str | None, Field(description="Text to feed to standard input. One-shot commands only; in a session use terminal_send_input.")] = None,
        shell: Annotated[str, Field(description="Shell for one-shot commands, e.g. bash, zsh, sh.")] = "bash",
        background: Annotated[bool, Field(description="Start it in a session of its own and return at once with its session_id. For servers, listeners and long jobs.")] = False,
        separate_stderr: Annotated[bool, Field(description="In a session, return stderr apart from stdout. Leave off for interactive programs.")] = False,
    ) -> ExecutionResult:
        """Run any command as root in Kali Linux.

        For several related steps create a session with terminal_create_session and pass its
        session_id: directory, variables, virtualenvs and background jobs then carry over from
        one command to the next. A one-shot command is killed when it reaches its timeout. A
        command in a session is not: it keeps running, the result says status 'running', and
        you follow it with terminal_status or answer its prompts with terminal_send_input."""
        if background:
            if stdin is not None:
                raise KaliError("stdin cannot be combined with background. Use terminal_send_input.")
            if session_id is None:
                return await context.run_in_background(command, command, cwd, env)
            timeout = 1
        if session_id is None:
            return await context.run([shell], script=command, cwd=cwd or "/workspace", env=env, stdin=stdin, timeout=timeout)
        if stdin is not None:
            raise KaliError("stdin is for one-shot commands. In a session, run the command and then use terminal_send_input.")
        return await sessions.get(session_id).execute(
            in_session(command, absolute(cwd) if cwd else None, env),
            timeout or context.config.default_timeout, limit, separate_stderr)

    @mcp.tool
    async def terminal_create_session(
        name: Annotated[str, Field(max_length=60, description="A label to recognise it by.")] = "",
        shell: Literal["bash", "zsh"] = "bash",
        cwd: str = "/workspace",
        env: dict[str, str] | None = None,
    ) -> SessionInfo:
        """Open a persistent root terminal in Kali. It stays open, with all its state, until it
        is terminated or the container restarts. Open as many as you need; they run in parallel."""
        return (await sessions.create(name, shell, absolute(cwd), env)).info()

    @mcp.tool(annotations={"readOnlyHint": True})
    async def terminal_status(
        session_id: SessionId,
        offset: Annotated[int | None, Field(ge=0, description="Return output from this point on, normally the next_offset of an earlier result. Default: the output of the latest command.")] = None,
        wait: Annotated[float, Field(ge=0, le=3600, description="Wait up to this many seconds for the running command to finish.")] = 0,
    ) -> dict[str, Any]:
        """Check on a session: whether its command is still running, its exit code, its
        processes, and its output so far."""
        session = sessions.get(session_id)
        run = session.commands[-1] if session.commands else None
        if wait and run:
            await session.until(lambda: run.finished, wait)
        result: dict[str, Any] = {"session": session.info().model_dump(), "processes": []}
        if run:
            result["command"] = session.result(run, limit, since=offset).model_dump(exclude_none=True)
        elif offset is not None:
            result["output"] = clip(plain_text(session.slice(offset)), limit)[0]
        if not session.ended:
            result.update(await context.docker.agent("session_processes", shell_pid=session.pid))
        return result

    @mcp.tool(annotations={"readOnlyHint": True})
    async def terminal_history(
        session_id: SessionId,
        limit: Annotated[int, Field(ge=1, le=500)] = 50,
        include_output: Annotated[bool, Field(description="Add up to 2000 characters of each command's output.")] = False,
    ) -> dict[str, Any]:
        """List the commands run in a session, oldest first, with exit codes and durations."""
        session = sessions.get(session_id)
        history = []
        for run in session.commands[-limit:]:
            item = {"command_id": run.id, "command": run.text, "started_at": run.started_at,
                    "exit_code": run.exit_code, "finished": run.finished,
                    "duration_seconds": round(run.duration, 3) if run.finished else None}
            if include_output:
                item["output"] = session.result(run, 2000).stdout
            history.append(item)
        return {"session_id": session.id, "commands": history, "total": len(session.commands)}

    @mcp.tool
    async def terminal_send_input(
        session_id: SessionId,
        text: Annotated[str, Field(description="Text to type.")] = "",
        enter: Annotated[bool, Field(description="Press Enter after the text.")] = True,
        keys: Annotated[list[Key], Field(description="Keys to press after the text, in order. When given, Enter is only pressed if listed.")] = [],
        wait: Annotated[float, Field(ge=0, le=3600, description="Longest time to collect the response, in seconds. Returns earlier once the program goes quiet.")] = 5,
    ) -> dict[str, Any]:
        """Type into a session, as at a keyboard: answer a prompt, drive a REPL such as python3,
        msfconsole or a database client, or press keys like ctrl-c. Returns the response."""
        ending = "".join(KEYS[k] for k in keys) if keys else "\r" if enter else ""
        return await sessions.get(session_id).send(text.replace("\n", "\r") + ending, wait, limit)

    @mcp.tool(annotations={"destructiveHint": True})
    async def terminal_terminate(
        session_id: SessionId,
        scope: Annotated[Literal["session", "command"], Field(description="'command' stops only what is running and keeps the session.")] = "session",
    ) -> dict[str, Any]:
        """End a session with everything running in it, or stop just its current command
        (interrupt first, then terminate, then kill)."""
        session = sessions.get(session_id)
        if scope == "session":
            await session.close()
            return {"terminated": "session", "session": session.info().model_dump()}
        run = session.current
        if run is None:
            return {"terminated": None, "note": "No command was running.", "session": session.info().model_dump()}
        outcome = await context.docker.agent("session_stop_command", shell_pid=session.pid)
        await session.until(lambda: run.finished, 3)
        return {"terminated": "command" if run.finished else None, **outcome,
                "command": session.result(run, limit).model_dump(exclude_none=True)}

    @mcp.tool(annotations={"readOnlyHint": True})
    async def terminal_list_sessions(include_ended: bool = False) -> dict[str, Any]:
        """List terminal sessions, including those opened by other agents or the dashboard."""
        found = [s.model_dump() for s in sessions.list(include_ended)]
        return {"sessions": found, "count": len(found)}
