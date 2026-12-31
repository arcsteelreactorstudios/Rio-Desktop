"use strict";
/* Opening a chat, sending, and following RioFlow's work live. */

// ------------------------------------------------------------------ views
function goHome() {
  plainDraft();
  leaveAgents();
  if (S.chat && S.state) Object.assign(S.draft, S.state.default_model);          // a new chat starts with the default model
  voiceChat(""); swapDraft(S.chat?.id || "", "");
  stopStream(); S.chat = null; S.running = false; S.queued = []; renderContext(null);
  $("#home").classList.remove("hidden"); $("#chatView").classList.add("hidden");
  $("#homeSlot").append($("#composer"));
  $("#chatTitle").textContent = ""; $("#chatTitle").removeAttribute("contenteditable"); $("#renameBtn").classList.add("hidden"); window.RioPhone?.chat("");
  S.details.outputs = []; S.details.shells = []; S.details.undo = {}; renderPlan([]); renderNext();
  if (narrow.matches) showSide(false);
  renderAll(); renderSidebar(); updateSend(); if (!touch) input.focus();
}

const SHOWN = 120;                                           // messages drawn at first: a long chat has thousands
async function openChat(id, follow = false, last = S.chat?.id === id ? S.shown : SHOWN) {                 // follow: redraw the open chat after another screen changed it
  const tr0 = $("#transcript"); const keep = follow && !trail(tr0).on ? tr0.scrollTop : null;
  stopStream();
  let chat;
  try { chat = await api(`/chats/${id}?last=${last}`, { wait: 20000 }); } catch (e) { return toast(e.message, true); }
  if (!follow) leaveAgents();
  voiceChat(id, chat.run); swapDraft(S.chat?.id || "", id);
  S.chat = chat; drawDraft(); if (S.pane === "skywave") selectTab("skywave"); S.shown = last; S.cards = {}; S.aiBody = null; S.think = null;
  Object.assign(S.details, { outputs: chat.outputs || [], shells: chat.shells || [], undo: chat.undo || {}, more: {} });
  $("#home").classList.add("hidden"); $("#chatView").classList.remove("hidden");
  if (!$("#chatSlot").contains($("#composer"))) $("#chatSlot").append($("#composer"));     // moving it would close the keyboard
  const t = $("#chatTitle"); t.textContent = chat.title; t.setAttribute("contenteditable", "true"); $("#renameBtn").classList.remove("hidden"); window.RioPhone?.chat(id);
  const tr = $("#transcript"); tr.textContent = "";
  const msgs = chat.run.active ? chat.messages.slice(0, chat.run.base) : chat.messages;
  if (chat.earlier) tr.append(el("button", { class: "btn sm earlier", onclick: async () => {
    const below = tr.scrollHeight - tr.scrollTop;
    await openChat(id, true, last * 4); tr.scrollTop = tr.scrollHeight - below;
  } }, `Show earlier messages (${chat.earlier})`));
  renderHistory(msgs);
  renderPlan(chat.todos);
  S.running = chat.run.active; S.queued = chat.queued || [];
  if (chat.run.active) subscribe(0); else if (chat.unanswered) retryBox("RioFlow didn't get to finish this reply.");
  else if (chat.elsewhere) tr.append(el("div", { class: "runtime-note", style: "margin:10px auto" }, "RioFlow is working on this chat on the PC. New steps show up here as they finish."));
  S.saved = null; if (!follow) renderContext(null);
  renderNext();
  refreshContext();
  renderAll(); renderSidebar(); updateSend(); scrollEnd(true);
  if (keep != null) { tr.scrollTop = keep; trail(tr).on = false; }
  if (follow) return;
  if (!touch) input.focus();
  if (narrow.matches) showSide(false);
}
function leaveCleared() {                                     // a helper or worker that is done is cleared away: back to what it worked for
  const c = S.chat;
  if (!c?.helper_of || S.state.chats.some(x => x.id === c.id)) return;
  const plan = c.helper_of.startsWith("plan-") && c.helper_of.slice(5);
  if (!plan) return openChat(c.helper_of);
  goHome(); if (planOf(plan)) planPage(plan);
}
// follow along when the same chat moves on another screen (phone and PC)
setInterval(async () => {
  if (document.hidden || !S.state) return;
  if (!S.chat || S.running) { S.saved = null; return; }
  const id = S.chat.id;
  const v = await api(`/chats/${id}/version`, { wait: 8000 }).catch(() => null);
  if (S.chat?.id !== id || S.running) return;
  if (!v) return leaveCleared();
  const before = S.saved; S.saved = v.saved;
  if (v.active || (before && before !== v.saved)) openChat(id, true);
}, 2500);
$("#chatTitle").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } });
$("#chatTitle").addEventListener("blur", async e => {
  if (!S.chat) return;
  const title = e.target.textContent.trim();
  if (title && title !== S.chat.title) { await api(`/chats/${S.chat.id}`, { method: "PATCH", body: { title } }); S.chat.title = title; refreshState(); }
  else e.target.textContent = S.chat.title;
});

