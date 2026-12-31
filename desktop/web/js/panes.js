"use strict";
/* The side panel: details, RioFlow's browser, Sky Wave. */

// ------------------------------------------------------------------ right pane
function openPane(tab) {
  S.pane = tab || S.tab;
  S.paneOff = false;
  $("#pane").classList.remove("hidden"); $("#togglePane").classList.add("on");
  $("#togglePane .badge")?.remove(); $("#phoneMenu .badge")?.remove();
  selectTab(S.pane);
}
/** RioFlow started using the browser or Sky Wave: show it, but never over the chat on a phone, and not again after you closed it. */
function offerPane(tab) {
  if (S.pane === tab) return;
  if (!narrow.matches && !S.paneOff && (!S.pane || S.pane === "env")) return openPane(tab);
  for (const at of [$(`.tab[data-tab="${tab}"]`), S.pane ? null : $("#togglePane"), S.pane ? null : $("#phoneMenu")]) if (at && !$(".badge", at)) at.append(el("span", { class: "badge" }));
}
function closePane() {
  S.pane = null; $("#pane").classList.add("hidden"); $("#togglePane").classList.remove("on");
  $("#browserImg").removeAttribute("src"); $("#skyImg").removeAttribute("src");
}
function selectTab(tab) {
  S.tab = S.pane = tab; $("#pane").classList.toggle("narrow", tab === "env" && !$("#pane").classList.contains("wide"));
  $$(".tab").forEach(t => { t.classList.toggle("active", t.dataset.tab === tab); if (t.dataset.tab === tab) $(".badge", t)?.remove(); });
  $$(".pane-body").forEach(b => b.classList.toggle("hidden", b.dataset.body !== tab));
  // only stream what is on screen
  if (tab === "browser") { if (!$("#browserImg").src) $("#browserImg").src = `/api/browser/stream?t=${encodeURIComponent(TOKEN)}`; } else $("#browserImg").removeAttribute("src");
  if (tab === "skywave") { const at = `/api/skywave/stream?chat=${S.chat?.id || ""}&t=${encodeURIComponent(TOKEN)}`; if ($("#skyImg").getAttribute("src") !== at) $("#skyImg").src = at; } else $("#skyImg").removeAttribute("src");
  if (tab === "browser") fitPage();
  if (tab === "env") refreshDetails().then(renderDetails);
}
$$(".tab").forEach(t => (t.onclick = () => selectTab(t.dataset.tab)));
const hidePane = () => { S.paneOff = true; closePane(); };                    // you closed it, so RioFlow leaves it closed
$("#togglePane").onclick = () => (S.pane ? hidePane() : openPane(S.tab));
$("#closePane").onclick = hidePane;
$("#widePane").onclick = () => {
  const on = $("#pane").classList.toggle("wide"); $("#widePane").classList.toggle("on", on); $("#pane").classList.toggle("narrow", S.tab === "env" && !on);
  $("#widePane").title = on ? "Make smaller" : "Make bigger";
};

// ------------------------------------------------------------------ the browser: a live picture of the page, used like any browser
const bImg = $("#browserImg"), bScreen = $("#browserScreen"), addr = $("#addr");
let page = {}, tabsDrawn = "", inputQueue = Promise.resolve();
bImg.addEventListener("load", () => $("#browserEmpty").classList.add("hidden"));
function showPage(info) {
  page = info;
  bImg.style.aspectRatio = `${info.view.width} / ${info.view.height}`;       // a live picture keeps its first shape by itself
  if (document.activeElement !== addr) addr.value = info.url || "";
  $('[data-nav="back"]').disabled = !info.back; $('[data-nav="forward"]').disabled = !info.forward;
  const load = $("#addrForm [data-nav=reload], #addrForm [data-nav=stop]"), kind = info.loading ? "stop" : "reload";
  if (load.dataset.nav !== kind) { load.dataset.nav = kind; load.title = info.loading ? "Stop loading" : "Reload (Ctrl+R)"; $("use", load).setAttribute("href", info.loading ? "#i-close" : "#i-reload"); }
  const now = JSON.stringify(info.tabs || []); if (now === tabsDrawn) return; tabsDrawn = now;
  $("#bTabs").replaceChildren(...(info.tabs || []).map((t, i) => el("div", { class: "b-tab" + (t.on ? " on" : "") },
    el("button", { role: "tab", "aria-selected": String(t.on), title: t.title, onclick: () => bInput({ type: "tab", index: i }), onauxclick: e => e.button === 1 && bInput({ type: "closetab", index: i }) }, t.title),
    el("button", { title: "Close tab", onclick: () => bInput({ type: "closetab", index: i }) }, icon("i-close", "ic sm")))),
    el("button", { class: "icon-btn", title: "New tab (Ctrl+T)", onclick: newTab }, icon("i-plus")));
}
/** In order. `ev` can be a function, so that moves and scrolling that pile up are sent as one. */
function bInput(ev) {
  const sent = inputQueue.then(() => { const body = typeof ev === "function" ? ev() : ev; return body ? api("/browser/input", { method: "POST", body }) : null; })
    .then(info => { if (info) showPage(info); return info; });
  inputQueue = sent.catch(e => toast(e.message, true));
  return inputQueue;
}
const newTab = () => { bInput({ type: "newtab" }); addr.value = ""; addr.focus(); };
const tabAt = () => Math.max(0, (page.tabs || []).findIndex(t => t.on));
const pagePoint = e => { const r = bImg.getBoundingClientRect(); return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height }; };

