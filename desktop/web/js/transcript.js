"use strict";
/* The conversation: messages, tool steps, thinking, the plan board and approvals. */

// ------------------------------------------------------------------ rendering messages
function userBubble(text, images, ts) {
  const shown = shownText(text);
  $("#transcript").append(el("div", { class: "msg-user", "data-ts": ts || null }, pictures(images), shown && el("div", { class: "bubble" }, shown), shown && copyButton(() => shown), ts && rewindButton(ts), ts && branchButton(ts)));
}
function peerBubble(from, text) {                             // a message RioFlow sent from another chat, or the app itself
  if (from.kind) {
    const head = { automation: ["i-reload", `Automation “${from.title}”`], task: ["i-clock", `Scheduled task “${from.title}”`], wake: ["i-clock", "RioFlow woke itself up"], helper: ["rio-logo", `Helper: ${from.title}`], plan: ["rio-logo", `Task of a plan: ${from.title}`], helper_done: ["rio-logo", `Report from the helper “${from.title}”`], command: ["i-term", `${/^Ended/.test(text) ? "Command ended" : "News from a command"}: ${from.title}`] }[from.kind];
    $("#transcript").append(el("div", { class: "msg-peer" }, el("div", { class: "peer-head" }, icon(head[0], "ic sm"), head[1]), from.kind === "helper_done" ? el("details", {}, el("summary", {}, "Show the report"), el("div", { class: "md", html: md(text) })) : el("div", { class: "peer-text" }, text)));
    return;
  }
  $("#transcript").append(el("div", { class: "msg-peer" },
    el("button", { class: "peer-head", title: "Open that chat", onclick: () => openChat(from.id) }, icon("i-chat", "ic sm"), `Message from “${from.title}”`),
    el("div", { class: "peer-text" }, text)));
}
function copyButton(text) {
  return el("button", { class: "icon-btn copy-msg", title: "Copy message", onclick: async () => { await copyText(text()); toast("Copied"); } }, icon("i-copy", "ic sm"));
}
function aiBlock() {
  const body = el("div", { class: "body" });
  $("#transcript").append(el("div", { class: "msg-ai" }, icon("rio-logo", "who"), body, copyButton(() => $$(".md", body).map(m => m.innerText).join("\n\n")),
    el("button", { class: "icon-btn copy-msg more-msg", title: "Answer again, read aloud…", onclick: e => replyMenu(e.currentTarget, body) }, icon("i-dots", "ic sm"))));
  return body;
}
function lastAiBody() {
  const last = $("#transcript").lastElementChild;
  return last?.classList.contains("msg-ai") ? $(".body", last) : aiBlock();
}