const trails = new WeakMap(), toEnd = box => box.scrollHeight - box.scrollTop - box.clientHeight;
/** Whether a box that grows stays at its newest text. The slightest scroll up ends that, coming back to the end starts it again. */
function trail(box) {
  if (trails.has(box)) return trails.get(box);
  const t = { on: true, top: box.scrollTop, height: box.scrollHeight }; trails.set(box, t);
  let finger = 0;
  box.addEventListener("wheel", e => { if (e.deltaY < 0 && box.scrollHeight > box.clientHeight) t.on = false; }, { passive: true });
  box.addEventListener("touchstart", e => { finger = e.touches[0].clientY; }, { passive: true });
  box.addEventListener("touchmove", e => { if (e.touches[0].clientY > finger + 2 && box.scrollHeight > box.clientHeight) t.on = false; }, { passive: true });
  box.addEventListener("scroll", () => {
    if (movedUp(box, t)) t.on = false;
    else if (box.scrollTop > t.top + 1 && toEnd(box) < 30) t.on = true;
    t.top = box.scrollTop; t.height = box.scrollHeight;
  }, { passive: true });
  return t;
}
const movedUp = (box, t) => box.scrollTop < t.top - 1 && box.scrollHeight >= t.height;       // shorter text moves it up too
function keepEnd(box, force = false) {
  const t = trail(box);
  if (force) t.on = true; else if (movedUp(box, t)) t.on = false;
  if (t.on) { box.scrollTop = box.scrollHeight; t.top = box.scrollTop; t.height = box.scrollHeight; }
  return t.on;
}
const showJump = () => { const tr = $("#transcript"); $("#jump").classList.toggle("hidden", trail(tr).on || toEnd(tr) < 60); $("#jump span").textContent = $(".needs", tr) ? "RioFlow needs you" : "Newest"; };
$("#transcript").addEventListener("scroll", showJump, { passive: true });
$("#jump").onclick = () => scrollEnd(true);
function scrollEnd(force = false) { keepEnd($("#transcript"), force); showJump(); }

