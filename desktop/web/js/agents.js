"use strict";
/* The agents screen: every chat, helper and planned task in one place, by what it needs from you. */

const agents = { on: false, from: "", data: null, drawn: "", skew: 0 };
const spent = s => (s < 60 ? `${Math.max(0, Math.floor(s))} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`);
const tick = n => { n.textContent = spent(Date.now() / 1000 + agents.skew - +n.dataset.at); };

function leaveAgents() { agents.on = false; $(".main").classList.remove("agents-on"); $("#agents").classList.add("hidden"); $("#openAgents").classList.remove("on"); }
function openAgents() {
  if (agents.on) { if (narrow.matches) showSide(false); return; }
  const from = S.chat?.id || "";
  goHome();                                                  // the chat is left like any other: its draft stays, RioFlow works on
  if (narrow.matches) closePane();
  Object.assign(agents, { on: true, from, drawn: "" });
  $(".main").classList.add("agents-on"); $("#agents").classList.remove("hidden"); $("#openAgents").classList.add("on");
  drawAgents(); askAgents();
}
const backFromAgents = () => (agents.from && S.state.chats.some(c => c.id === agents.from) ? openChat(agents.from) : goHome());
$("#openAgents").onclick = openAgents;

let askingAgents = false;
async function askAgents() {
  if (!agents.on || document.hidden || askingAgents) return;
  askingAgents = true;
  try { const r = await api("/agents", { wait: 8000 }); agents.skew = r.now - Date.now() / 1000; agents.data = r.agents; } catch { /* the bar at the top says that the PC isn't answering */ } finally { askingAgents = false; }
  if (agents.on) drawAgents();
}
setInterval(askAgents, 2000);
setInterval(() => agents.on && $$("#agents .since").forEach(tick), 1000);
document.addEventListener("visibilitychange", askAgents);

function agentDoing(a) {
  const d = a.doing || {};
  if (a.state === "needs") {
    const what = d.name && a.asks === "approval" ? argSummary(d.name, d.args) : "";
    return a.asks === "question" ? "It has a question for you" : "Wants your approval" + (d.name ? `: ${labelOf(d.name)}${what ? `, ${what}` : ""}` : "");
  }
  if (a.state === "working") return d.name ? nowDoing({ name: d.name, args: d.args || {}, state: "running" }) : d.text || "Thinking";
  if (a.state === "stopped") return a.error || "It didn't get to finish its reply";
  if (a.state === "waiting") return [a.shells ? `${plural(a.shells, "A background command is", "background commands are")} running` : "", a.wake ? `Goes on by itself ${clock(a.wake)}` : ""].filter(Boolean).join(". ");
  return "";
}
function agentCard(a) {
  const parent = a.helper_of && S.state.chats.find(c => c.id === a.helper_of), live = a.state === "needs" || a.state === "working";
  const button = (key, label, cls, act) => el("button", { class: "btn sm " + cls, "data-key": `${key}:${a.id}`, onclick: act }, label);
  const stop = async e => { e.target.disabled = true; try { await api(`/chats/${a.id}/stop`, { method: "POST" }); } catch (err) { toast(err.message, true); } askAgents(); };
  const doing = agentDoing(a);
  return el("div", { class: `card agent is-${a.state}` },
    el("div", { class: "top" }, el("span", { class: "a-dot" }), el("span", { class: "nm" }, a.title),
      a.helper_of ? el("span", { class: "tag" }, "helper") : null, el("span", { class: "grow" }),
      live ? button("stop", "Stop", "", stop) : null,
      button("open", a.state === "needs" ? "Answer" : "Open", a.state === "needs" ? "primary" : "", () => openChat(a.id))),
    doing ? el("div", { class: "a-doing" }, doing) : null,
    a.plan ? el("div", { class: "a-plan", title: `${a.plan[0]} of ${a.plan[1]} steps of its plan done` }, el("i", {}, el("b", { style: `width:${100 * a.plan[0] / a.plan[1]}%` })), `${a.plan[0]} of ${a.plan[1]}`) : null,
    el("div", { class: "a-meta" }, ...[
      live ? el("span", { class: "since", "data-at": a.started }) : el("span", {}, ago(a.updated) === "now" ? "just now" : `${ago(a.updated)} ago`),
      a.steps ? el("span", {}, plural(a.steps, "1 action", "actions")) : null,
      parent ? el("span", {}, `for “${parent.title}”`) : null,
      a.mode === "code" ? el("span", { title: a.cwd }, base(a.cwd)) : el("span", {}, "Chat"),
      el("span", {}, modelName(a))].filter(Boolean)));
}
function plannedCard(t) {
  const now = async e => { e.target.disabled = true; try { await api(`/tasks/${t.id}/run`, { method: "POST" }); toast("Started"); } catch (err) { toast(err.message, true); } await refreshState(); askAgents(); };
  return el("div", { class: "card agent planned" }, el("div", { class: "top" }, icon("i-clock", "ic sm"), el("span", { class: "nm" }, t.title), el("span", { class: "grow" }),
    el("button", { class: "btn sm", "data-key": `run:${t.id}`, onclick: now }, "Run now")),
    el("div", { class: "a-meta" }, el("span", {}, t.when), t.next ? el("span", {}, `Next: ${clock(t.next)}`) : null), t.problem ? el("div", { class: "mcp-err", style: "margin-left:0" }, t.problem) : null);
}
const AGENT_GROUPS = [["needs", "Needs you"], ["working", "Working"], ["waiting", "Waiting for something"], ["stopped", "Stopped early"], ["done", "Finished in the last day"]];

