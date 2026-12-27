"use strict";
/* The models: names, prompts, the picker, the context meter, launching a server. */

// ------------------------------------------------------------------ model picker
function providerOf(id) { return (S.state?.providers || []).find(p => p.id === id); }
const EFFORT_INFO = {
  low: ["Low", "fast, light checking"], medium: ["Medium", "Recommended"], high: ["High", "thorough"],
  extra: ["Extra", "very thorough"], max: ["Max", "slowest, most careful"],
};
function effortOf() { return target().effort || S.state?.settings.effort || "medium"; }
function modelName(t = target()) { const p = providerOf(t.provider); return p ? nameOf(p, t.model) : t.model || "pick a model"; }
const prefsOf = (p, m) => S.state?.settings.models[`${p.id}|${m}`] || {};
const nameOf = (p, m) => prefsOf(p, m).name || (p.id === "rio" ? "Rio 9B" : m || "pick a model");
const inRio = pid => pid === "rio" || pid === "downloads";          // both run in RioFlow's own engine, one model at a time
const rioHolds = t => S.state.runtime.model === t.model;
const provName = p => (p.id !== "downloads" && p.models?.length === 1 && prefsOf(p, p.models[0]).name) || p.label;       // one model: the server goes by its name
const isDefault = (p, m) => S.state.default_model.provider === p.id && S.state.default_model.model === m;
async function saveModel(p, model, changes, done) {
  try { await api("/models", { method: "PATCH", body: { provider: p.id, model, ...changes } }); await refreshState(); } catch (e) { toast(e.message, true); return false; }
  if (changes.default && !S.chat) Object.assign(S.draft, S.state.default_model);
  renderAll(); toast(done); return true;
}
function customizeModel(p, model) {                          // its name and its system prompt
  return new Promise(done => {
    const was = prefsOf(p, model);
    const name = el("input", { class: "ask-in", maxlength: "60", placeholder: p.id === "rio" ? "Rio 9B" : model, autocomplete: "off", spellcheck: "false", "aria-label": "Name" });
    const prompt = el("textarea", { class: "ask-in", rows: "8", maxlength: "40000", placeholder: "You are…", "aria-label": "System prompt" });
    name.value = was.name || ""; prompt.value = was.prompt || "";
    const form = el("form", { onsubmit: async e => { e.preventDefault(); if (await saveModel(p, model, { name: name.value, prompt: prompt.value }, "Model saved")) box.close(); } },
      el("div", { class: "ask-t" }, `Customize ${nameOf(p, model)}`),
      el("div", { class: "ask-x" }, "Name. Leave it empty for the original name."), name,
      el("div", { class: "ask-x", style: "margin-top:14px" }, "System prompt: who this model is and how it behaves. RioFlow's tools and approvals still work. It counts from your next message, in every chat with this model."), prompt,
      el("div", { class: "ask-b" }, el("button", { class: "btn", type: "button", onclick: () => box.close() }, "Cancel"), el("button", { class: "btn primary", type: "submit" }, "Save")));
    const box = el("dialog", { class: "ask", "aria-label": "Customize model" }, form);
    box.addEventListener("keydown", e => e.stopPropagation());
    box.addEventListener("close", () => { box.remove(); done(); });
    document.body.append(box); box.showModal(); if (!touch) name.focus();
  });
}
function renderComposer() {
  if (!S.state) return;
  const b = $("#composerModel"); b.textContent = "";
  b.append(el("span", {}, `${modelName()} · ${EFFORT_INFO[effortOf()][0]}`), icon("i-chev", "ic sm"));
}

function modelMenu(anchor) {
  const items = [{ head: "Higher effort makes RioFlow more thorough, but slower." }];
  for (const [k, [label, sub]] of Object.entries(EFFORT_INFO)) items.push({ label, sub, sel: effortOf() === k, act: () => pickEffort(k) });
  for (const p of S.state.providers) {
    items.push({ head: provName(p) + (p.local ? " · on this PC" : "") });
    if (p.id === "rio") items.push({ label: nameOf(p, "rio"), sub: isDefault(p, "rio") ? "default" : S.state.runtime.state, sel: target().provider === "rio", act: () => pickModel("rio", "rio") });
    else {
      for (const m of (p.models || []).slice(0, 40)) items.push({ label: nameOf(p, m), sub: isDefault(p, m) ? "default" : "", sel: target().provider === p.id && target().model === m, act: () => pickModel(p.id, m) });
      if (p.id !== "downloads") items.push({ label: "Type a model name…", act: async () => { const m = (await ask({ title: "Model name", text: `The model to use from ${p.label}.`, value: "", ok: "Use this model" }))?.trim(); if (m) pickModel(p.id, m); } });
    }
  }
  if (isMember()) return showMenu(anchor, S.chat && S.context ? [...items, { head: contextText(S.context)[1] }, { label: "Compact this chat now", act: compactNow }] : items);
  const now = providerOf(target().provider), model = target().model;
  items.push({ head: "" });
  if (now && model) {
    items.push({ label: "Name and system prompt…", act: () => customizeModel(now, model) });
    if (!isDefault(now, model)) items.push({ label: "Use for new chats", act: () => saveModel(now, model, { default: true }, `New chats start with ${nameOf(now, model)}`) });
  }
  items.push({ label: "Context size…", act: () => contextMenu(anchor) }, { label: "Get more models…", act: openCatalogue }, { label: "Add a provider or API key…", act: () => openSettings("models") });
  showMenu(anchor, items);
}
$("#composerModel").onclick = e => modelMenu(e.currentTarget);
async function pickModel(provider, model) {
  if (S.chat) {
    try { await api(`/chats/${S.chat.id}`, { method: "PATCH", body: { provider, model } }); Object.assign(S.chat, { provider, model }); refreshContext(); }
    catch (e) { return toast(e.message, true); }
  } else Object.assign(S.draft, { provider, model });
  renderAll();
}
async function pickEffort(effort) {
  try {
    if (S.chat) { await api(`/chats/${S.chat.id}`, { method: "PATCH", body: { effort } }); S.chat.effort = effort; }
    else S.draft.effort = effort;
    await api("/settings", { method: "PATCH", body: { effort } });          // new chats start here too
  } catch (e) { return toast(e.message, true); }
  await refreshState();
}


