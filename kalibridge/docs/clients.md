# Connecting clients

| | |
| --- | --- |
| Endpoint | `http://127.0.0.1:8765/mcp` (Streamable HTTP) |
| Header | `Authorization: Bearer YOUR_TOKEN` |
| Token | the `KALIBRIDGE_TOKEN` line in `.env` |

`.\connect.ps1 -Client claude-code` (or `claude-desktop`, `codex`, `openclaw`, `json`) prints the
configuration below with your port and token filled in. The templates are in [examples](../examples).

## Claude Code

```powershell
claude mcp add --transport http --scope user kalibridge http://127.0.0.1:8765/mcp --header "Authorization: Bearer YOUR_TOKEN"
```

Check with `claude mcp list`.

## Claude Desktop

Claude Desktop starts local servers over STDIO, so it uses the bridge. Open Settings > Developer >
Edit Config, and merge in the output of `.\connect.ps1 -Client claude-desktop`:

```json
{
  "mcpServers": {
    "kalibridge": {
      "command": "docker",
      "args": ["exec", "-i", "kalibridge-server", "python", "-m", "app.main", "stdio"]
    }
  }
}
```

Quit Claude Desktop completely and open it again. KaliBridge must already be running. No token is
needed here: whoever may use Docker on this PC already controls the container.

## OpenAI Codex

Add to `%USERPROFILE%\.codex\config.toml`:

```toml
[mcp_servers.kalibridge]
url = "http://127.0.0.1:8765/mcp"
http_headers = { Authorization = "Bearer YOUR_TOKEN" }
startup_timeout_sec = 20
tool_timeout_sec = 3600
```

To keep the token out of the file, replace `http_headers` with
`bearer_token_env_var = "KALIBRIDGE_TOKEN"` and set that variable.

## OpenClaw

```powershell
openclaw mcp add kalibridge --transport streamable-http --url http://127.0.0.1:8765/mcp --header "Authorization=Bearer YOUR_TOKEN" --timeout 3600
```

Check with `openclaw mcp probe kalibridge`.

## Ollama

Ollama runs models. It is not an MCP client, so it cannot connect to KaliBridge itself. An agent
runtime has to sit between them: it gives the model the list of MCP tools, carries out the calls the
model asks for, and returns the results. Two ways to get one:

- **An existing runtime** that supports both Ollama and MCP. OpenClaw is one: choose an Ollama model
  there and add KaliBridge as above.
- **The included script**, a complete small runtime:

  ```powershell
  pip install -r examples/requirements.txt
  $env:KALIBRIDGE_TOKEN = "YOUR_TOKEN"
  python examples/ollama_agent.py --model YOUR_MODEL "Which Kali release is this, and how much disk is free?"
  ```

The model must support [tool calling](https://ollama.com/search?c=tools). Small models often choose
tools badly, so the script offers only the most useful ones unless you pass `--all-tools`.

## Your own Python client

[examples/python_client.py](../examples/python_client.py) opens a session, writes a script and runs
it. Results arrive as `structured_content`. Any MCP SDK works; send the header with every request.
The server keeps no MCP session, so there is nothing to renew after a restart.

## Other clients

Many accept this form (`.\connect.ps1 -Client json`):

```json
{
  "mcpServers": {
    "kalibridge": {
      "type": "http",
      "url": "http://127.0.0.1:8765/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

A client that only speaks STDIO can run the command shown for Claude Desktop.

## Remote access

The token gives root in Kali, and plain HTTP shows it to anyone on the path. So use an encrypted
channel, and leave `KALIBRIDGE_BIND=127.0.0.1` as it is:

- **SSH tunnel.** With an SSH server on the KaliBridge PC, run this on the other machine. Clients
  there then use `http://127.0.0.1:8765/mcp`.

  ```powershell
  ssh -N -L 8765:127.0.0.1:8765 user@kalibridge-pc
  ```

- **Tailscale.** `tailscale serve --bg 8765` on the KaliBridge PC gives your own devices an HTTPS
  address. Add `/mcp` to it.
- **Reverse proxy.** With a domain name, let Caddy handle HTTPS:

  ```text
  kali.example.com {
      reverse_proxy 127.0.0.1:8765 {
          flush_interval -1
      }
  }
  ```

  Restrict who can reach it with a firewall or VPN as well.

`KALIBRIDGE_BIND=0.0.0.0` exposes the port directly, without encryption. Do that only on a network
you trust completely.