/** The page is as big as the pane, so sites lay themselves out for it. A small pane shows a desktop page scaled down.
    The PC and the phone share the page: it fits the one you used last. */
let fitT = 0;
function fitPage() {
  clearTimeout(fitT);
  fitT = setTimeout(() => {
    const w = bScreen.clientWidth, h = bScreen.clientHeight;
    if (S.pane !== "browser" || !page.running || w < 100 || h < 100) return;
    const width = Math.min(2560, Math.max(w, narrow.matches ? 480 : 1024)), height = Math.min(1600, Math.round(h * width / w));
    if (width !== page.view.width || height !== page.view.height) bInput({ type: "size", width, height });
  }, 200);
}
new ResizeObserver(fitPage).observe(bScreen);

// mouse
let moveTo = null, wheel = null, held = null;
function bMove(e) { const first = !moveTo; moveTo = pagePoint(e); if (first) setTimeout(() => bInput(() => { const m = moveTo; moveTo = null; return m && { type: "move", ...m }; }), 60); }
function bWheel(dx, dy, at) { const first = !wheel; wheel = { dx: (wheel?.dx || 0) + dx, dy: (wheel?.dy || 0) + dy, ...at }; if (first) setTimeout(() => bInput(() => { const w = wheel; wheel = null; return { type: "wheel", ...w }; }), 60); }
const BUTTONS = ["left", "middle", "right"];
async function pressPage(e, at, button, count) {
  const r = await bInput({ type: "down", ...at, button, count, touch: e.pointerType !== "mouse" });
  if (e.pointerType !== "mouse") r?.typing ? openKeys(e) : bKeys.blur();
  if (!r?.options) return true;
  showMenu(spotMenu(e), r.options.filter(o => !o.off).map(o => ({ label: o.label || " ", sel: o.on, act: () => bInput({ type: "pick", index: o.i }) })), true);
  return false;
}
const spotMenu = e => ({ getBoundingClientRect: () => ({ left: e.clientX, top: e.clientY, bottom: e.clientY }) });
bImg.addEventListener("mousedown", e => e.preventDefault());               // the picture itself isn't dragged or selected
bScreen.addEventListener("contextmenu", e => e.preventDefault());
let clicks = { n: 0 };
bImg.addEventListener("pointerdown", e => {
  if (e.pointerType !== "mouse") { fitPage(); return touchStart(e); }
  bScreen.focus({ preventScroll: true }); fitPage();
  if (e.button > 2) return bInput({ type: e.button === 3 ? "back" : "forward" });
  if (e.button === 2) return pageMenu(e);
  bImg.setPointerCapture(e.pointerId);
  const again = e.timeStamp - clicks.t < 450 && Math.hypot(e.clientX - clicks.x, e.clientY - clicks.y) < 5 && clicks.b === e.button;
  clicks = { n: again ? clicks.n % 3 + 1 : 1, t: e.timeStamp, x: e.clientX, y: e.clientY, b: e.button };
  held = { button: BUTTONS[e.button], count: clicks.n, went: pressPage(e, pagePoint(e), BUTTONS[e.button], clicks.n) };
});
bImg.addEventListener("pointermove", e => { if (e.pointerType === "mouse") bMove(e); else touchMove(e); });
bImg.addEventListener("pointerup", async e => {
  if (e.pointerType !== "mouse") return touchEnd(e);
  const h = held, at = pagePoint(e); held = null;
  if (h && await h.went) bInput({ type: "up", ...at, button: h.button, count: h.count });
});
bImg.addEventListener("pointercancel", () => { clearTimeout(finger?.hold); finger = null; if (held) { bInput({ type: "up", button: held.button, count: held.count }); held = null; } });
bScreen.addEventListener("wheel", e => { if (!bImg.src) return; e.preventDefault(); const k = e.deltaMode ? 40 : 1; bWheel(e.deltaX * k, e.deltaY * k, pagePoint(e)); }, { passive: false });

