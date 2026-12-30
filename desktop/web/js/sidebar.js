"use strict";
/* The chat list, Chat / Code mode, renaming and deleting. */

// ------------------------------------------------------------------ boot and polling
let drawn = "", missed = 0;
/** Ask the PC what is going on. The page is only redrawn when something changed. */
async function refreshState() {
  let st;
  try { st = await api("/state", { wait: 8000 }); missed = 0; } catch (e) { missed++; }
  $("#offline").classList.toggle("hidden", missed < 2);
  if (!st) return;
  S.state = st;
  const open = S.chat && st.chats.find(c => c.id === S.chat.id);              // RioFlow names a chat after its first reply
  if (open && open.title !== S.chat.title && document.activeElement !== $("#chatTitle")) { S.chat.title = open.title; $("#chatTitle").textContent = open.title; }
  document.body.classList.toggle("member", isMember());
  if (!S.draft.model) Object.assign(S.draft, st.default_model);
  if (!S.draft.cwd) S.draft.cwd = st.settings.default_cwd;
  if (!S.draft.effort) S.draft.effort = st.settings.effort;
  const name = st.settings.user_name || "";
  if (!S.mode) applyMode(st.settings.mode === "code" ? "code" : "chat");
  $("#greeting").textContent = `${MODE_TEXT[S.mode].greet}${name ? ", " + name : ""}?`;
  askHint();
  $("#userName").textContent = name || "You";
  $("#avatar").textContent = (name || "Y")[0].toUpperCase();
  if (S.chat && S.pane === "env") await refreshDetails();
  if (S.learnedAt !== undefined && st.learned.at > S.learnedAt) toast(st.learned.count === 1 ? "Remembered something new about you" : `Remembered ${st.learned.count} new things about you`);
  S.learnedAt = st.learned.at;
  const now = JSON.stringify([st, S.chat?.id, S.running, S.details.outputs, S.details.shells]);
  if (now === drawn) return;
  drawn = now;
  renderSidebar(); renderAll();
  $("#autoCount").textContent = st.automations.length || "";
  const stuckPlans = st.plans.filter(p => ["review", "paused"].includes(p.state)).length;
  $("#planCount").textContent = stuckPlans ? `${stuckPlans} ${stuckPlans === 1 ? "needs" : "need"} you` : st.plans.filter(p => ["planning", "running"].includes(p.state)).length || "";
  $("#planCount").classList.toggle("warn", !!stuckPlans);
  $("#studyCount").textContent = st.study.reduce((n, s) => n + s.due, 0) || "";
  $("#watchCount").textContent = st.watch.on ? (st.watch.away ? "On, you are out" : "On") : ""; $("#watchCount").classList.toggle("warn", st.watch.on);
  $("#knowCount").textContent = st.knowledge.length || "";
  $("#taskCount").textContent = st.tasks.filter(t => t.on).length || "";
  const need = st.chats.filter(c => c.waiting).length;
  $("#agentCount").textContent = need ? `${need} ${need === 1 ? "needs" : "need"} you` : st.chats.filter(c => c.active).length || "";
  $("#agentCount").classList.toggle("warn", !!need);
}
function renderAll() { if (!S.state) return; drawDraft(); renderComposer(); renderDetails(); renderRuntime(); renderServer(); renderSkyState(); }
let asking = false;
async function poll() {
  if (document.hidden || asking) return;
  asking = true;
  try { await refreshState(); } finally { asking = false; }
}
setInterval(poll, 4000);
document.addEventListener("visibilitychange", poll);