const TOOL_LABEL = {
  Read: "Read", Write: "Write", Edit: "Edit", Glob: "Find files", Grep: "Search", Bash: "Bash", PowerShell: "PowerShell",
  BashOutput: "Shell output", KillShell: "Stop shell", run_python: "Python", web_search: "Web search", deep_search: "Research", find_website: "Find the website", look_at_page: "Look at a page", WebFetch: "Fetch",
  TodoWrite: "Plan", Agent: "Sub-agent", mcp_add_server: "Add MCP server", turn_on_kalibridge: "Turn on KaliBridge", mcp_remove_server: "Remove MCP server",
  mcp_list_servers: "MCP servers", mcp_server_tools: "Look up tools", mcp_use_tool: "Use a tool", Skill: "Read a skill", save_skill: "Save a skill", save_tool: "Make a tool", own_tool: "Own tool",
  save_automation: "Save an automation", list_automations: "Automations", run_automation: "Run an automation", automation_learned: "Learn for next time", search_knowledge: "Look in the knowledge",
  schedule_task: "Schedule task", list_tasks: "Scheduled tasks", delete_task: "Delete task", wake_me: "Wake up later", stop_agent: "Stop a helper", show_artifact: "Show", show_3d: "Show in 3D", make_picture: "Make a picture", ask_model: "Ask another model", check_pc: "Check the PC", smart_device: "Smart home", notify_user: "Message you",
  email_search: "Search email", email_read: "Read email", email_send: "Send email", browser_navigate: "Browse", browser_snapshot: "Look at page", browser_click: "Click",
  browser_type: "Type", browser_press_key: "Press key", browser_scroll: "Scroll", browser_read_text: "Read page",
  request_sky_wave: "Sky Wave", request_code_mode: "Switch to Code mode", desktop_snapshot: "Look at window", desktop_click: "Click", desktop_type: "Type",
  desktop_press_keys: "Keys", desktop_scroll: "Scroll", desktop_focus_window: "Switch window", launch_app: "Launch app",
  get_current_datetime: "Date & time", get_weather: "Weather", calculator: "Calculate", save_memory: "Remember",
  recall_memory: "Recall", forget_memory: "Forget", update_identity: "Update identity",
  AskUserQuestion: "Questions for you", NextStep: "Next step",
  start_plan: "Start a plan", list_plans: "Plans", task_result: "Hand in the result", plan_results: "Read results", about_rioflow: "Look up RioFlow",
  read_notes: "Read your notes", write_note: "Write a note", home_watch: "Home", switch_surveillance: "Switch surveillance", surveillance_recap: "What the cameras saw", camera_look: "Look through a camera",
  list_chats: "List chats", read_chat: "Read chat", message_chat: "Message chat",
};
const labelOf = n => TOOL_LABEL[n] || (n.includes("__") ? n.replace("__", " · ") : n);
function argSummary(name, a = {}) {
  if (a.file_path) return a.file_path;
  if (name === "Bash" || name === "PowerShell") return a.description || a.command;
  if (a.pattern) return a.pattern + (a.path ? `  in ${a.path}` : "");
  if (a.query) return a.query;
  if (a.url) return a.url;
  if (name === "Agent") return a.description;
  if (name === "TodoWrite") return `${(a.todos || []).length} tasks`;
  if (name === "AskUserQuestion") return a.questions?.[0]?.question || "";
  if (a.fact) return a.fact;
  if (a.ref != null) return `#${a.ref}` + (a.text ? `  “${a.text}”` : "");
  if (a.text) return `“${a.text}”`;
  if (a.keys || a.key) return a.keys || a.key;
  if (a.app) return a.app;
  if (a.name) return a.name;
  return Object.values(a).find(v => typeof v === "string") || "";
}
function inputText(name, a = {}) {
  if (name === "Bash" || name === "PowerShell") return a.command || "";
  if (name === "run_python") return a.code || "";
  if (name === "Write") return a.content || "";
  if (name === "Edit") return `− ${(a.old_string || "").replace(/\n/g, "\n  ")}\n+ ${(a.new_string || "").replace(/\n/g, "\n  ")}`;
  return JSON.stringify(a, null, 1);
}