// touch: tap to click, move to scroll, hold for the menu
let finger = null;
function touchStart(e) { bImg.setPointerCapture(e.pointerId); if (finger) clearTimeout(finger.hold); finger = { x: e.clientX, y: e.clientY, at: pagePoint(e), hold: setTimeout(() => { finger = null; navigator.vibrate?.(20); pageMenu(e); }, 550) }; }
function touchMove(e) {
  if (!finger) return;
  if (!finger.moved && Math.hypot(e.clientX - finger.x, e.clientY - finger.y) < 9) return;
  clearTimeout(finger.hold); finger.moved = true;
  const k = 1.4 * page.view.width / bImg.clientWidth;
  bWheel((finger.x - e.clientX) * k, (finger.y - e.clientY) * k, finger.at); finger.x = e.clientX; finger.y = e.clientY;
}
async function touchEnd(e) {
  const t = finger; finger = null; if (!t) return;
  clearTimeout(t.hold); if (t.moved) return;
  if (await pressPage(e, t.at, "left", 1)) bInput({ type: "up", ...t.at });
}

// right-click menu
async function pageMenu(e) {
  const r = await bInput({ type: "menu", ...pagePoint(e) });
  if (!r || r.own) return;                                    // the site showed its own menu
  const web = u => /^https?:/.test(u || ""), copy = (label, text) => ({ label, act: () => copyText(text).then(() => toast("Copied")) });
  showMenu(spotMenu(e), [
    web(r.link) && { label: "Open link in new tab", act: () => bInput({ type: "newtab", url: r.link }) },
    r.link && copy("Copy link", r.link),
    web(r.image) && { label: "Open image in new tab", act: () => bInput({ type: "newtab", url: r.image }) },
    web(r.image) && copy("Copy image address", r.image),
    r.selected && copy("Copy", r.selected),
    r.editable && { label: "Paste", act: pasteIn },
    { label: "Select all", act: () => bInput({ type: "key", key: "Control+a" }) },
    r.back && { label: "Back", act: () => bInput({ type: "back" }) },
    r.forward && { label: "Forward", act: () => bInput({ type: "forward" }) },
    { label: "Reload", act: () => bInput({ type: "reload" }) },
    web(r.url) && copy("Copy page address", r.url),
    web(r.url) && { label: "Open in your own browser", act: openOutside }].filter(Boolean), true);
}
async function pasteIn() {
  try { const t = await navigator.clipboard.readText(); if (t) bInput({ type: "text", text: t }); }
  catch { toast(S.state.on_phone ? "Paste into the box below the page, then press Type" : "Press Ctrl+V to paste"); }
  bScreen.focus({ preventScroll: true });
}
function openOutside() {
  if (!/^https?:/.test(page.url || "")) return toast("There is no page to open yet.");
  if (S.state.on_phone && !window.RioPhone) window.open(page.url, "_blank", "noopener");
  else if (S.state.on_phone) location.href = page.url;         // the phone app hands other sites to the phone's browser
  else api("/browser/outside", { method: "POST", body: { url: page.url } }).catch(e => toast(e.message, true));
}
$("#bOutside").onclick = openOutside;