// ------------------------------------------------------------------ context window
// how full the model's context window is
async function refreshContext() {
  const id = S.chat?.id;
  if (!id) return renderContext(null);
  const c = await api(`/chats/${id}/context`).catch(() => null);
  if (S.chat?.id === id) renderContext(c);
}
const kTok = n => (n < 1000 ? String(n) : n < 1e6 ? `${+(n / 1000).toFixed(n < 1e4 ? 1 : 0)}K` : `${+(n / 1e6).toFixed(1)}M`);
function contextText(c) {
  const about = c.estimate ? "about " : "";
  if (!c.window) return [`${about}${kTok(c.used)}`, `${about}${c.used.toLocaleString()} tokens used. This model's server doesn't say how many it can hold.`];
  const p = Math.min(100, c.used / c.window * 100);
  return [p > 0 && p < 1 ? "<1%" : `${c.estimate ? "~" : ""}${Math.floor(p)}%`, `Context: ${about}${c.used.toLocaleString()} of ${c.window.toLocaleString()} tokens used`];
}
function renderContext(c) {
  S.context = c;
  const b = $("#ctxMeter"); b.classList.toggle("hidden", !c);
  if (!c) return;
  const p = c.window ? Math.min(100, c.used / c.window * 100) : 0, [short, long] = contextText(c);
  $("span", b).textContent = short; b.title = long; b.setAttribute("aria-label", long);
  $("svg", b).classList.toggle("hidden", !c.window);
  $(".fill", b).setAttribute("stroke-dasharray", `${p} 100`);
  b.classList.toggle("high", p >= 75 && p < 90); b.classList.toggle("full", p >= 90);
}
const CTX_SIZES = [32768, 65536, 131072, 262144, 524288, 1048576];
const ctxName = n => (n % 1048576 === 0 ? `${n / 1048576}M` : n % 1024 === 0 ? `${n / 1024}K` : n.toLocaleString());
async function contextMenu(anchor) {
  const pid = target().provider, used = S.chat && S.context ? S.context.used : 0;
  const items = S.chat && S.context ? [{ head: contextText(S.context)[1] },
    { label: "Compact this chat now", sub: "RioFlow does it by itself at 80%, or at 400K tokens", act: compactNow }] : [];
  if (isMember()) return showMenu(anchor, items);
  let c;
  try { c = await api(`/providers/${pid}/context?model=${encodeURIComponent(target().model)}`); } catch (e) { return toast(e.message, true); }
  if (!c.max) return showMenu(anchor, [...items, { head: "RioFlow can only change this for models running in llama.cpp on this PC." }]);
  const sizes = [...new Set([...CTX_SIZES.filter(n => n <= c.max), c.size, c.max])].sort((a, b) => a - b);
  items.push({ head: "Context size · changing it restarts the model" });
  for (const n of sizes) items.push({ label: ctxName(n), sub: n < used ? "too small for this chat" : n === c.max ? "most this model supports" : "", sel: n === c.size, act: () => setContext(pid, n) });
  items.push({ label: "Type a size…", act: async () => {
    const typed = await ask({ title: "Context size", text: `In tokens, up to ${c.max.toLocaleString()}.`, value: "", hint: "200000 or 200K", ok: "Use this size" });
    if (typed === null) return;
    const m = typed.trim().match(/^([\d.,]+)\s*([km]?)$/i);
    if (m) setContext(pid, Math.round(parseFloat(m[1].replace(/,/g, "")) * ({ k: 1024, m: 1048576 }[m[2].toLowerCase()] || 1)));
    else toast("Type a number such as 200000 or 200K", true);
  } });
  showMenu(anchor, items);
}
async function setContext(pid, size) {
  if (size < 4096) return toast("The smallest size is 4096 tokens", true);
  toast(`Restarting the model with ${ctxName(size)} of context…`);
  clearTimeout(toast.h);                                   // stays until the model is back
  try {
    if (pid === "rio" && !S.state.settings.rio_server_url) await api("/settings", { method: "PATCH", body: { rio_context: size } });
    else await api(`/providers/${pid}/context`, { method: "POST", body: { size, model: target().model } });
    toast(`Context size is now ${ctxName(size)}`);
  } catch (e) { toast(e.message, true); }
  await refreshState(); refreshContext();
}
async function compactNow() {
  if (!rioReady()) return;
  const id = S.chat.id;
  try {
    const r = await api(`/chats/${id}/compact`, { method: "POST" });
    if (S.chat?.id !== id) return;
    if (r.queued) return toast("RioFlow will compact this chat at its next step");
    S.running = true; updateSend(); renderSidebar(); subscribe(0);
  } catch (e) { toast(e.message, true); }
}
function compactMark(m) {                                   // everything above stays readable; the model works from the summary
  $("#transcript").append(el("details", { class: "compact-mark" },
    el("summary", {}, `Chat compacted · ${kTok(m.before)} → ${kTok(m.after)} tokens`), el("div", { class: "md", html: md(m.text) })));
}
$("#ctxMeter").onclick = e => contextMenu(e.currentTarget);