// ------------------------------------------------------------------ sending and streaming
async function say(text) {                                    // a button's text as your message; what you are typing stays
  if (!rioReady()) return;
  const id = S.chat.id;
  try {
    const r = await api(`/chats/${id}/send`, { method: "POST", body: { text, attachments: [], voice: V.on } });
    if (S.chat?.id !== id || r.queued) return;
    S.chat.next = null; S.running = true; renderNext(); updateSend(); renderSidebar(); subscribe(0);
  } catch (e) { toast(e.message, true); }
}
/** The new chat, on the computer you choose when there is a choice. False when you closed the question. */
async function startChat() {
  if (S.draft.computer === undefined && !isMember() && places().length > 1 && S.draft.cwd === S.state.settings.default_cwd) {
    const at = await askPlace(); if (at == null) return false;
    setPlace(at);
  }
  const c = await api("/chats", { method: "POST", body: S.draft });
  plainDraft();
  await openChat(c.id);
  return true;
}
async function send(said) {                                  // said: spoken in voice mode; what you are typing stays
  const text = said || input.value.trim();
  if (!text && !S.attachments.length && !(S.queued.length && !S.running)) return;
  if (!said && text === "/compact" && S.chat && !S.attachments.length) { input.value = ""; autosize(); updateSend(); return compactNow(); }
  if (!rioReady()) return;
  const attachments = said ? [] : S.attachments, research = !said && !!S.research;
  if (research) setResearch(false);
  if (!said) { input.value = ""; S.attachments = []; renderAttachments(); autosize(); updateSend(); }
  try {
    if (!S.chat && !await startChat()) { if (!said && !input.value) { input.value = text; S.attachments = attachments; renderAttachments(); autosize(); updateSend(); } return; }
    const id = S.chat.id;
    const r = await api(`/chats/${id}/send`, { method: "POST", body: { text, attachments, voice: V.on, research } });
    if (S.chat?.id !== id || r.queued) return;             // it shows up through the event stream
    S.running = true; updateSend(); renderSidebar();
    subscribe(0);
  } catch (e) {
    if (research) $("#researchBtn").click();
    if (!input.value && !S.attachments.length) { input.value = text; S.attachments = attachments; renderAttachments(); autosize(); updateSend(); }     // nothing is lost
    toast(e.message, true);
  }
}
function rioReady() {
  const state = S.state?.runtime.state;
  if (S.state && !target().model) { if (isMember()) toast("There is no model on the PC yet", true); else chooseModel(); return false; }
  const coming = getting(target());
  if (coming) { toast(`${coming.id} isn't ready yet. ${mineText(coming)}`, true); return false; }
  if (!inRio(target().provider) || !rioHolds(target()) || state === "ready" || state === "idle") return true;     // idle: the message loads it
  if (state === "error") { api("/runtime/retry", { method: "POST" }).then(refreshState); toast(`Restarting ${modelName()}. Try again in a moment.`); }
  else toast(modelName() + " is still getting ready. Try again in a moment.", true);
  return false;
}
function retryBox(message) {
  $$("#transcript .error-box").forEach(b => b.remove());
  $("#transcript").append(el("div", { class: "error-box" }, message, " ", el("button", { class: "btn sm", onclick: retryRun }, "Try again")));
  scrollEnd(true);
}
async function retryRun() {
  if (!rioReady()) return;
  try {
    await api(`/chats/${S.chat.id}/retry`, { method: "POST" });
    $$("#transcript .error-box").forEach(b => b.remove());
    S.running = true; updateSend(); renderSidebar(); subscribe(0);
  } catch (e) { toast(e.message, true); }
}
async function stopRun() { if (S.chat) await api(`/chats/${S.chat.id}/stop`, { method: "POST" }).catch(() => { }); }
function stopStream() { S.stream?.abort(); S.stream = null; }

async function subscribe(after) {
  stopStream();
  const ctl = new AbortController(); S.stream = ctl;
  const chatId = S.chat.id;
  let seq = after, quiet = 0;
  if (!after) V.pos = 0;
  try {
    const r = await fetch(`/api/chats/${chatId}/events?after=${after}`, { headers: { "X-Rio-Token": TOKEN }, signal: ctl.signal });
    const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
    for (;;) {
      // the PC says something at least every 15 seconds: longer silence is a dead line
      const { value, done } = await Promise.race([reader.read(), new Promise((_, no) => { quiet = setTimeout(no, 40000, new Error("silent")); })]).finally(() => clearTimeout(quiet));
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let k;
      while ((k = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, k); buf = buf.slice(k + 2);
        if (!chunk.startsWith("data: ")) continue;
        const ev = JSON.parse(chunk.slice(6));
        seq = ev.seq + 1;
        if (S.chat?.id !== chatId) return;
        handle(ev);
      }
    }
    if (S.stream === ctl && S.running && S.chat?.id === chatId) openChat(chatId, true);      // it ended while we were away
  } catch (e) {
    if (ctl.signal.aborted) return;
    setTimeout(() => S.chat?.id === chatId && S.running && subscribe(seq), 1500);   // reconnect where we left off
  }
}

