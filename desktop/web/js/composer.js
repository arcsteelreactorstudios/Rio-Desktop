"use strict";
/* The message box: text, attachments, waiting messages, folder and permissions. */

// ------------------------------------------------------------------ composer and chips
const input = $("#input");
function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, innerHeight * 0.4) + "px"; }
input.addEventListener("input", () => { autosize(); updateSend(); });
input.addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
});
function updateSend() {
  const b = $("#sendBtn");
  const typed = !!input.value.trim() || S.attachments.length > 0, stop = S.running && !typed;
  b.classList.toggle("stop", stop);
  b.innerHTML = ""; b.append(icon(stop ? "i-stop" : "i-send"));
  b.title = stop ? "Stop" : S.running ? "Send: RioFlow reads it at its next step (Enter)" : "Send (Enter)";
  b.disabled = !S.running && !typed && !S.queued.length;
  renderQueue();
}
$("#sendBtn").onclick = e => (e.currentTarget.classList.contains("stop") ? stopRun() : send());
const shownText = t => t.replace(/\n\n<(voice_mode|deep_research|files_changed)>[\s\S]*?<\/\1>/g, "").replace(/\n\n<attached_file name="([^"]*)">[\s\S]*?<\/attached_file>/g, "\n📎 $1");
function renderQueue() {
  const box = $("#queue"); box.textContent = ""; box.classList.toggle("hidden", !S.chat || !S.queued.length);
  for (const q of S.queued) box.append(el("div", { class: "q-item" }, pictures(q.images), el("span", { class: "q-text", title: shownText(q.text) }, shownText(q.text).trim()),
    el("span", { class: "q-note" }, S.running ? "RioFlow reads this next" : "Waiting: press send"),
    el("button", { class: "icon-btn", style: "width:24px;height:24px", title: "Take back", onclick: () => unqueue(q) }, icon("i-close", "ic sm"))));
}
async function unqueue(q) {
  const id = S.chat.id;
  try { if (!(await api(`/chats/${id}/queue/${q.id}`, { method: "DELETE" })).ok) return toast("RioFlow has already read that message."); }
  catch (e) { return toast(e.message, true); }
  if (S.chat?.id !== id) return;
  dequeue(q.id);
  if (!input.value.trim() && !q.images?.length && !q.text.includes("<attached_file ")) { input.value = q.text; autosize(); }       // back in the box, to change it
  updateSend();
}
function swapDraft(from, to) {                               // what you typed stays with the chat you typed it in
  if (from === to) return;
  S.drafts[from] = { text: input.value, attachments: S.attachments };
  const d = S.drafts[to]; delete S.drafts[to];
  input.value = d?.text || ""; S.attachments = d?.attachments || [];
  renderAttachments(); autosize();
}
function dequeue(id) { S.queued = S.queued.filter(q => q.id !== id); updateSend(); }

/** Deep research, for the next message only. */
function setResearch(on) {
  const b = $("#researchBtn"); S.research = on; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); askHint();
}
$("#researchBtn").onclick = () => { setResearch(!S.research); if (!touch) input.focus(); };
$("#attachBtn").onclick = () => $("#fileInput").click();
$("#fileInput").onchange = async e => { const files = [...e.target.files]; e.target.value = ""; await attach(files); };
input.addEventListener("paste", e => {
  const files = [...e.clipboardData.files];
  if (!files.length || e.clipboardData.types.includes("text/plain")) return;      // copied text can carry a picture of itself
  e.preventDefault(); attach(files);
});
// a file dropped anywhere in the window is attached (left alone, the window would open the file instead of RioFlow)
document.addEventListener("dragover", e => { if (e.dataTransfer.types.includes("Files")) e.preventDefault(); });
document.addEventListener("drop", e => { if (e.dataTransfer.files.length) { e.preventDefault(); attach([...e.dataTransfer.files]); } });
const MAX_SIDE = 1920;                 // as large as local models look at; keeps screenshots readable
async function pictureOf(file) {
  const bmp = await createImageBitmap(file), k = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
  const c = el("canvas"); c.width = Math.max(1, Math.round(bmp.width * k)); c.height = Math.max(1, Math.round(bmp.height * k));
  const g = c.getContext("2d"); g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); g.drawImage(bmp, 0, 0, c.width, c.height);
  bmp.close();
  return c.toDataURL("image/jpeg", 0.9);
}
async function attach(files) {
  for (const f of files) {
    if (f.type.startsWith("image/") && f.type !== "image/svg+xml") {
      try { S.attachments.push({ name: f.name, image: await pictureOf(f) }); }
      catch { toast(`${f.name} couldn't be opened as a picture`, true); }
      continue;
    }
    if (f.size > 1_000_000) { toast(`${f.name} is over 1 MB; ask RioFlow to read it from disk instead`, true); continue; }
    const text = await f.text();
    if (text.includes("\u0000")) { toast(`${f.name} isn't a text file`, true); continue; }
    S.attachments.push({ name: f.name, text });
  }
  renderAttachments(); updateSend(); input.focus();
}
const imageUrl = name => `/api/images/${name}?t=${encodeURIComponent(TOKEN)}`;
const pictures = names => names?.length ? el("div", { class: "pics" }, names.map(n =>
  el("img", { src: imageUrl(n), alt: "Attached picture", title: "Click to enlarge or shrink", onclick: e => e.target.classList.toggle("big") }))) : null;