function drawAgents() {
  const box = $("#agents"), wakes = {};
  for (const t of S.state.tasks) if (t.wake && t.on && t.chat) wakes[t.chat] = Math.min(t.next, wakes[t.chat] || Infinity);
  const list = (agents.data || []).map(a => (wakes[a.id] && !["needs", "working"].includes(a.state) ? { ...a, state: "waiting", wake: wakes[a.id] } : a));
  const planned = S.state.tasks.filter(t => t.on && !t.wake).sort((a, b) => a.next - b.next);
  const now = JSON.stringify([!!agents.data, list, planned, S.state.settings.models]);
  if (now === agents.drawn || box.matches(":active")) return;        // never under a finger that is pressing a button
  agents.drawn = now;
  const focus = document.activeElement?.dataset?.key, top = box.scrollTop, count = s => list.filter(a => a.state === s).length;
  const group = (name, cards, extra) => cards.length ? el("section", {}, el("h2", {}, name, el("span", { class: "count" }, String(cards.length)), el("span", { class: "grow" }), extra), ...cards) : null;
  const sum = [count("needs") && `${count("needs")} ${count("needs") === 1 ? "needs" : "need"} you`, count("working") && `${count("working")} working`, count("waiting") && `${count("waiting")} waiting`].filter(Boolean).join(" · ");
  box.textContent = "";
  box.append(el("div", { class: "a-in" },
    el("div", { class: "a-head" }, el("button", { class: "icon-btn", title: "Back", "data-key": "back", onclick: backFromAgents }, icon("i-back")), el("h1", {}, "Agents"),
      el("span", { class: "muted", role: "status" }, agents.data ? sum || "Nothing is running" : "Looking…")),
    ...AGENT_GROUPS.map(([s, name]) => group(name, list.filter(a => a.state === s).map(agentCard))),
    group("Scheduled", planned.map(plannedCard), el("button", { class: "btn sm", "data-key": "tasks", onclick: () => tasksModal() }, "Manage")),
    agents.data && !planned.length && !list.some(a => a.state !== "idle") ? el("p", { class: "muted" }, "Nothing here yet. Chats that are working, helpers and scheduled tasks show up here by themselves.") : null));
  $$(".since", box).forEach(tick);
  box.scrollTop = top;
  if (focus) $$("[data-key]", box).find(b => b.dataset.key === focus)?.focus();
}
