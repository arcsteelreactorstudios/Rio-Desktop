"use strict";
/* What every other part uses: the API, small DOM helpers, the app's state, popups and menus. */

// ------------------------------------------------------------------ plumbing
const TOKEN = new URLSearchParams(location.hash.slice(1)).get("t") || sessionStorage.getItem("rio_t") || localStorage.getItem("rio_key") || "";    // rio_key: a computer that signed in with a code
const START_CHAT = new URLSearchParams(location.hash.slice(1)).get("c");       // the phone app: the chat it last had open
sessionStorage.setItem("rio_t", TOKEN);
if (location.hash) history.replaceState(null, "", location.pathname);

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "html") n.innerHTML = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) n.append(kid.nodeType ? kid : String(kid));
  return n;
};
const icon = (id, cls = "ic") => { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); s.setAttribute("class", cls); s.innerHTML = `<use href="#${id}"/>`; return s; };
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const base = p => (p || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;

/** wait: how long to wait for the PC. Without an end, a phone that changed networks would wait for ever on a dead line. */
async function api(path, { method = "GET", body, wait = method === "GET" ? 60000 : 0 } = {}) {
  const r = await fetch("/api" + path, {
    method, headers: { "X-Rio-Token": TOKEN, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body), signal: wait ? AbortSignal.timeout(wait) : undefined,
  }).catch(() => { throw new Error("RioFlow on the PC didn't answer"); });
  const j = await r.json().catch(() => ({}));
  if (r.status === 401 && localStorage.getItem("rio_key")) {                  // the user removed this computer
    localStorage.removeItem("rio_key"); sessionStorage.removeItem("rio_t"); location.reload();
  }
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (bad ? " bad" : "");
  clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add("hidden"), bad ? 6000 : 2600);
}

// ------------------------------------------------------------------ state
const S = {
  state: null,                       // /api/state
  chat: null,                        // the open chat (null on the home screen)
  draft: { provider: "", model: "", cwd: "", effort: "" },
  attachments: [],
  picks: {},                         // question form -> what you chose so far (a redraw keeps it)
  drafts: {},                        // chat id ("" is the home screen) -> what you typed there and didn't send
  queued: [],                        // your messages RioFlow hasn't read yet
  running: false,
  stream: null,                      // AbortController of the event stream
  fresh: [],                         // what the reply being written has drawn so far
  shown: 0,                          // how many of the chat's messages were asked for
  cards: {},                         // tool call id -> card element
  aiBody: null, aiText: null,        // the assistant bubble being streamed
  pane: null, tab: "env",
  mode: null,                        // "chat" or "code"; starts as the mode open when the app last closed
};
const MODE_TEXT = {
  chat: { greet: "What's on your mind", input: "Chat with RioFlow…", hint: "Chat mode: ask, explore and look things up. When you want something built, RioFlow will offer to switch to Code." },
  code: { greet: "What are we building", input: "Give RioFlow a job: build, fix, run, test…", hint: "Code mode: RioFlow writes, runs and tests code in your work folder, asking before it changes anything." },
};
const target = () => S.chat || S.draft;

// ------------------------------------------------------------------ menus and modals
function showMenu(anchor, items, below = false) {
  const m = $("#menu"); m.textContent = "";
  for (const it of items) {
    if ("head" in it) { if (it.head) m.append(el("div", { class: "mh" }, it.head)); continue; }
    m.append(el("button", { class: "mi" + (it.sel ? " sel" : ""), onclick: () => { hideMenu(); it.act(); } },
      it.label, it.sub ? el("span", { class: "sub-t" }, it.sub) : null));
  }
  m.classList.remove("hidden");
  const r = anchor.getBoundingClientRect(); const h = m.offsetHeight;
  m.style.left = Math.min(r.left, innerWidth - m.offsetWidth - 8) + "px";
  m.style.top = Math.max(8, !below && r.top - h - 6 > 8 ? r.top - h - 6 : Math.min(r.bottom + 6, innerHeight - h - 8)) + "px";   // always on screen
}
function hideMenu() { $("#menu").classList.add("hidden"); }
document.addEventListener("mousedown", e => { if (!e.target.closest("#menu")) hideMenu(); });
document.addEventListener("keydown", e => { if (e.key === "Escape") { hideMenu(); closeModal(); } });
function modal(card, small = false) { const c = $("#modalCard"); c.className = "modal-card" + (small ? " small" : ""); c.textContent = ""; c.append(...card); $("#modal").classList.remove("hidden"); }
/** RioFlow's own popup. Resolves to the typed text when `value` is given, otherwise true; null when cancelled. */
function ask({ title, text = "", value, hint = "", ok = "OK", danger = false, secret = false }) {
  return new Promise(done => {
    const typing = value !== undefined;
    const field = typing && el("input", { class: "ask-in", type: secret ? "password" : "text", placeholder: hint, autocomplete: "off", spellcheck: "false", "aria-label": title });
    const cancel = el("button", { class: "btn", type: "button", onclick: () => box.close() }, "Cancel");
    const yes = el("button", { class: "btn " + (danger ? "danger" : "primary"), type: "submit" }, ok);
    const form = el("form", { onsubmit: e => { e.preventDefault(); box.close("ok"); } });
    form.append(...[el("div", { class: "ask-t" }, title), text && el("div", { class: "ask-x" }, text), field, el("div", { class: "ask-b" }, cancel, yes)].filter(Boolean));
    const box = el("dialog", { class: "ask", "aria-label": title }, form);
    box.addEventListener("keydown", e => e.stopPropagation());                 // Escape closes only this, not what is under it
    box.addEventListener("mousedown", e => { if (e.target === box) box.close(); });
    box.addEventListener("close", () => { box.remove(); done(box.returnValue !== "ok" ? null : typing ? field.value : true); });
    document.body.append(box); box.showModal();
    if (typing) { field.value = value; field.focus(); field.select(); } else (danger ? cancel : yes).focus();
  });
}
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); }
  catch {                                                    // the phone app and unfocused windows can refuse it
    const t = el("textarea", { style: "position:fixed;opacity:0" }); t.value = text; document.body.append(t); t.select();
    document.execCommand("copy"); t.remove();
  }
}
function closeModal() { $("#modal").classList.add("hidden"); }
$("#modal").addEventListener("mousedown", e => { if (e.target.id === "modal") closeModal(); });
