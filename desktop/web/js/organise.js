"use strict";
/* Order in the chats: the menu of a chat, folders, the archive, branches, temporary chats, the menu under a reply and the + menu of the message box. */

const folded = (() => { try { return JSON.parse(localStorage.getItem("rio_folded")); } catch { return null; } })() || { archive: true };       // which groups of the chat list are closed
function foldGroup(key) { folded[key] = !folded[key]; try { localStorage.setItem("rio_folded", JSON.stringify(folded)); } catch { /* private window */ } renderSidebar(); }

/** The chats of the list in groups: pinned, your folders, the rest as before, archived. */
function chatGroups(chats) {
  const put = (key, name, c, more = {}) => { if (!groups.has(key)) groups.set(key, { key, name, chats: [], ...more }); groups.get(key).chats.push(c); }, groups = new Map();
  for (const c of chats) if (c.pinned && !c.archived) put("pinned", "Pinned", c, { icon: "i-pin" });
  for (const name of [...new Set(chats.filter(c => c.folder && !c.pinned && !c.archived).map(c => c.folder))].sort((a, b) => a.localeCompare(b)))
    for (const c of chats) if (c.folder === name && !c.pinned && !c.archived) put("f:" + name, name, c, { icon: "i-folder", own: true });
  const rest = chats.filter(c => !c.pinned && !c.folder && !c.archived), talk = c => isMember() || c.cwd === placeHome(c.computer);     // no project folder yet: by day
  for (const c of rest) if (talk(c)) put("d:" + dayGroup(c.updated), dayGroup(c.updated), c);
  for (const c of rest) if (!talk(c)) put("p:" + c.computer + base(c.cwd), base(c.cwd) + (c.computer ? ` · ${placeName(c.computer)}` : ""), c, { icon: "i-folder", title: c.cwd });
  for (const c of chats) if (c.archived) put("archive", "Archived", c, { icon: "i-box", own: true });
  return [...groups.values()];
}
async function putChat(c, changes, done) {
  try { await api(`/chats/${c.id}`, { method: "PATCH", body: changes }); await refreshState(); if (done) toast(done); } catch (e) { toast(e.message, true); }
}
function chatMenu(c, anchor) {
  showMenu(anchor, [
    { label: "Rename…", act: () => renameChat(c) },
    { label: c.pinned ? "Take off the top" : "Pin to the top", act: () => putChat(c, { pinned: !c.pinned }) },
    { label: "Put in a folder…", act: () => folderMenu(c, anchor) },
    { label: c.archived ? "Take out of the archive" : "Archive", act: () => putChat(c, { archived: !c.archived }, c.archived ? "" : "Archived. It is at the end of the list") },
    { label: "Make a copy", act: () => branchChat(c.id) },
    { label: "Save as a file…", act: () => exportMenu(c.id, anchor) },
    { label: "Delete…", act: () => deleteChat(c) },
  ], true);
}
function folderMenu(c, anchor) {
  const all = [...new Set(S.state.chats.map(x => x.folder).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  showMenu(anchor, [{ head: "Folder" }, ...all.map(name => ({ label: name, sel: c.folder === name, act: () => putChat(c, { folder: name }) })),
    { label: "New folder…", act: async () => { const name = (await ask({ title: "New folder", value: "", ok: "Put it there" }))?.trim(); if (name) putChat(c, { folder: name }); } },
    c.folder ? { label: "No folder", act: () => putChat(c, { folder: "" }) } : null].filter(Boolean), true);
}
async function branchChat(id, ts) {
  try { const c = await api(`/chats/${id}/branch`, { method: "POST", body: ts ? { ts } : {} }); await refreshState(); await openChat(c.id); toast("This is a copy. The first chat is as it was"); } catch (e) { toast(e.message, true); }
}
function exportMenu(id, anchor) {
  const save = (kind, label) => ({ label, act: async () => {
    try {
      if (window.pywebview) return toast(`Saved in Downloads: ${(await api(`/chats/${id}/export`, { method: "POST", body: { kind } })).name}`);
      const f = await api(`/chats/${id}/export?kind=${kind}`);                       // another device: it goes there
      if (window.RioPhone) { await copyText(f.text); return toast("Copied. Paste it where you want it"); }
      const a = el("a", { href: URL.createObjectURL(new Blob([f.text])), download: f.name }); a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    } catch (e) { toast(e.message, true); }
  } });
  showMenu(anchor, [{ head: "Save this chat as" }, save("md", "Text with formatting (Markdown)"), save("html", "Web page"), save("json", "Data (JSON)")], true);
}

// ------------------------------------------------------------------ under a message
function branchButton(ts) {
  return el("button", { class: "icon-btn copy-msg branch-msg", title: "Continue from here in a copy", onclick: () => S.chat && branchChat(S.chat.id, ts) }, icon("i-branch", "ic sm"));
}
function replyMenu(anchor, body) {
  const mine = [...$$("#transcript .msg-user[data-ts]")].filter(m => m.compareDocumentPosition(anchor) & Node.DOCUMENT_POSITION_FOLLOWING).pop();
  const text = () => $$(".md", body).map(m => m.innerText).join("\n\n"), id = S.chat?.id;
  const again = more => async () => {
    if (!rioReady()) return;
    try { const c = await api(`/chats/${id}/branch`, { method: "POST", body: { ts: +mine.dataset.ts, again: true, ...more } }); await refreshState(); await openChat(c.id); toast("A new answer in a copy. The first one stays in the other chat"); } catch (e) { toast(e.message, true); }
  };
  const others = () => showMenu(anchor, [{ head: "Answer again with" }, ...S.state.providers.flatMap(p => (p.models || []).map(m => ({ label: nameOf(p, m), sub: p.label, act: again({ provider: p.id, model: m }) })))]);
  showMenu(anchor, [
    mine && !S.running ? { label: "Answer again", sub: "in a copy of the chat", act: again({}) } : null,
    mine && !S.running ? { label: "Answer again with another model…", act: others } : null,
    V.on ? null : V.aloud && (V.waiting || V.playing.length) ? { label: "Stop reading", act: shutUp } : { label: "Read aloud", act: () => readAloud(text()) },
    { label: "Save as a note", act: async () => { const name = (await ask({ title: "Name of the note", value: S.chat?.title || "", ok: "Save" }))?.trim(); if (!name) return; try { await api("/library/notes", { method: "POST", body: { name, text: text() } }); toast("Saved in Library > Notes"); refreshState(); } catch (e) { toast(e.message, true); } } },
  ].filter(Boolean));
}
async function readAloud(text) {
  V.mouth ||= new AudioContext(); V.mouth.resume();
  try { if (!(await voiceFiles())) return; } catch (e) { return toast(e.message, true); }
  shutUp(); V.aloud = true;
  let rest = text.replace(/```[\s\S]*?(```|$)/g, "\n") + "\n";
  for (let end; rest.trim() && (end = pieceEnd(rest, false) || rest.length);) { speakPiece(rest.slice(0, end)); rest = rest.slice(end); }
}

// ------------------------------------------------------------------ the + menu
$("#moreBtn").onclick = e => {
  const at = e.currentTarget, all = !isMember();
  showMenu(at, [
    { label: "Prompts and assistants", sub: "or type / in the message box", act: () => libraryModal() },
    { label: "Dictate", sub: "speak, and it is written here", act: dictate },
    navigator.mediaDevices?.getUserMedia && !window.RioPhone ? { label: "Take a picture", sub: "show something to the camera", act: async () => { const p = await takePicture(); if (p) { S.attachments.push({ name: "camera.jpg", image: p }); renderAttachments(); updateSend(); } } } : null,
    all ? { label: "Compare models", sub: "one question, several answers", act: () => compareModal() } : null,
    { label: "Temporary chat", sub: "no memory, gone when RioFlow restarts", act: () => { goHome(); S.draft.temporary = true; drawDraft(); } },
  ].filter(Boolean));
};
/** What is special about the chat you are about to start. */
function drawDraft() {
  const box = $("#draftNote"), d = S.draft, a = d.assistant && S.state?.library.assistants.find(x => x.id === d.assistant);
  const now = S.chat ? [S.chat.temporary && "Temporary chat: no memory, and it is gone when RioFlow restarts", S.chat.assistant?.name && `Assistant: ${S.chat.assistant.name}`] : [d.temporary && "Temporary chat: no memory, and it is gone when RioFlow restarts", a && `Assistant: ${a.name}`];
  const text = now.filter(Boolean).join(" · ");
  box.classList.toggle("hidden", !text); box.textContent = "";
  if (text) box.append(el("span", { class: "grow" }, text), S.chat ? "" : el("button", { class: "icon-btn", title: "A normal chat instead", onclick: () => { plainDraft(); drawDraft(); } }, icon("i-close", "ic sm")));
}
function plainDraft() { delete S.draft.temporary; delete S.draft.assistant; if ("computer" in S.draft) { delete S.draft.computer; S.draft.cwd = S.state?.settings.default_cwd; } }

/** A picture from this device's camera as a data URL, or null. */
function takePicture() {
  return new Promise(done => {
    const video = el("video", { autoplay: "", playsinline: "", muted: "", style: "width:100%;border-radius:10px;background:#000;min-height:180px" });
    let stream, got = null;
    const take = el("button", { class: "btn primary", disabled: true, onclick: () => { const c = el("canvas"); c.width = video.videoWidth; c.height = video.videoHeight; c.getContext("2d").drawImage(video, 0, 0); got = c.toDataURL("image/jpeg", .9); box.close(); } }, "Starting…");
    const box = el("dialog", { class: "ask cam", "aria-label": "Take a picture" }, video, el("div", { class: "ask-b" }, el("button", { class: "btn", onclick: () => box.close() }, "Cancel"), take));
    video.addEventListener("loadeddata", () => { take.disabled = false; take.textContent = "Take it"; });
    box.addEventListener("keydown", e => e.stopPropagation());
    box.addEventListener("close", () => { stream?.getTracks().forEach(t => t.stop()); box.remove(); done(got); });
    document.body.append(box); box.showModal();
    navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 } } }).then(s => { stream = s; if (!box.isConnected) return s.getTracks().forEach(t => t.stop()); video.srcObject = s; },
      e => { box.close(); toast(e.name === "NotFoundError" ? "There is no camera on this device." : "RioFlow can't use the camera. Another app may be using it, or it isn't allowed.", true); });
  });
}