// the phone's own keyboard: a hidden field takes what you type, and the difference goes to the page
const bKeys = $("#bKeys"), KEYS_START = "\u200b\u200b";         // something to delete, so that Backspace is noticed
let typed = KEYS_START;
function openKeys(e) {
  const r = bScreen.getBoundingClientRect();
  bKeys.style.left = Math.max(0, Math.min(r.width - 40, e.clientX - r.left)) + "px"; bKeys.style.top = "0px";
  bKeys.value = typed = KEYS_START; bKeys.focus({ preventScroll: true }); bKeys.setSelectionRange(typed.length, typed.length); window.RioPhone?.keyboard?.();
}
bKeys.addEventListener("input", e => {
  const now = bKeys.value; let same = 0;
  while (same < typed.length && same < now.length && typed[same] === now[same]) same++;
  for (let i = typed.length - same; i > 0; i--) bInput({ type: "key", key: "Backspace" });
  const more = now.slice(same).replace(/\u200b/g, ""); if (more) bInput({ type: "text", text: more });
  typed = now;
  if (!e.isComposing && !now.startsWith(KEYS_START)) { bKeys.value = typed = KEYS_START; bKeys.setSelectionRange(2, 2); }
});
bKeys.addEventListener("keydown", e => {
  if (e.isComposing || e.key === "Unidentified" || e.key === "Process") return;
  if (e.key === "Enter" || e.key === "Tab" || e.key.startsWith("Arrow")) { e.preventDefault(); e.stopPropagation(); bKeys.value = typed = KEYS_START; bInput({ type: "key", key: e.key }); }
});

// keyboard
bScreen.addEventListener("paste", e => { if (e.target === bKeys) return; const t = e.clipboardData.getData("text/plain"); e.preventDefault(); if (t) bInput({ type: "text", text: t }); });
const SHORTCUTS = { "ctrl+l": () => { addr.focus(); addr.select(); }, "ctrl+t": newTab, "ctrl+w": () => bInput({ type: "closetab", index: tabAt() }), "ctrl+r": () => bInput({ type: "reload" }), f5: () => bInput({ type: "reload" }),
  "alt+arrowleft": () => bInput({ type: "back" }), "alt+arrowright": () => bInput({ type: "forward" }) };
bScreen.addEventListener("keydown", async e => {
  if (e.isComposing || e.target === bKeys) return;
  const key = e.key.toLowerCase(), short = SHORTCUTS[(e.ctrlKey ? "ctrl+" : "") + (e.altKey ? "alt+" : "") + key];
  if (e.ctrlKey && key === "v") return;                        // the paste event brings the text
  e.preventDefault();
  if (key !== "escape") e.stopPropagation();                   // RioFlow's own shortcuts don't apply while you use the page
  if (short) return short();
  const altGr = e.getModifierState("AltGraph"), mods = altGr ? [] : [e.ctrlKey && "Control", e.altKey && "Alt", e.metaKey && "Meta"].filter(Boolean);
  if (mods[0] === "Control" && (key === "c" || key === "x")) {
    const r = await bInput({ type: "selected" }); if (r?.selected) copyText(r.selected).then(() => bScreen.focus({ preventScroll: true }));
    if (key === "c") return;
  }
  if (e.key.length === 1 && !mods.length) bInput({ type: "text", text: e.key });
  else if (!["Control", "Shift", "Alt", "Meta", "AltGraph", "Dead", "Process", "Unidentified"].includes(e.key)) bInput({ type: "key", key: [...mods, e.shiftKey && "Shift", e.key.length === 1 ? key : e.key].filter(Boolean).join("+") });
});
$("#bType").onsubmit = e => { e.preventDefault(); const t = $("#bText").value; $("#bText").value = ""; if (t) bInput({ type: "text", text: t }); };
$("#bEnter").onclick = () => { $("#bType").requestSubmit(); bInput({ type: "key", key: "Enter" }); };
$("#addrForm").onsubmit = e => { e.preventDefault(); const u = addr.value.trim(); if (u) { addr.blur(); addr.value = u; bInput({ type: "navigate", url: u }).then(fitPage); } };
$$("[data-nav]").forEach(b => (b.onclick = () => bInput({ type: b.dataset.nav })));
setInterval(async () => {
  if (S.pane !== "browser" || document.hidden) return;
  try { const was = page.running; showPage(await api("/browser/info")); if (page.running && !was) fitPage(); } catch { }
}, 1000);

