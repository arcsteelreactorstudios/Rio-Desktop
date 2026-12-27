"use strict";
const $ = (selector) => document.querySelector(selector);
const EXECUTION_TOOLS = { terminal_execute: "command", python_execute: "code", python_run_script: "path", python_install_dependencies: "packages" };

let running = false;       // is Kali up
let currentTab = "calls";
let terminal, fit, socket, attached;   // attached: ID of the session shown in the terminal

async function api(path, method = "GET", body) {
  const response = await fetch(path, { method, body: body && JSON.stringify(body) });
  if (response.status === 401 && path !== "/login") { showLogin(); throw new Error("Signed out."); }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

function say(text) { $("#message").textContent = text || ""; $("#message").hidden = !text; }

// Everything shown here was produced by commands and is untrusted: text only, never HTML.
function cell(text, className = "") {
  const td = document.createElement("td");
  td.textContent = text ?? "";
  td.className = className;
  if (className.includes("mono")) {
    td.title = "Click to expand";
    td.onclick = () => td.classList.toggle("wrap");
  }
  return td;
}
function fill(table, rows) {
  const selection = getSelection();
  const body = $(`#${table} tbody`);
  if (!selection.isCollapsed && body.contains(selection.anchorNode)) return;  // being read or copied
  if (body.querySelector(".wrap")) return;
  body.replaceChildren(...rows.map((cells) => { const tr = document.createElement("tr"); tr.append(...cells); return tr; }));
}
const clock = (iso) => new Date(iso).toLocaleTimeString();
const seconds = (ms) => ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
function bytes(n) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < 4) { n /= 1024; i++; }
  return `${n.toFixed(i && n < 100 ? 1 : 0)} ${units[i]}`;
}

// --- status ---

async function refreshStatus() {
  let data;
  try { data = await api("/api/status"); }
  catch (error) {
    $("#server-pill").className = "pill bad";
    $("#server-pill").textContent = "MCP server unreachable";
    return;
  }
  $("#server-pill").className = "pill good";
  $("#server-pill").textContent = `MCP server ${data.server.version}`;
  const kali = data.container;
  running = kali.running;
  const label = kali.running && kali.health ? kali.health : kali.state;
  $("#kali-pill").className = `pill ${label === "healthy" || label === "running" ? "good" : kali.running ? "warn" : "bad"}`;
  $("#kali-pill").textContent = `Kali ${label}`;
  $("[data-container=start]").disabled = running;
  $("[data-container=stop]").disabled = $("[data-container=restart]").disabled = $("#new-session").disabled = !running;

  showSessions(data.sessions);
  fill("calls", data.calls.map((c) => [
    cell(clock(c.time), "time"), cell(c.tool), cell(JSON.stringify(c.arguments), "mono"), cell(c.client, "dim"),
    c.ok ? cell(c.status || "ok", "ok") : cell(c.error, "err"), cell(seconds(c.duration_ms), "n"),
  ]));
  fill("history", data.calls.filter((c) => c.tool in EXECUTION_TOOLS).map((c) => {
    const what = c.arguments[EXECUTION_TOOLS[c.tool]];
    const outcome = !c.ok ? "error" : c.exit_code ?? c.status;
    return [
      cell(clock(c.time), "time"), cell(Array.isArray(what) ? `install ${what.join(" ")}` : what, "mono"),
      cell(c.session_id || "one-shot", "dim"), cell(outcome, outcome === 0 ? "ok" : c.status === "running" ? "" : "err"),
      cell(seconds(c.duration_ms), "n"),
    ];
  }));
}

async function refreshResources() {
  if (!running) {
    for (const id of ["cpu", "memory", "disk", "network"]) $(`#${id}`).textContent = "–";
    for (const id of ["cpu", "memory", "disk"]) $(`#${id}-bar`).value = 0;
    fill("processes", []);
    return;
  }
  const r = await api("/api/resources").catch(() => null);
  if (!r) return;
  $("#cpu").textContent = `${r.cpu_percent.toFixed(1)}% of ${r.cpus} cores`;
  $("#cpu-bar").value = r.cpu_percent;
  $("#memory").textContent = `${bytes(r.memory_used_bytes)} of ${bytes(r.memory_limit_bytes)}`;
  $("#memory-bar").value = r.memory_percent;
  const disk = r.filesystems[0];
  $("#disk").textContent = `${bytes(disk.used_bytes)} of ${bytes(disk.total_bytes)}`;
  $("#disk-bar").value = disk.percent;
  $("#network").textContent = `${bytes(r.network_received_bytes)} / ${bytes(r.network_sent_bytes)}`;
  fill("processes", r.processes.map((p) => [
    cell(p.pid, "n"), cell(p.user), cell(p.status, "dim"), cell(`${p.cpu_percent.toFixed(1)}%`, "n"),
    cell(bytes(p.memory_bytes), "n"), cell(p.command, "mono"),
  ]));
}

async function refreshLogs() {
  if (currentTab !== "logs") return;
  const { lines } = await api("/api/logs").catch((error) => ({ lines: [error.message] }));
  const box = $("#logs"), atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 20;
  $("#logs pre").textContent = lines.join("\n") || "Nothing logged yet.";
  if (atEnd) box.scrollTop = box.scrollHeight;
}