// ------------------------------------------------------------------ sidebar
const DAY = 86400000;
function dayGroup(sec) {
  const today = new Date().setHours(0, 0, 0, 0), t = sec * 1000;
  return t >= today ? "Today" : t >= today - DAY ? "Yesterday" : t >= today - 7 * DAY ? "Last 7 days" : "Older";
}
function ago(sec) {
  const s = Date.now() / 1000 - sec;
  return s < 90 ? "now" : s < 3600 ? `${Math.round(s / 60)}m` : s < 86400 ? `${Math.round(s / 3600)}h` : s < 86400 * 30 ? `${Math.round(s / 86400)}d` : new Date(sec * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}
function renderSidebar() {
  for (const b of $$("#modeToggle button")) {                // a chat of the other mode that needs you, or is working
    const there = (S.state?.chats || []).filter(c => (c.mode || "code") === b.dataset.mode && b.dataset.mode !== S.mode);
    b.classList.toggle("needs-you", there.some(c => c.waiting)); b.classList.toggle("busy", there.some(c => c.active));
  }
  const q = $("#search").value.trim().toLowerCase();
  const list = $("#chatList"); list.textContent = "";
  const chats = (S.state?.chats || []).filter(c => (c.mode || "code") === S.mode && (!q || c.title.toLowerCase().includes(q) || c.cwd.toLowerCase().includes(q) || (found.q === q && found.text[c.id])));
  for (const g of chatGroups(chats)) {
    const shut = g.own && !q && folded[g.key], sign = g.icon ? icon(g.icon, "ic sm") : null;
    const box = el("div", { class: "group" }, g.own ? el("button", { class: "group-name", "aria-expanded": String(!shut), onclick: () => foldGroup(g.key) }, sign, g.name, el("span", { class: "g-n" }, g.chats.length)) : el("div", { class: "group-name", title: g.title }, sign, g.name));
    for (const c of shut ? [] : g.chats) {
      const live = c.active || (S.chat?.id === c.id && S.running);
      box.append(el("button", { class: "chat-item" + (S.chat?.id === c.id ? " active" : ""), title: c.title, onclick: () => openChat(c.id) },
        live ? el("span", { class: "live" + (c.waiting ? " wait" : ""), title: c.waiting ? "Needs your answer" : "Working" }) : null, el("span", { class: "t" }, c.title, q && found.q === q && found.text[c.id] ? el("small", { class: "hit" }, found.text[c.id]) : null),
        el("span", { class: "when" }, c.waiting ? "needs you" : ago(c.updated)),
        el("span", { class: "del", role: "button", title: "Rename, pin, folder, copy, delete…", onclick: e => { e.stopPropagation(); chatMenu(c, e.currentTarget); } }, icon("i-dots", "ic sm"))));
    }
    list.append(box);
  }
  if (!chats.length) list.append(el("div", { class: "group-name" }, q ? "No matches" : "Your chats will appear here"));
}
let found = { q: "", text: {} }, finding = 0;              // chats with the searched words in their messages
$("#search").addEventListener("input", () => {
  renderSidebar(); clearTimeout(finding);
  const q = $("#search").value.trim().toLowerCase(); if (q.length < 2) return;
  finding = setTimeout(async () => {
    try { const r = await api(`/chats/find?q=${encodeURIComponent(q)}`); found = { q, text: Object.fromEntries(r.map(x => [x.id, x.text])) }; renderSidebar(); } catch { /* the titles still match */ }
  }, 300);
});

// ------------------------------------------------------------------ Chat / Code mode
function askHint() {                                          // what the empty message box says
  $("#input").placeholder = S.research ? (narrow.matches ? "What should RioFlow find out?" : "What should RioFlow find out? Add a screenshot to find a website…") : MODE_TEXT[S.mode].input.replace("RioFlow", S.state?.name || "RioFlow");
}
function applyMode(mode) {
  if (isMember()) mode = "chat";
  S.mode = mode;
  document.body.classList.toggle("mode-chat", mode === "chat");
  $$("#modeToggle button").forEach(b => { const on = b.dataset.mode === mode; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
  askHint();
  $("#homeHint").textContent = isMember() ? "Ask, explore and look things up. Only you see your chats." : MODE_TEXT[mode].hint;
  $(".side-label").textContent = mode === "chat" ? "Chats" : "Projects";
  if (mode === "chat") closePane();
}
async function setMode(mode, { home = true } = {}) {
  if (mode === S.mode) return;
  applyMode(mode);
  api("/settings", { method: "PATCH", body: { mode } }).catch(() => { });   // reopen in this mode next time
  if (home) goHome();
  await refreshState();
  if (mode === "code" && innerWidth >= 1100 && !S.pane) openPane("env");
}
$$("#modeToggle button").forEach(b => (b.onclick = () => { setMode(b.dataset.mode); if (narrow.matches) showSide(true); }));   // on a phone the list stays: the next tap is a chat in it
$("#newChat").onclick = () => goHome();
function showSide(on) { $("#app").classList.toggle("side-hidden", !on); $("#expandSide").classList.toggle("hidden", on); }
$("#collapseSide").onclick = () => showSide(false);
$("#expandSide").onclick = () => showSide(true);
document.addEventListener("keydown", e => {
  if (!e.ctrlKey || e.altKey || e.shiftKey || $("dialog.ask") || $(".meet")) return;
  const act = { n: goHome, k: () => { showSide(true); $("#search").focus(); $("#search").select(); }, ",": () => openSettings("general") }[e.key.toLowerCase()];
  if (act) { e.preventDefault(); closeModal(); act(); }
});
const narrow = matchMedia("(max-width: 900px)");          // phones and small windows: the sidebar is a drawer over the chat
narrow.onchange = () => showSide(!narrow.matches);
const touch = matchMedia("(pointer: coarse)").matches;    // don't pop up the on-screen keyboard by itself
$(".main").addEventListener("click", e => { if (narrow.matches && !e.target.closest("#expandSide")) showSide(false); });

async function renameChat(c) {
  const title = (await ask({ title: "Rename chat", value: c.title, ok: "Rename" }))?.trim();
  if (!title || title === c.title) return;
  try {
    const saved = await api(`/chats/${c.id}`, { method: "PATCH", body: { title } });
    if (S.chat?.id === c.id) { S.chat.title = saved.title; $("#chatTitle").textContent = saved.title; }
    await refreshState();
  } catch (e) { toast(e.message, true); }
}
$("#renameBtn").onclick = () => S.chat && renameChat(S.chat);
async function deleteChat(c) {
  if (!await ask({ title: "Delete this chat?", text: `"${c.title}" will be deleted. This can't be undone.`, ok: "Delete", danger: true })) return;
  await api(`/chats/${c.id}`, { method: "DELETE" });
  if (S.chat?.id === c.id) goHome();
  refreshState();
}