function renderAttachments() {
  const box = $("#attachList"); box.textContent = "";
  S.attachments.forEach((a, i) => box.append(el("span", { class: "attach" }, a.image && el("img", { src: a.image, alt: "" }), a.name,
    el("button", { class: "icon-btn", style: "width:20px;height:20px", title: "Remove", onclick: () => { S.attachments.splice(i, 1); renderAttachments(); updateSend(); } }, icon("i-close", "ic sm")))));
}

async function pickFolder() {
  let path = null;
  if (window.pywebview?.api?.pick_folder) path = await window.pywebview.api.pick_folder(target().cwd);
  else path = (await ask({ title: "Working folder", text: "The folder on the PC that RioFlow works in.", value: target().cwd, ok: "Use this folder" }))?.trim();
  if (!path) return;
  if (S.chat) {
    try { await api(`/chats/${S.chat.id}`, { method: "PATCH", body: { cwd: path } }); S.chat.cwd = path; }
    catch (e) { return toast(e.message, true); }
  } else S.draft.cwd = path;
  renderAll(); refreshState();
}

function permMenu(anchor) {
  const mode = S.state.settings.permission_mode;
  showMenu(anchor, [
    { head: "Before RioFlow runs commands or changes files" },
    { label: "Ask first", sub: "approve each action", sel: mode === "ask", act: () => setPerm("ask") },
    { label: "Auto-approve", sub: "RioFlow acts without asking", sel: mode === "auto", act: () => setPerm("auto") },
    { head: S.state.settings.injection_guard ? "Sky Wave, and anything after a suspected prompt injection, always asks." : "Sky Wave always asks." },
  ]);
}
async function setPerm(mode) {
  if (mode === "auto" && !await ask({ title: "Turn on Auto-approve?", text: "RioFlow will run commands, edit files and add MCP servers without asking.", ok: "Turn on" })) return;
  await api("/settings", { method: "PATCH", body: { permission_mode: mode } });
  await refreshState();
}
async function toggleSky() {
  if (!S.chat && !S.state.on_phone) return toast("Start a chat first. RioFlow can also ask for Sky Wave when it needs it.");
  if (S.state.on_phone && S.mode === "chat") return toast("Sky Wave works in Code chats. Switch to Code first.");
  const on = !!S.chat && S.state.skywave.chat === S.chat.id;
  if (!on && !await ask({ title: "Turn on Sky Wave for this chat?", text: "RioFlow will be able to see app windows and click, type and launch apps on this PC until you stop it (Ctrl+Alt+X on the PC).", ok: "Turn on" })) return;
  if (!S.chat) await openChat((await api("/chats", { method: "POST", body: { ...S.draft, mode: "code" } })).id);
  await api(`/chats/${S.chat.id}/skywave`, { method: "POST", body: { on: !on } });
  await refreshState();
  if (!on) offerPane("skywave");
}