// ------------------------------------------------------------------ dictating
const D = { mic: null, ears: null, pieces: [] };
async function dictate() {
  if (D.mic) return stopDictate();
  if (V.on) return toast("Voice mode is on: just speak.");
  try {
    if (!(await voiceFiles())) return;
    D.mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    D.ears = new AudioContext({ sampleRate: 16000 }); await D.ears.audioWorklet.addModule("js/mic-worklet.js");
    const node = new AudioWorkletNode(D.ears, "rio-mic", { numberOfOutputs: 0 }); D.pieces = [];
    node.port.onmessage = e => { D.pieces.push(e.data); if (D.pieces.length * 512 / 16000 >= 55) stopDictate(); };                    // Whisper hears up to a minute
    D.ears.createMediaStreamSource(D.mic).connect(node);
    const b = $("#moreBtn"); b.classList.add("rec"); b.title = "Stop dictating";
    $("#input").placeholder = "Speak now. Press the red button when you are done…"; D.was = b.onclick; b.onclick = stopDictate;
  } catch (e) { D.mic?.getTracks().forEach(t => t.stop()); D.mic = null; toast(e.name === "NotFoundError" ? "There is no microphone on this device." : e.name === "NotAllowedError" ? "RioFlow can't use the microphone. Allow it first." : e.message, true); }
}
async function stopDictate() {
  if (!D.mic) return;
  const pieces = D.pieces, b = $("#moreBtn"); D.pieces = [];
  D.mic.getTracks().forEach(t => t.stop()); D.ears.close(); D.mic = null;
  b.classList.remove("rec"); b.title = "More"; b.onclick = D.was; $("#input").placeholder = "Writing it down…";
  const pcm = new Int16Array(pieces.length * 512);
  pieces.forEach((p, i) => p.forEach((x, k) => { pcm[i * 512 + k] = Math.max(-1, Math.min(1, x)) * 32767; }));
  try {
    const r = await voiceFetch("hear", pcm.buffer, "application/octet-stream"), j = await r.json();
    if (!r.ok) throw new Error(j.error);
    if (!j.text) toast("I didn't hear any words."); else { input.value = [input.value.trimEnd(), j.text].filter(Boolean).join(" "); autosize(); updateSend(); }
  } catch (e) { toast(e.message, true); } finally { askHint(); if (!touch) input.focus(); }
}
window.rioAsk = () => { closeModal(); goHome(); input.focus(); };       // Ctrl+Alt+Space, from desktop/tray.py