// ------------------------------------------------------------------ Sky Wave state
function renderSkyState() {
  const sw = S.state.skywave; const on = !!sw.chat;
  $("#skybar").classList.toggle("hidden", !on);
  $("#skyState").textContent = on ? (S.chat && sw.chat === S.chat.id ? "On for this chat" : "On in another chat") : "Off";
  $("#skyState").classList.toggle("on", on);
  $("#skyWhere").textContent = placeName(S.state.chats.find(c => c.id === sw.chat)?.computer);
  $("#remoteBy").textContent = S.state.remote || "";
  $("#remotebar").classList.toggle("hidden", !S.state.remote || S.state.on_phone);
}
$("#remoteStop").onclick = async () => { await api("/remote/stop", { method: "POST" }); refreshState(); toast("Nothing else controls this PC any more"); };
$("#skyStop").onclick = async () => { await api("/skywave/stop", { method: "POST" }); refreshState(); toast("Sky Wave is off"); };

// ------------------------------------------------------------------ details panel
S.details = { outputs: [], shells: [], undo: {}, more: {} };
async function refreshDetails() {
  if (!S.chat) { S.details.outputs = []; S.details.shells = []; return; }
  try {
    const d = await api(`/chats/${S.chat.id}/details`);
    Object.assign(S.details, d); S.chat.effort = d.effort;
    if (!S.running) renderPlan(d.todos);
  } catch { }
}
const dRow = (ic, label, value, onclick, extra) => el(onclick ? "button" : "div", { class: "d-row", onclick, title: typeof value === "string" ? value : null },
  icon(ic), el("span", { class: "d-l" }, label), value != null ? el("span", { class: "d-v" + (/[\\/]/.test(value) ? " path" : "") }, value) : null, extra || null);
