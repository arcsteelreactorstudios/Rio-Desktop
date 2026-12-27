"""The one place that talks to Docker, and only ever about the Kali container."""

import asyncio
import json
import logging
from collections.abc import Awaitable
from typing import Any

import aiodocker
from aiodocker.exceptions import DockerError
from fastmcp.exceptions import ToolError

log = logging.getLogger("kalibridge.docker")

AGENT = ["/usr/bin/python3", "-I", "/opt/kalibridge/agent.py"]


class KaliError(ToolError):
    """A failure whose message is written for the calling AI and passed through to it."""


class DockerManager:
    def __init__(self, container_name: str) -> None:
        self.name = container_name
        self._docker: aiodocker.Docker | None = None

    async def open(self) -> None:
        self._docker = aiodocker.Docker()

    async def close(self) -> None:
        if self._docker:
            await self._docker.close()

    @property
    def _container(self) -> aiodocker.containers.DockerContainer:
        assert self._docker, "DockerManager.open() was not called"
        return self._docker.containers.container(self.name)

    async def _call[T](self, operation: Awaitable[T]) -> T:
        """Await a Docker API call, turning its failures into advice."""
        try:
            return await operation
        except DockerError as error:
            if error.status == 404:
                raise KaliError(f"The Kali container '{self.name}' does not exist. Run start.ps1.") from error
            if error.status == 409:
                raise KaliError("The Kali container is not running. Use container_restart to start it.") from error
            raise KaliError(f"Docker error: {error.message}") from error
        except OSError as error:
            raise KaliError(f"Cannot reach the Docker engine: {error}") from error

    # --- running things inside Kali ---

    async def agent(self, op: str, *, wait: float = 60, **params: Any) -> dict[str, Any]:
        """Run one operation of kali/agent.py and return its result.

        `wait` is how long the operation may take; operations that run a command enforce
        the command's own timeout inside the container and pass a slightly longer wait."""
        request = json.dumps({"op": op, "params": params}).encode()
        output = {1: bytearray(), 2: bytearray()}
        try:
            async with asyncio.timeout(wait):
                execution = await self._call(self._container.exec(AGENT, stdin=True))
                async with execution.start() as stream:
                    await stream.write_in(b"%d\n%s" % (len(request), request))
                    while message := await stream.read_out():
                        output[message.stream] += message.data
        except TimeoutError:
            raise KaliError(f"Kali did not answer within {wait:.0f} seconds.") from None
        except DockerError as error:
            raise KaliError(f"Docker error: {error.message}") from error
        try:
            reply = json.loads(output[1])
        except ValueError:
            detail = (output[2] or output[1]).decode("utf-8", "replace").strip()[-500:]
            raise KaliError(f"The Kali agent failed: {detail or 'no output (was the container stopped?)'}") from None
        if not reply["ok"]:
            raise KaliError(reply["error"])
        return reply["result"]

    async def open_terminal(self, argv: list[str], cwd: str, env: dict[str, str]):
        """Start argv on a new pseudo-terminal. Returns (exec, connected stream)."""
        execution = await self._call(
            self._container.exec(argv, stdin=True, tty=True, workdir=cwd, environment=env)
        )
        stream = execution.start()
        await self._call(stream._init())
        return execution, stream

    # --- lifecycle ---

    async def status(self) -> dict[str, Any]:
        info = await self._call(self._container.show())
        state = info["State"]
        return {
            "name": self.name,
            "id": info["Id"][:12],
            "image": info["Config"]["Image"],
            "state": state["Status"],
            "running": state["Running"],
            "health": state.get("Health", {}).get("Status"),
            "started_at": state["StartedAt"],
            "finished_at": None if state["Running"] else state["FinishedAt"],
            "exit_code": None if state["Running"] else state["ExitCode"],
            "restart_count": info["RestartCount"],
            "volumes": [{"path": m["Destination"], "source": m.get("Name") or m["Source"]} for m in info["Mounts"]],
        }

    async def start(self) -> dict[str, Any]:
        await self._call(self._container.start())
        return await self._wait_healthy()

    async def stop(self) -> dict[str, Any]:
        await self._call(self._container.stop(t=10))
        return await self.status()

    async def restart(self) -> dict[str, Any]:
        await self._call(self._container.restart(t=10))
        return await self._wait_healthy()

    async def _wait_healthy(self, timeout: float = 60) -> dict[str, Any]:
        for _ in range(int(timeout * 2)):
            status = await self.status()
            if status["health"] in ("healthy", None):
                return status
            await asyncio.sleep(0.5)
        raise KaliError(f"Kali started but is not healthy after {timeout:.0f} seconds. See container_logs.")

    async def logs(self, lines: int) -> list[str]:
        entries = await self._call(self._container.log(stdout=True, stderr=True, tail=lines))
        return "".join(entries).splitlines()

    async def stats(self) -> dict[str, Any]:
        """Resource use of the container itself, measured by Docker over about a second."""
        samples = await self._call(self._container.stats(stream=False))
        sample = samples[0] if isinstance(samples, list) else samples
        cpu, before = sample["cpu_stats"], sample["precpu_stats"]
        memory = sample.get("memory_stats", {})
        if "usage" not in memory or "system_cpu_usage" not in before:
            raise KaliError("The Kali container is not running. Use container_restart to start it.")
        used = cpu["cpu_usage"]["total_usage"] - before["cpu_usage"]["total_usage"]
        elapsed = cpu["system_cpu_usage"] - before["system_cpu_usage"]
        cpus = cpu.get("online_cpus", 1)
        # Page cache counts towards usage but is given back on demand, so leave it out.
        memory_used = memory["usage"] - memory.get("stats", {}).get("inactive_file", 0)
        networks = (sample.get("networks") or {}).values()
        return {
            "cpu_percent": round(100 * used / elapsed, 2) if elapsed > 0 else 0.0,
            "cpus": cpus,
            "memory_used_bytes": memory_used,
            "memory_limit_bytes": memory["limit"],
            "memory_percent": round(100 * memory_used / memory["limit"], 2),
            "processes": sample.get("pids_stats", {}).get("current"),
            "network_received_bytes": sum(n["rx_bytes"] for n in networks),
            "network_sent_bytes": sum(n["tx_bytes"] for n in networks),
        }