// --- sessions and terminal ---

function showSessions(sessions) {
  const list = $("#sessions"), focused = document.activeElement?.closest?.("#sessions li")?.dataset.id;
  list.replaceChildren(...sessions.reverse().map((s) => {
    const li = document.createElement("li");
    li.dataset.id = s.session_id;
    li.tabIndex = 0;
    li.className = `${s.session_id === attached ? "active" : ""} ${s.status === "ended" ? "ended" : ""}`;
    const name = document.createElement("span"), state = document.createElement("span");
    name.className = "name"; name.textContent = name.title = s.name;
    state.className = "state"; state.textContent = s.running_command ? `running: ${s.running_command}` : `${s.status} · ${s.cwd}`;
    li.append(name, state);
    li.onclick = () => attach(s);
    li.onkeydown = (event) => { if (event.key === "Enter" && event.target === li) attach(s); };
    if (s.status !== "ended") {
      const end = document.createElement("button");
      end.textContent = "End";
      end.setAttribute("aria-label", `End session ${s.name}`);
      end.onclick = async (event) => {
        event.stopPropagation();
        if (s.status === "busy" && !confirm(`"${s.name}" is still running a command. End it?`)) return;
        await api(`/api/sessions/${s.session_id}`, "DELETE").catch((error) => say(error.message));
        refreshStatus();
      };
      li.append(end);
    }
    return li;
  }));
  if (focused) list.querySelector(`[data-id="${focused}"]`)?.focus();
}

function attach(session) {
  if (!terminal) {
    terminal = new Terminal({ fontFamily: '"Cascadia Mono", Consolas, monospace', fontSize: 13, scrollback: 10000, theme: { background: "#0b0e13" } });
    fit = new FitAddon.FitAddon();
    terminal.loadAddon(fit);
    terminal.open($("#terminal"));
    const encoder = new TextEncoder();
    terminal.onData((data) => { if (socket?.readyState === WebSocket.OPEN) socket.send(encoder.encode(data)); });
    terminal.onResize(sendSize);
    new ResizeObserver(() => fit.fit()).observe($("#terminal"));
  }
  socket?.close();
  terminal.reset();
  fit.fit();
  attached = session.session_id;
  $("#terminal-title").textContent = `${session.name} (${session.session_id}), shared live with the AI`;
  const mine = socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/terminal/${attached}`);
  mine.binaryType = "arraybuffer";
  mine.onopen = sendSize;
  mine.onmessage = (event) => terminal.write(new Uint8Array(event.data));
  mine.onclose = (event) => {
    if (mine === socket) terminal.write(`\r\n\x1b[33m[${event.reason || "Disconnected. Click the session to reconnect."}]\x1b[0m\r\n`);
  };
  terminal.focus();
  refreshStatus();
}
function sendSize() {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ columns: terminal.cols, rows: terminal.rows }));
}

$("#new-session").onclick = async () => {
  try { attach(await api("/api/sessions", "POST")); say(); } catch (error) { say(error.message); }
};

for (const button of document.querySelectorAll("[data-container]")) {
  button.onclick = async () => {
    const action = button.dataset.container;
    if (action !== "start" && !confirm(`${action === "stop" ? "Stop" : "Restart"} Kali? This ends every terminal session and process.`)) return;
    say(`${{ start: "Starting", stop: "Stopping", restart: "Restarting" }[action]} Kali…`);
    try { await api(`/api/container/${action}`, "POST"); say(); } catch (error) { say(error.message); }
    refreshStatus();
  };
}

for (const tab of document.querySelectorAll("[data-tab]")) {
  tab.onclick = () => {
    currentTab = tab.dataset.tab;
    for (const other of document.querySelectorAll("[data-tab]")) {
      other.setAttribute("aria-selected", other === tab);
      $(`#${other.dataset.tab}`).hidden = other !== tab;
    }
    refreshLogs();
  };
}

// --- sign-in and polling ---

let polling = false;
function showLogin() { polling = false; $("#app").hidden = true; $("#login").hidden = false; $("#token").focus(); }

async function poll(task, pause) {
  while (polling) {
    if (!document.hidden) await task().catch(() => {});
    await new Promise((resolve) => setTimeout(resolve, pause));
  }
}
async function showApp() {
  $("#login").hidden = true;
  $("#app").hidden = false;
  polling = true;
  await refreshStatus();
  if (!polling) return;
  poll(refreshStatus, 2000);
  poll(refreshResources, 2500);
  poll(refreshLogs, 3000);
}
$("#login").onsubmit = async (event) => {
  event.preventDefault();
  try { await api("/login", "POST", { token: $("#token").value.trim() }); $("#token").value = ""; $("#login-error").textContent = ""; showApp(); }
  catch (error) { $("#login-error").textContent = error.message; }
};

async function begin() {
  // start.ps1 -Open passes the token after the #, which browsers never send to a server.
  const token = new URLSearchParams(location.hash.slice(1)).get("token");
  if (token) {
    history.replaceState(null, "", "/");
    await api("/login", "POST", { token }).catch(() => {});
  }
  if (!polling) showApp();
}
addEventListener("hashchange", begin);
begin();