// ------------------------------------------------------------------ the Launch button of a model server
const SERVER_TAG = { running: ["running", "ok"], starting: ["starting", "warn"], error: ["problem", "bad"], off: ["not running", ""], checking: ["checking", ""] };
function renderServer() {                                   // above the message box while the chosen model's server is off
  const p = providerOf(target().provider), s = p?.server, note = $("#serverNote");
  const show = s && ["off", "starting", "error"].includes(s.state);
  note.classList.toggle("hidden", !show);
  const key = show ? `${p.id} ${provName(p)} ${s.state} ${s.message}` : "";
  if (note.dataset.key === key) return;                     // redrawing every few seconds could swallow a tap
  note.dataset.key = key; note.textContent = "";
  if (!show) return;
  note.append(el("span", { class: "grow" }, s.state === "starting" ? `${provName(p)} is starting. A big model can take a few minutes.` : s.state === "error" ? `${provName(p)} didn't start. ${s.message}` : `${provName(p)} is not running. It starts when you send a message.`));
  if (s.state !== "starting" && !isMember()) note.append(el("button", { class: "btn sm primary", onclick: e => launchServer(p, e.currentTarget) }, s.state === "error" ? "Try again" : "Launch"));
}
async function launchServer(p, button) {
  button.disabled = true;
  try { p.server = await api(`/providers/${p.id}/launch`, { method: "POST" }); toast(p.server.state === "running" ? `${provName(p)} is already running` : `Starting ${provName(p)}…`); }
  catch (e) { toast(e.message, true); }
  button.disabled = false;
  await refreshState();
}
async function setLaunch(p) {
  const v = await ask({ title: `Launch ${p.label}`, text: "The file or command that starts this server on the PC. It opens in its own window. Leave it empty to remove the button.", value: p.launch || "", hint: "C:\\AI\\start-server.bat", ok: "Save" });
  if (v === null) return;
  try { await api(`/providers/${p.id}`, { method: "PATCH", body: { launch: v } }); await refreshState(); openSettings("models"); toast(v.trim() ? "Launch button saved" : "Launch button removed"); }
  catch (e) { toast(e.message, true); }
}

// ------------------------------------------------------------------ runtime banner
function renderRuntime() {
  if (fillGetting($("#runtimeNote"), target())) return;
  const t = target(), held = rioHolds(t), rt = held ? S.state.runtime : { state: "idle" }; const note = $("#runtimeNote");
  if (rt.state === "ready" || !inRio(t.provider)) { note.classList.add("hidden"); return; }
  note.className = "runtime-note" + (rt.state === "error" ? " error" : "");
  note.textContent = "";
  note.append(icon("rio-logo"), el("span", {}, rt.message || (rt.state === "idle" ? `${modelName()} loads when you send a message` : `Getting ${modelName()} ready…`)));
  if (rt.progress != null) note.append(el("span", { class: "bar" }, el("i", { style: `width:${Math.round(rt.progress * 100)}%` })));
  if (rt.state === "error") note.append(el("button", { class: "btn sm", onclick: async () => { await api("/runtime/retry", { method: "POST" }); refreshState(); } }, "Try again"));
  if (!isMember() && t.provider === "rio" && rt.state === "error") note.append(el("button", { class: "btn sm", onclick: useModelFile }, "I have the file"));
}
async function useModelFile() {
  const path = window.pywebview?.api?.pick_file ? await window.pywebview.api.pick_file() : (await ask({ title: "Rio 9B model file", text: "Full path of the Rio 9B .gguf file on the PC.", value: "", ok: "Use this file" }))?.trim();
  if (!path) return;
  try { await api("/runtime/model", { method: "POST", body: { path } }); refreshState(); } catch (e) { toast(e.message, true); }
}