function dSection(title, rows, action) {
  return el("section", { class: "d-sec" }, el("div", { class: "d-h" }, el("span", {}, title), action || null), ...rows);
}
function moreList(key, items, n = 4) {
  if (items.length <= n) return items;
  const open = S.details.more[key];
  return [...(open ? items : items.slice(0, n)), el("button", { class: "d-more", onclick: () => { S.details.more[key] = !open; renderDetails(); } }, open ? "Show less" : "Show more")];
}
const extIcon = p => (/\.(png|jpe?g|gif|svg|webp|ico)$/i.test(p) ? "i-note" : /\.(html?|url)$/i.test(p) ? "i-globe" : "i-code");
const samePath = p => p.replaceAll("/", "\\").toLowerCase();
const undoable = p => Object.keys(S.details.undo || {}).some(k => samePath(k) === samePath(p));
async function undoFile(p) {
  const f = base(p);
  if (!await ask({ title: `Undo the last change to ${f}?`, text: "The file goes back to how it was before RioFlow last changed it. A file RioFlow made is removed.", ok: "Undo" })) return;
  try {
    let r = await api(`/chats/${S.chat.id}/undo`, { method: "POST", body: { path: p } });
    if (r.changed) {
      if (!await ask({ title: `${f} was changed since`, text: "Something else changed this file after RioFlow did. Going back also loses those changes.", ok: "Go back anyway", danger: true })) return;
      r = await api(`/chats/${S.chat.id}/undo`, { method: "POST", body: { path: p, anyway: true } });
    }
    toast(r.deleted ? `${f} was removed again` : `${f} is back to how it was`);
    await refreshDetails(); renderDetails();
  } catch (e) { toast(e.message, true); }
}
async function notesModal(cwd) {
  let n; try { n = await api(`/notes?cwd=${encodeURIComponent(cwd)}`); } catch (e) { return toast(e.message, true); }
  const text = el("textarea", { style: "min-height:240px", placeholder: "What this project is, how to run and test it, what to leave alone…" }, n.text);
  modal([el("div", { class: "m-head" }, "Project notes", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))),
    el("div", { class: "m-content" }, field(`For every chat in ${base(cwd)}`, text, `Saved as ${n.file} in that folder.`)),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: closeModal }, "Cancel"), el("button", { class: "btn primary", onclick: async () => {
      try { await api("/notes", { method: "PUT", body: { cwd, text: text.value } }); closeModal(); toast("Project notes saved"); } catch (e) { toast(e.message, true); }
    } }, "Save"))], true);
}
function renderDetails() {
  const box = $("#details"); if (!box || !S.state) return;
  const t = target(), st = S.state, rt = st.runtime;
  const parent = (t.cwd || "").replace(/[\\/][^\\/]*[\\/]?$/, "");
  const skyOn = !!(S.chat && st.skywave.chat === S.chat.id);
  const sw = el("span", { class: "switch" + (skyOn ? " on" : "") }, el("i"));
  const env = [
    dRow("i-laptop", placeName(t.computer, true), t.computer ? (placeOn(t.computer) ? "On" : "Not reachable") : inRio(t.provider) && rioHolds(t) ? (rt.state === "ready" ? (rt.device || "ready") : rt.state) : "local", places().length > 1 || t.computer ? e => placeMenu(e.currentTarget) : null),
    dRow("i-folder", base(t.cwd) || "Folder", parent, pickFolder),
    dRow("i-chip", modelName(), EFFORT_INFO[effortOf()][0], e => modelMenu(e.currentTarget)),
    dRow("i-shield", "Permissions", st.settings.permission_mode === "auto" ? "Auto-approve" : "Ask first", e => permMenu(e.currentTarget)),
    dRow("i-wave", "Sky Wave", null, toggleSky, sw),
    dRow("i-note", "Instructions", st.settings.instructions.trim() ? "Edit" : "Add", () => openSettings("general")),
    dRow("i-brain", "Memory", st.memory ? `${st.memory} saved` : "Empty", memoryModal),
  ];
  if (!isMember() && t.cwd && !t.computer) env.push(dRow("i-code", "Project notes", null, () => notesModal(t.cwd)), dRow("i-branch", "Changes", "git", () => changesModal(t.cwd)));
  const mcp = st.mcp.filter(s => s.state !== "off").map(s => el("div", { class: "d-row", title: s.error || s.command },
    icon("i-plug"), el("span", { class: "d-l" }, s.name), el("span", { class: "st " + s.state }),
    el("span", { class: "d-v" }, s.state === "running" ? `${s.tools.length} tools` : s.state)));
  mcp.push(...st.mail.map(m => el("div", { class: "d-row", title: m.address }, icon("i-plug"), el("span", { class: "d-l" }, m.label), el("span", { class: "st running" }), el("span", { class: "d-v" }, "email"))));
  const kb = st.kalibridge;
  if (kb.setup || kb.busy) env.push(dRow("i-term", "KaliBridge", kaliState(kb)[0], kaliModal));
  const outs = [...S.details.outputs].reverse().map(p => el("button", { class: "d-row", title: p, onclick: () => api(`/chats/${S.chat.id}/open`, { method: "POST", body: { path: p } }).catch(e => toast(e.message, true)) },
    icon(extIcon(p)), el("span", { class: "d-l" }, base(p)),
    undoable(p) ? el("span", { class: "d-act", title: "Undo RioFlow's last change to this file", onclick: e => { e.stopPropagation(); undoFile(p); } }, icon("i-undo", "ic sm")) : null,
    el("span", { class: "d-act", title: "Show in folder", onclick: e => { e.stopPropagation(); api(`/chats/${S.chat.id}/open`, { method: "POST", body: { path: p, reveal: true } }); } }, icon("i-folder", "ic sm"))));
  const shells = S.details.shells.map(s => el("div", { class: "d-row", title: s.command },
    icon("i-term"), el("span", { class: "d-l" }, s.command), el("span", { class: "d-v" }, s.status),
    s.status === "running" ? el("button", { class: "d-stop", title: "Stop", onclick: () => api(`/chats/${S.chat.id}/shells/${s.id}/stop`, { method: "POST" }).then(refreshDetails).then(renderDetails) }, el("i")) : null));
  shells.unshift(...st.chats.filter(c => S.chat && c.helper_of === S.chat.id).map(c => el("button", { class: "d-row", title: "Open what this helper is doing", onclick: () => openChat(c.id) },
    icon("rio-logo", "ic sm"), el("span", { class: "d-l" }, c.title), el("span", { class: "d-v" }, c.waiting ? "needs you" : c.active ? "working" : "stopped"))));
  box.textContent = "";
  box.append(dSection("Environment", env),
    dSection("Connectors", mcp.length ? moreList("mcp", mcp, 3) : [el("div", { class: "d-empty" }, "Connect your email and other accounts, or give RioFlow a GitHub link and ask it to add a tool.")],
      el("button", { class: "d-link", onclick: () => openSettings("accounts") }, "Connect")));
  if (S.chat) {
    box.append(dSection("Outputs", outs.length ? moreList("out", outs) : [el("div", { class: "d-empty" }, "Files RioFlow creates or edits show up here.")]),
      dSection("Background tasks", shells.length ? moreList("sh", shells) : [el("div", { class: "d-empty" }, S.running ? "RioFlow is working on your message." : "None running.")]));
  }
}