// tool calls in a row become one "steps" line: "Created app.js, read 2 files, ran 3 commands  +120 −4"
function category(n) {
  if (n === "Read") return "read";
  if (n === "Write") return "write";
  if (n === "Edit") return "edit";
  if (["Bash", "PowerShell", "run_python", "BashOutput", "KillShell"].includes(n)) return "cmd";
  if (n === "Glob" || n === "Grep") return "search";
  if (n === "web_search" || n === "deep_search" || n === "find_website") return "web";
  if (n === "WebFetch" || n === "look_at_page") return "fetch";
  if (n.startsWith("browser_")) return "browser";
  if (n.startsWith("desktop_") || n === "launch_app" || n === "request_sky_wave") return "sky";
  if (n === "TodoWrite") return "plan";
  if (n === "request_code_mode") return "handoff";
  if (n === "AskUserQuestion") return "ask";
  if (n === "NextStep") return "next";
  if (n === "Agent") return "agent";
  if (n === "save_memory" || n === "forget_memory") return "mem";
  if (n === "update_identity") return "self";
  if (n === "recall_memory") return "recall";
  if (n.startsWith("email_")) return n === "email_send" ? "mailed" : "mail";
  if (n === "Skill") return "skill";
  if (n === "save_skill") return "newskill";
  if (n === "save_tool") return "newtool";
  if (n === "own_tool") return "owntool";
  if (n === "automation_learned") return "learned";
  if (n === "search_knowledge") return "know";
  if (n.includes("_automation")) return "autos";
  if (n === "wake_me") return "wake";
  if (["show_artifact", "show_3d", "make_picture"].includes(n)) return "show";
  if (n === "ask_model") return "expert";
  if (n === "check_pc") return "pc";
  if (n === "smart_device") return "home";
  if (n === "stop_agent") return "unagent";
  if (n === "notify_user") return "ping";
  if (n.endsWith("_task") || n === "list_tasks") return n === "schedule_task" ? "planned" : "tasks";
  if (n === "mcp_server_tools") return "lookup";
  if (n.startsWith("mcp_")) return "mcpadmin";
  if (n.includes("__")) return "mcp:" + n.split("__")[0];
  return "other:" + n;
}
const fileOf = c => base(c.args.file_path || "");
const plural = (n, one, many) => (n === 1 ? one : `${n} ${many}`);
const names = list => { const u = [...new Set(list.filter(Boolean))]; return u.length === 0 ? "a file" : u.length <= 2 ? u.join(" and ") : `${u.length} files`; };
const nLines = s => (s ? String(s).replace(/\n$/, "").split("\n").length : 0);
function pastSummary(calls) {
  const order = [], by = {};
  for (const c of calls) { const k = category(c.name); if (!by[k]) { by[k] = []; order.push(k); } by[k].push(c); }
  const text = order.map(k => {
    const cs = by[k], n = cs.length;
    switch (k) {
      case "read": return `read ${names(cs.map(fileOf))}`;
      case "write": return `created ${names(cs.map(fileOf))}`;
      case "edit": return `edited ${names(cs.map(fileOf))}`;
      case "cmd": return `ran ${plural(n, "a command", "commands")}`;
      case "search": return n === 1 ? "searched the files" : `searched the files ${n} times`;
      case "web": return n === 1 ? "searched the web" : `searched the web ${n} times`;
      case "fetch": return `read ${plural(n, "a web page", "web pages")}`;
      case "browser": return "used the browser";
      case "sky": return "used apps with Sky Wave";
      case "plan": return "updated the plan";
      case "handoff": return "moved this to Code mode";
      case "ask": return "asked you";
      case "next": return "summed up";
      case "agent": return `ran ${plural(n, "a sub-agent", "sub-agents")}`;
      case "mem": return "updated memory";
      case "self": return "updated who it is";
      case "recall": return "checked memory";
      case "mail": return "checked your email";
      case "mailed": return `sent ${plural(n, "an email", "emails")}`;
      case "skill": return "read a skill";
      case "newskill": return "saved a skill";
      case "expert": return "asked another model";
      case "pc": return "checked the PC";
      case "home": return `used ${[...new Set(cs.map(c => c.args.device))].join(" and ")}`;
      case "know": return "looked in the knowledge";
      case "learned": return "kept something for next time";
      case "autos": return "looked after your automations";
      case "wake": return "set a time to go on";
      case "newtool": return `made ${plural(n, "a tool", "tools")}`;
      case "owntool": return `used ${[...new Set(cs.map(c => c.args.tool))].join(" and ")}`;
      case "show": return `made ${cs.map(c => `“${c.args.title || "something"}”`).join(" and ")}`;
      case "unagent": return "stopped a helper";
      case "ping": return "sent you a message";
      case "planned": return `scheduled ${plural(n, "a task", "tasks")}`;
      case "tasks": return "looked after your scheduled tasks";
      case "lookup": return "looked up tools";
      case "mcpadmin": return "managed MCP servers";
      default: return k.startsWith("mcp:") ? `used ${k.slice(4)}` : `used ${labelOf(k.slice(6))}`;
    }
  }).join(", ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
function nowDoing(c) {
  if (c.state === "wait") return c.name === "AskUserQuestion" ? "Waiting for your answer" : "Waiting for your approval";
  const a = c.args, f = fileOf(c);
  switch (category(c.name)) {
    case "read": return `Reading ${f}`;
    case "write": return `Writing ${f}`;
    case "edit": return `Editing ${f}`;
    case "cmd": return a.description || (c.name === "run_python" ? "Running Python" : "Running a command");
    case "search": return "Searching the files";
    case "web": return `Searching the web for “${a.query || ""}”`;
    case "fetch": try { return `Reading ${new URL(a.url).host}`; } catch { return "Reading a web page"; }
    case "browser": return "Using the browser";
    case "sky": return "Using Sky Wave";
    case "agent": return `Sub-agent: ${a.description || "working"}`;
    case "plan": return "Updating the plan";
    case "newtool": return `Making and testing the tool “${a.name || ""}”`;
    case "owntool": return `Using its tool “${a.tool || ""}”`;
    case "show": return `Making “${a.title || "something"}” to show you`;
    case "handoff": return "Asking to switch to Code mode";
    case "ask": return "Asking you";
    case "next": return "Summing up";
    default: return `${labelOf(c.name)}…`;
  }
}
function stepsGroup(body) {
  const last = body.lastElementChild;
  if (last?._steps) return last;
  const head = el("button", { class: "steps-head" }, el("span", { class: "spin" }), el("span", { class: "st-text" }),
    el("span", { class: "st-fail" }), el("span", { class: "st-add" }), el("span", { class: "st-del" }), icon("i-fwd", "ic sm chev"));
  const g = el("div", { class: "steps" }, head, el("div", { class: "steps-list" }));
  head.onclick = () => g.classList.toggle("open");
  g._steps = [];
  body.append(g);
  return g;
}
function updateGroup(g) {
  const calls = g._steps;
  const live = calls.find(c => c.state === "running" || c.state === "wait");
  g.classList.toggle("live", !!live);
  g.classList.toggle("waiting", live?.state === "wait");
  $(".st-text", g).textContent = live ? nowDoing(live) : pastSummary(calls);
  const failed = calls.filter(c => c.state === "err").length;
  $(".st-fail", g).textContent = !live && failed ? `, ${failed} failed` : "";
  let add = 0, del = 0;
  for (const c of calls) {
    if (c.state !== "ok") continue;
    if (c.name === "Write") add += nLines(c.args.content);
    if (c.name === "Edit") { add += nLines(c.args.new_string); del += nLines(c.args.old_string); }
  }
  $(".st-add", g).textContent = add ? `+${add}` : "";
  $(".st-del", g).textContent = del ? `−${del}` : "";
}
function toolCard(id, name, args, who) {
  if (S.cards[id]) return S.cards[id];
  if (name === "mcp_use_tool" && typeof args?.tool === "string") {      // show the tool it stands for
    name = args.tool; args = args.arguments || {};
    if (typeof args === "string") try { args = JSON.parse(args); } catch { args = {}; }
  }
  const g = stepsGroup(S.aiBody || lastAiBody());
  const detail = el("div", { class: "step-body hidden" }, el("pre", { class: "in" }, inputText(name, args)), el("pre", { class: "res hidden" }));
  const row = el("div", { class: "step running" },
    el("button", { class: "step-head", onclick: () => detail.classList.toggle("hidden") },
      el("span", { class: "dot" }), el("span", { class: "tname" }, labelOf(name)), el("span", { class: "targ" }, argSummary(name, args) || ""),
      who ? el("span", { class: "who-tag" }, who) : null),
    detail);
  $(".steps-list", g).append(row);
  const c = { id, name, args: args || {}, state: "running", row, g };
  g._steps.push(c); S.cards[id] = c; updateGroup(g);
  return c;
}
function setState(c, st) {
  c.row.classList.remove("running", "wait", "ok", "err"); c.row.classList.add(st);
  c.state = st; updateGroup(c.g);
}
function toolResult(id, result, isError) {
  const c = S.cards[id]; if (!c) return;
  let text = result;
  try { text = JSON.stringify(JSON.parse(result), null, 1); } catch { /* plain text */ }
  const pre = $(".res", c.row); pre.textContent = text.length > 6000 ? text.slice(0, 6000) + "\n…" : text;
  pre.classList.remove("hidden");
  setState(c, isError ? "err" : "ok");
  if (c.name === "AskUserQuestion" && !isError) answersBlock(c, result);
  if (["show_artifact", "show_3d", "make_picture"].includes(c.name) && !isError) try { c.g.parentElement.append(artifactCard(JSON.parse(result))); } catch { /* an unreadable result stays in the steps */ }
}

// the model's thinking: open while it streams, then folded into the steps it belongs to
function thinkBlock(text = "") {
  const pre = el("div", { class: "think-text" }, text);
  return el("details", { class: "think" }, el("summary", {}, "Thoughts"), pre);
}
function placeThink(d) {
  const before = d.previousElementSibling;
  if (before?.classList.contains("steps") && !before.classList.contains("drafting")) $(".steps-list", before).append(d);
}
function finishThink() {
  const d = S.think; if (!d) return;
  S.think = null; d.open = false; d.classList.remove("live"); $("summary", d).textContent = "Thoughts";
  placeThink(d);
}

function renderHistory(msgs) {
  const results = {};
  for (const m of msgs) if (m.role === "tool") results[m.tool_call_id] = m;
  let body = null;
  for (const m of msgs) {
    if (m.role === "user") { m.from ? peerBubble(m.from, m.text) : userBubble(m.content, m.images, m.ts); body = null; }
    else if (m.role === "compact") { compactMark(m); body = null; }
    else if (m.role === "assistant") {
      body = body || aiBlock();
      S.aiBody = body;
      if (m.thinking?.trim()) { const d = thinkBlock(m.thinking.trim()); body.append(d); placeThink(d); }
      if (m.content?.trim()) body.append(el("div", { class: "md", html: md(m.content) }));
      for (const c of m.tool_calls || []) {
        let args = {}; try { args = JSON.parse(c.function.arguments || "{}"); } catch { }
        toolCard(c.id, c.function.name, args);
        const r = results[c.id];
        if (r) toolResult(c.id, r.content, !!r.is_error);
        else toolResult(c.id, "Not run: the reply stopped before this step.", true);
      }
      if (m.files?.length) body.append(fileCards(m.files));
    }
  }
  S.aiBody = null;
}

// ------------------------------------------------------------------ plan board (above the composer)
function renderPlan(todos) {
  const b = $("#planBoard"); b.textContent = "";
  if (!S.chat || !todos?.length) { b.classList.add("hidden"); return; }
  const done = todos.filter(t => t.status === "completed").length;
  const cur = todos.find(t => t.status === "in_progress");
  b.classList.remove("hidden");
  b.append(el("button", { class: "plan-head", onclick: () => b.classList.toggle("folded") },
      el("span", { class: "plan-title" }, cur ? (cur.activeForm || cur.content) : done === todos.length ? "All tasks done" : "Plan"),
      el("span", { class: "plan-count" }, `${done} of ${todos.length} done`), icon("i-chev", "ic sm")),
    el("div", { class: "plan-list" }, todos.map(t => el("div", { class: "pl " + t.status }, el("span", { class: "pi" }), el("span", {}, t.content)))));
}

// ------------------------------------------------------------------ approvals
function approvalTitle(ev, c) {
  if (ev.skywave) return "Let RioFlow control your PC with Sky Wave?";
  if (ev.codemode) return "Switch to Code mode for this?";
  const a = c?.args || {}, f = base(a.file_path || "");
  const what = {
    Write: `write ${f}`, Edit: `edit ${f}`, Bash: "run this command", PowerShell: "run this PowerShell command",
    run_python: "run this Python code", mcp_add_server: `add the MCP server “${a.name}”`, mcp_remove_server: `remove the MCP server “${a.name}”`,
    save_memory: "remember this", forget_memory: "forget this", launch_app: `open ${a.app || "an app"}`, message_chat: "send a message to another chat", email_send: "send this email", start_plan: "start this plan", write_note: "write this note", switch_surveillance: a.on ? "switch surveillance on" : "switch surveillance off", camera_look: "look through your camera", schedule_task: "do this by itself later", save_automation: "save this automation", ask_model: "ask another model this", make_picture: "make this picture", smart_device: "use a smart device", run_automation: `run the automation “${a.automation}”`, automation_learned: "keep this for next time", delete_task: "delete this scheduled task", save_skill: "save this skill", save_tool: "test this tool and keep it", own_tool: `use its own tool “${a.tool}”`, web_search: "search the web",
    WebFetch: "read this web page", browser_navigate: "open this page", browser_click: "click in the browser", browser_type: "type in the browser",
  }[ev.name];
  return `Allow RioFlow to ${what || "use " + labelOf(ev.name)}?` + (ev.who ? ` (sub-agent “${ev.who}”)` : "");
}
function codeView(ev) {
  const rows = [];
  if (ev.diff) {
    let o = 1, n = 1;
    for (const l of ev.detail.split("\n")) {
      if (l.startsWith("---") || l.startsWith("+++")) continue;
      const h = l.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)/);
      if (h) { if (rows.length) rows.push(["", "⋯", "hunk"]); o = +h[1]; n = +h[2]; continue; }
      if (l.startsWith("+")) rows.push([n++, l.slice(1), "add"]);
      else if (l.startsWith("-")) rows.push([o++, l.slice(1), "rem"]);
      else if (l.startsWith(" ")) { rows.push([n++, l.slice(1), ""]); o++; }
    }
  } else if (ev.name === "Write") ev.detail.replace(/\n$/, "").split("\n").forEach((l, i) => rows.push([i + 1, l, "add"]));
  else return el("pre", { class: "ap-cmd" }, ev.detail);
  return el("div", { class: "ap-code" }, rows.map(([num, text, cls]) => el("div", { class: "cl " + cls }, el("span", { class: "ln" }, num), el("span", { class: "lt" }, text || " "))));
}
function approvalCard(ev) {
  const c = S.cards[ev.call_id]; if (c) setState(c, "wait");
  const a = c?.args || {};
  const parts = [el("div", { class: "ap-title" }, approvalTitle(ev, c))];
  if (ev.warning) parts.push(el("div", { class: "ap-warn" }, icon("i-shield", "ic sm"), el("span", {}, ev.warning)));
  else if (ev.codemode) parts.push(el("div", { class: "ap-hint" }, "RioFlow will open a Code chat and start on this brief. You can edit or stop it there."));
  else if (ev.must) parts.push(el("div", { class: "ap-hint" }, ev.must));
  else if (!ev.skywave) parts.push(el("div", { class: "ap-hint" }, `“Always allow” stops RioFlow asking before ${labelOf(ev.name)} in every chat.`));
  if (a.file_path) {
    const full = /^([a-z]:|[\\/])/i.test(a.file_path) ? a.file_path : `${S.chat.cwd.replace(/[\\/]+$/, "")}\\${a.file_path}`;
    const b = base(full);
    parts.push(el("div", { class: "ap-path" }, el("span", { class: "dir" }, full.slice(0, full.length - b.length)), el("b", {}, b)));
  } else if (ev.skywave || ev.codemode || !ev.detail || ev.summary.toLowerCase() !== (a.description || "").toLowerCase()) parts.push(el("div", { class: "ap-sum" }, ev.summary));
  if (ev.codemode) { const brief = el("div", { class: "md ap-brief" }); brief.innerHTML = md(ev.detail); parts.push(brief); }
  else if (ev.detail) parts.push(codeView(ev));
  const box = el("div", { class: "approval", "data-aid": ev.approval_id });
  const btn = (label, decision, cls = "btn") => el("button", { class: cls, onclick: () => decide(ev, decision, box) }, label);
  const special = ev.skywave || ev.codemode;
  const acts = [btn(ev.codemode ? "Stay in Chat" : ev.skywave ? "Not now" : "Deny", "deny")];
  if (!special && !ev.warning && !ev.must) acts.push(btn("Always allow", "always"));
  acts.push(btn(ev.codemode ? "Switch to Code" : ev.skywave ? "Allow Sky Wave" : "Allow", "allow", "btn primary"));
  box.append(el("div", { class: "needs" }, el("span", { class: "pulse" }), "Needs your input"),
    el("div", { class: "ap-card" + (special ? " sky" : "") + (ev.warning ? " warn" : "") }, ...parts, el("div", { class: "acts" }, acts)));
  box._title = approvalTitle(ev, c); box._call = ev.call_id;
  (S.aiBody || lastAiBody()).append(box);
  scrollEnd();
  if (ev.skywave) offerPane("skywave");
}
async function decide(ev, decision, box) {
  $$("button", box).forEach(b => (b.disabled = true));
  try { await api(`/chats/${S.chat.id}/approvals/${ev.approval_id}`, { method: "POST", body: { decision } }); }
  catch (e) { toast(e.message, true); $$("button", box).forEach(b => (b.disabled = false)); }
}
function approvalResolved(ev) {
  const box = $(`.approval[data-aid="${ev.approval_id}"]`); if (!box) return;
  const c = S.cards[box._call];
  if (box._question) { box.remove(); delete S.picks[ev.approval_id]; if (c) setState(c, "running"); return; }
  if (ev.decision === "deny") box.replaceWith(el("div", { class: "notice" }, `Denied: ${box._title.replace(/^Allow (?:RioFlow|Rio) to |\?.*$/g, "")}`));
  else { box.remove(); if (c) setState(c, "running"); }
}