let raf = 0;
function flushText() {
  raf = 0;
  if (!S.aiText.el) return;
  S.aiText.live.draw();
  scrollEnd();
}
let detailsTimer = 0;
function detailsSoon() {                                     // many steps can finish at once: ask once
  if (S.pane !== "env" || detailsTimer) return;
  detailsTimer = setTimeout(async () => { detailsTimer = 0; await refreshDetails(); renderDetails(); }, 500);
}
const ANSWERS = ["thinking", "token", "drafting", "tool_call", "error", "done", "notice"];
function handle(ev) {
  voiceEvent(ev);
  if (ANSWERS.includes(ev.type)) $$(".server-wait").forEach(b => b.remove());
  switch (ev.type) {
    case "queued": if (!S.queued.some(q => q.id === ev.id)) S.queued.push({ id: ev.id, text: ev.text, images: ev.images }); updateSend(); break;
    case "unqueued": dequeue(ev.id); break;
    case "user": if (S.chat) S.chat.next = null; renderNext(); endBlock(); dequeue(ev.id); userBubble(ev.text, ev.images, ev.ts); S.aiBody = aiBlock();
      if (ev.title && S.chat && S.chat.title === "New chat") { S.chat.title = ev.title; $("#chatTitle").textContent = ev.title; refreshState(); }
      scrollEnd(true); break;
    case "assistant_start":
      S.aiBody = S.aiBody || aiBlock();
      S.aiText = { el: null }; S.fresh = [];
      $$(".server-wait").forEach(b => b.remove()); $(".thinking", S.aiBody)?.remove();
      S.aiBody.append(el("div", { class: "thinking" }, el("i"), el("i"), el("i"))); scrollEnd(); break;
    case "server":                                           // the model's server starts, or died and starts again
      S.aiBody = S.aiBody || aiBlock();
      if (ev.again) { finishText(); S.fresh.forEach(n => n.remove()); S.fresh = []; $$(".drafting", S.aiBody).forEach(d => d.remove()); }      // this reply starts over
      $$(".server-wait").forEach(b => b.remove()); $(".thinking", S.aiBody)?.remove();
      S.aiBody.append(el("div", { class: "server-wait" }, el("span", { class: "spin" }), ev.text)); refreshState(); scrollEnd(); break;
    case "drafting": {
      $(".thinking", S.aiBody)?.remove(); finishText();
      let d = $(".drafting", S.aiBody);
      if (!d) { d = el("div", { class: "steps live drafting" }, el("div", { class: "steps-head" }, el("span", { class: "spin" }), el("span", { class: "st-text" }))); S.aiBody.append(d); }
      $(".st-text", d).textContent = nowDoing({ name: ev.name, args: { file_path: ev.file_path }, state: "running" }) + "…";
      scrollEnd(); break;
    }
    case "thinking":
      $(".thinking", S.aiBody)?.remove();
      if (!S.think) { S.think = thinkBlock(); S.think.open = true; S.think.classList.add("live"); $("summary", S.think).textContent = "Thinking…"; S.aiBody.append(S.think); S.fresh.push(S.think); }
      { const t = $(".think-text", S.think); trail(t); t.append(ev.text); keepEnd(t); }
      scrollEnd(); break;
    case "token":
      finishThink();
      $(".thinking", S.aiBody)?.remove(); $(".drafting", S.aiBody)?.remove();
      if (!S.aiText.el) { S.aiText.el = el("div", { class: "md cursor" }); S.aiText.live = new LiveText(S.aiText.el); S.aiBody.append(S.aiText.el); S.fresh.push(S.aiText.el); }
      S.aiText.live.text += ev.text;
      if (!raf) raf = requestAnimationFrame(flushText); break;
    case "tool_call":
      $(".thinking", S.aiBody)?.remove(); $(".drafting", S.aiBody)?.remove(); finishText();
      toolCard(ev.id, ev.name, ev.args, ev.who); scrollEnd(); break;
    case "tool_result":
      toolResult(ev.id, ev.result, ev.is_error); scrollEnd();
      if (["Write", "Edit", "Bash", "PowerShell"].includes(ev.name)) detailsSoon();
      break;
    case "peer":
      endBlock(); peerBubble(ev.from, ev.text); S.aiBody = aiBlock(); scrollEnd(); break;
    case "compacting": endBlock(); S.aiBody = null; $("#transcript").append(el("div", { class: "notice compacting" }, el("span", { class: "spin" }), "Compacting this chat…")); scrollEnd(); break;
    case "compacted": $$(".compacting").forEach(b => b.remove()); compactMark(ev); scrollEnd(); break;
    case "context": renderContext(ev); break;
    case "approval": approvalCard(ev); break;
    case "question": questionCard(ev); break;
    case "next": if (S.chat) S.chat.next = ev.next; break;                  // shown when the reply is finished
    case "folder": S.chat.cwd = ev.cwd; renderAll(); refreshState(); break;
    case "approval_resolved": approvalResolved(ev); break;
    case "todos": if (S.chat) S.chat.todos = ev.todos; renderPlan(ev.todos); break;
    case "pane":
      offerPane(ev.pane); break;
    case "injection":
      (S.aiBody || lastAiBody()).append(el("div", { class: "inject" }, icon("i-shield", "ic sm"),
        el("span", {}, el("b", {}, "Possible prompt injection "), `in ${labelOf(ev.source)}: ${ev.hits[0].why}. `,
          el("q", {}, ev.hits[0].quote), " RioFlow was told not to follow it, and its next actions need your approval.")));
      scrollEnd(); break;
    case "skywave": refreshState(); if (ev.on) offerPane("skywave"); break;
    case "subagent": (S.aiBody || lastAiBody()).append(el("div", { class: "sub" }, icon("rio-logo", "ic sm"), `Sub-agent “${ev.label}” ${ev.state === "start" ? "started" : "finished"}`)); break;
    case "notice": $$(".compacting").forEach(b => b.remove()); $("#transcript").append(el("div", { class: "notice" }, ev.text)); break;
    case "error": $$(".compacting").forEach(b => b.remove()); if (S.aiBody) $(".thinking", S.aiBody)?.remove(); finishThink(); $$(".drafting").forEach(d => d.remove()); retryBox(ev.message); break;
    case "done":
      if (S.aiBody) $(".thinking", S.aiBody)?.remove(); finishText();
      if (ev.files?.length) { (S.aiBody || lastAiBody()).append(fileCards(ev.files)); scrollEnd(); }
      Object.values(S.cards).filter(c => c.state === "running" || c.state === "wait").forEach(c => setState(c, "err"));
      $$("#transcript .approval").forEach(b => b.remove());
      S.running = false; S.aiBody = null; updateSend(); renderNext(); stopStream();
      refreshState().then(leaveCleared); break;
  }
}
function endBlock() {                                       // a message lands in the middle of RioFlow's work
  if (!S.aiBody) return;
  $(".thinking", S.aiBody)?.remove(); finishText();
  if (!S.aiBody.children.length) S.aiBody.closest(".msg-ai").remove();
}
function finishText() {
  finishThink();
  if (S.aiText?.el) { if (raf) { cancelAnimationFrame(raf); raf = 0; } S.aiText.el.innerHTML = md(S.aiText.live.text); S.aiText.el.classList.remove("cursor"); }
  S.aiText = { el: null };
}
