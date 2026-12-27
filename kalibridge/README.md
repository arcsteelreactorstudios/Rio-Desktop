# KaliBridge Pro

A persistent Kali Linux computer that AI agents operate through MCP. The agent is root in its own
Kali container, with a real terminal, Python, files, networking and process control. Claude, Codex,
OpenClaw, Ollama-based runtimes and your own clients all use the same machine through the same
tools.

```text
AI agent -> MCP client --HTTP /mcp--> KaliBridge server --Docker API--> Kali container
                       \--STDIO bridge--/      |
                                          dashboard
```

## Start

You need Windows with [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```powershell
.\install.ps1    # once: creates .env with a token, builds the images, creates the volumes
.\start.ps1      # starts everything, checks MCP, shows the address
```

The first install downloads several GB, because it includes Kali's standard toolset
(`kali-linux-headless`). For a small Kali that you extend with `apt`, set `KALI_METAPACKAGE=` in
`.env` before installing. If Windows refuses to run the scripts, use
`powershell -ExecutionPolicy Bypass -File .\start.ps1`.

| Script | What it does |
| --- | --- |
| `start.ps1` | Starts Docker Desktop if needed, then KaliBridge. `-Open` opens the dashboard, signed in. |
| `connect.ps1 -Client codex` | Prints client configuration with your token filled in. `-Copy` puts it on the clipboard. |
| `stop.ps1` | Stops everything and keeps all state. |
| `install.ps1 -Update` | Rebuilds with the newest Kali packages. |
| `uninstall.ps1` | Removes the containers. `-RemoveVolumes` also deletes the data, after you confirm. |
| `test.ps1` | Runs the tests on a separate throwaway copy. |

Next: [connect a client](docs/clients.md).

## Tools

| Area | Tools |
| --- | --- |
| Terminal | `terminal_execute`, `terminal_create_session`, `terminal_status`, `terminal_history`, `terminal_send_input`, `terminal_terminate`, `terminal_list_sessions` |
| Python | `python_execute`, `python_run_script`, `python_install_dependencies`, `python_create_venv`, `python_list_packages` |
| Files | `file_list`, `file_read`, `file_write`, `file_edit`, `file_delete`, `file_copy`, `file_move`, `file_search`, `file_metadata`, `directory_create`, `archive_create`, `archive_extract` |
| System | `system_information`, `resource_monitor`, `process_information`, `disk_information`, `network_information` |
| Container | `container_status`, `container_restart`, `container_logs` |

There is no command allowlist and no approval step in KaliBridge. Your MCP client may still ask
before it calls a tool; that is a setting of the client.

### How the terminal behaves

- **Without `session_id`** a command runs in a fresh shell, with stdout and stderr separate. It is
  killed, with its children, when it reaches the timeout.
- **With `session_id`** it runs in a real interactive shell (bash or zsh) that keeps its directory,
  variables, functions and jobs. At the timeout the command *keeps running*: the result says
  `running`, and the agent follows it with `terminal_status` or types with `terminal_send_input`.
- **`background: true`** gives a long-running command a session of its own and returns at once.
- A session's output is that of a terminal, so stderr is mixed in. `separate_stderr` splits it.
- The last 4 MB of output per session are kept. Redirect to a file to keep more.
- Full-screen programs (`vim`, `htop`) work in the dashboard. An agent only sees their text, which is
  rarely useful.

Sessions belong to the server process. They survive clients disconnecting and are shared by all
clients and the dashboard, but end when Kali or the server restarts. Use `tmux`, or `setsid`, for a
program that must outlive its session.

## What persists

| | stop / start / restart | `install.ps1` again, changed `.env` | `uninstall.ps1` | `-RemoveVolumes` |
| --- | --- | --- | --- | --- |
| `/workspace` (your `workspace` folder) | kept | kept | kept | kept |
| `/root` | kept | kept | kept | deleted |
| Python packages (`/opt/python`) | kept | kept | kept | deleted |
| apt packages | kept | reinstalled automatically | reinstalled on next install | lost |
| Other changes, e.g. in `/etc` | kept | **lost** | lost | lost |

Reinstalling apt packages starts with the new container and takes as long as `apt` does; progress is
in the container log.

## Dashboard

<http://127.0.0.1:8765> shows the state of Kali and the server, CPU, memory, disk, processes, recent
MCP calls, execution history and logs, and can start, stop and restart Kali. Its terminal attaches to
the same sessions the agents use, so you can watch one work, or type into its session yourself.

## Security

- The endpoint listens on `127.0.0.1` and every request needs the token from `.env`. Anyone with the
  token is root in Kali. For other machines see [Remote access](docs/clients.md#remote-access).
- Kali is a container, not a separate computer. The agent can read and change your `workspace`
  folder, and reach the internet, your local network and services on this PC. Do not put anything in
  `workspace` that it should not see.
- Kali gets `NET_ADMIN`, `NET_RAW`, `SYS_PTRACE` and `/dev/net/tun`, for scanning, VPNs and
  debugging. It is not privileged and has no access to the Docker socket.
- The `server` container does hold the Docker socket, which amounts to control over Docker on this
  PC. It only ever uses it on the Kali container.
- `data/audit.jsonl` records every tool call with its arguments, so secrets typed into commands end
  up there. It rotates at 10 MB and keeps five old files.
- Only scan or test systems that you own or are authorised to test.

## Limits

- No desktop: Kali runs without a graphical interface.
- No `systemd`. Start services with `service postgresql start`.
- No Wi-Fi or USB hardware, because Docker Desktop does not pass it through.
- Kali is behind Docker's NAT. To receive connections from outside, add `ports:` to the `kali`
  service in `docker-compose.yml`.

## Troubleshooting

| Symptom | Do this |
| --- | --- |
| 401 from a client | Compare its token with `.env`, including the word `Bearer`. After changing `.env`, run `start.ps1`. |
| Port in use | Change `KALIBRIDGE_PORT` in `.env`, run `start.ps1`, update your clients. |
| Client gives up on long commands | Raise the client's tool timeout, or have the agent use `background: true`. |
| "The Kali container is not running" | `container_restart`, the Start button, or `start.ps1`. |
| Anything else | `logs/server.jsonl`, or `docker logs kalibridge-server`. |

## Layout

```text
app/main.py              serve, stdio bridge, self-check
app/server.py            assembles tools, authentication and HTTP application
app/session_manager.py   persistent terminal sessions
app/docker_manager.py    everything that talks to Docker
app/audit.py, logs.py    audit log and structured logging
app/tools/               the MCP tools
app/dashboard/           web dashboard and its API
kali/                    the Kali image; agent.py carries out operations inside it
examples/, docs/         client configurations and guides
tests/                   run by test.ps1
```