// ------------------------------------------------------------------ Settings > Your data
async function sendFile(path, file) {
  const r = await fetch("/api" + path, { method: "POST", headers: { "X-Rio-Token": TOKEN }, body: file }).catch(() => { throw new Error("RioFlow on the PC didn't answer"); });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function sData(c) {
  const from = (label, path, accept, done) => {
    const file = el("input", { type: "file", accept, hidden: "" }), b = el("button", { class: "btn", onclick: () => file.click() }, label);
    file.onchange = async () => { const f = file.files[0]; file.value = ""; if (!f) return; b.disabled = true; try { toast(done(await sendFile(path, f))); await refreshState(); } catch (e) { toast(e.message, true); } b.disabled = false; };
    return el("div", {}, b, file);
  };
  const save = el("button", { class: "btn primary", onclick: async () => { save.disabled = true; try { toast(`Saved in the PC's Downloads: ${(await api("/backup", { method: "POST" })).name}`); } catch (e) { toast(e.message, true); } save.disabled = false; } }, "Make a backup");
  const use = el("div", { class: "muted" }, "Counting…");
  c.append(field("Chats from ChatGPT or Claude", from("Choose the export file…", "/import", ".zip,.json", r => r.added ? `${count(r.added, "chat", "chats")} from ${r.from.join(" and ")} came in. They are in the Chat list` : "All of these chats are here already"),
    "ChatGPT: Settings > Data controls > Export data. Claude: Settings > Privacy > Export data. You get a zip file by email; choose it here."),
    field("Backup", save, "Your chats, memory, library, study sets, knowledge and settings in one file. API keys, passwords and other people's chats are not in it."),
    field("Bring a backup back", from("Choose a backup…", "/restore", ".zip", r => `${count(r.added, "thing", "things")} came back, ${count(r.chats, "chat", "chats")} among them. What was here stayed as it is`), "It only adds what is missing. Scheduled tasks come back switched off."),
    smallHead("The last 30 days"), use);
  api("/usage").then(u => { use.className = ""; use.textContent = ""; use.append(usageView(u)); }, e => { use.textContent = e.message; });
}
function usageView(u) {
  const n = x => x.toLocaleString(), top = Math.max(1, ...u.days.map(d => d.words)), day = d => new Date(d + "T12:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
  if (!u.total.messages && !u.total.replies) return el("p", { class: "muted" }, "Nothing yet.");
  return el("div", {}, el("div", { class: "u-tiles" }, [["messages", "Your messages"], ["replies", "Replies"], ["words", "Words written"], ["tools", "Tools used"]].map(([k, t]) => el("div", {}, el("b", {}, n(u.total[k])), el("span", {}, t)))),
    el("div", { class: "u-bars", role: "img", "aria-label": `Words written per day, at most ${n(top)}` }, u.days.map(d => el("div", { title: `${day(d.day)}: ${n(d.words)} words, ${count(d.messages, "message", "messages")}` }, el("i", { style: `height:${d.words ? Math.max(3, d.words / top * 100) : 0}%` })))),
    el("div", { class: "u-axis" }, el("span", {}, day(u.days[0].day)), el("span", {}, "words written per day"), el("span", {}, "today")),
    el("div", { class: "u-table" }, u.models.map(m => el("div", {}, el("span", { class: "grow" }, m.name), el("span", {}, `${n(m.replies)} replies`), el("span", {}, `${n(m.words)} words`)))));
}
