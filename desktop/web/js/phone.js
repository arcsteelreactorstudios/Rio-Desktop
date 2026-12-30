"use strict";
/* Extras for the phone app and for browsers on other computers, on top of the rest: the options sheet, the Back button and remote control of the PC. */

const away = () => /^100\./.test(location.hostname);

// ------------------------------------------------------------------ options
function phoneSheet() {
  const st = S.state, skyOn = !!(S.chat && st.skywave.chat === S.chat.id), code = S.mode === "code", at = $("#phoneMenu");
  const go = f => () => { closeModal(); f(); }, all = !isMember();
  modal([el("div", { class: "m-head" }, "Options", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))),
    el("div", { class: "sheet" },
      all && dRow("i-laptop", "Control this PC", st.settings.remote_control ? "" : "Off in PC settings", go(startRemote)),
      all && dRow("i-wave", "Sky Wave", code ? null : "Code chats only", go(toggleSky), code ? el("span", { class: "switch" + (skyOn ? " on" : "") }, el("i")) : null),
      st.skywave.chat && !skyOn ? dRow("i-stop", "Stop Sky Wave", "on in another chat", go(() => $("#skyStop").click())) : null,
      code ? dRow("i-pane", "Details, files and tasks", "", go(() => openPane("env"))) : null,
      code ? dRow("i-globe", "RioFlow's browser", "", go(() => openPane("browser"))) : null,
      dRow("i-chip", "Model and effort", `${modelName()} · ${EFFORT_INFO[effortOf()][0]}`, go(() => modelMenu(at))),
      all && dRow("i-shield", "Permissions", st.settings.permission_mode === "auto" ? "Auto-approve" : "Ask first", go(() => permMenu(at))),
      S.chat ? dRow("i-pen", "Rename chat", "", go(() => renameChat(S.chat))) : null,
      S.chat ? dRow("i-note", "Compact chat", "", go(compactNow)) : null,
      all && dRow("i-eye", "Surveillance", st.watch.on ? (st.watch.away ? "On, you are out" : "On") : st.watch.cameras ? "Off" : "Not set up", go(() => watchModal())),
      dRow("i-note", "Library", "", go(() => libraryModal())),
      S.chat ? dRow("i-dots", "This chat", "Pin, folder, copy, save…", go(() => chatMenu(st.chats.find(c => c.id === S.chat.id) || S.chat, at))) : null,
      dRow("i-brain", "Memory", st.memory ? `${st.memory} saved` : "Empty", go(memoryModal)),
      window.RioPhone?.messages ? dRow("i-chat", "Messages when the app is closed", { on: "On", off: "Off", blocked: "Blocked in Android's settings" }[RioPhone.messages()], go(() => { const on = RioPhone.messages() !== "on"; RioPhone.setMessages(on); toast(on ? "RioFlow can message you on this phone" : "No more messages when the app is closed"); })) : null,
      window.RioPhone || !("Notification" in window) ? null : dRow("i-chat", "Messages on this computer", { granted: "On while RioFlow is open", denied: "Blocked in this browser" }[Notification.permission] || "Turn on", go(allowMessages)),
      dRow("i-gear", "Settings", "", go(() => openSettings("general"))),
      all && dRow("i-plug", "Connection", away() ? "Tailscale (any network)" : st.addresses.away ? "Home Wi-Fi, Tailscale ready" : "Home Wi-Fi only"))], true);
}
$("#phoneMenu").onclick = phoneSheet;

let told = "";
const plainRender = renderAll;
renderAll = function () {                                    // after every refresh: show the phone's button, pass on the PC's addresses
  plainRender();
  if (!S.state?.on_phone) return;
  $("#phoneMenu").classList.remove("hidden");
  const list = Object.values(S.state.addresses).filter(Boolean).join(",");
  if (list && list !== told) { told = list; window.RioPhone?.hosts(list); }
};

/** Android's Back button. True when there was something to go back from. */
window.rioBack = () => {
  if ($("dialog.ask")) $("dialog.ask").close();
  else if (!$("#menu").classList.contains("hidden")) hideMenu();
  else if (!$("#modal").classList.contains("hidden")) closeModal();
  else if (R.on) stopRemote();
  else if (S.pane) hidePane();
  else if (narrow.matches && !$("#app").classList.contains("side-hidden")) showSide(false);
  else if (agents.on) backFromAgents();
  else if (S.chat) goHome();
  else return false;
  return true;
};

// ------------------------------------------------------------------ remote control
const R = { on: false, z: 1, x: 0, y: 0, w: 16, h: 9, drag: false, mods: new Set(), queue: Promise.resolve(), move: null, wheel: 0, warned: 0 };
const rView = $("#rView"), rStage = $("#rStage"), rImg = $("#rImg");

async function startRemote() {
  if (R.on) return;
  try { await api("/remote/start", { method: "POST" }); } catch (e) { return toast(e.message, true); }
  Object.assign(R, { on: true, z: 1, x: 0, y: 0 });
  $("#remote").classList.remove("hidden"); $("#rState").textContent = "Connecting…";
  window.RioPhone?.awake(true);
  for (const b of $$('[data-r="drag"], [data-r="turn"]')) b.classList.toggle("hidden", !window.RioPhone);
  watchScreen();
}
function stopRemote(message) {
  if (!R.on) return;
  R.on = false; R.mods.clear(); renderKeys();
  $("#remote").classList.add("hidden"); rImg.removeAttribute("src");
  window.RioPhone?.awake(false); window.RioPhone?.sideways(false);
  api("/remote/stop", { method: "POST" }).catch(() => { });
  if (message) toast(message, true);
}
async function watchScreen() {
  let have = "", failed = 0, next = null, drawing = false;
  const draw = async () => {                                  // while the next picture is on its way; late ones are skipped
    if (drawing) return;
    drawing = true;
    while (next && R.on) {
      const url = URL.createObjectURL(next); next = null;
      const img = new Image(); img.src = url;
      if (await img.decode().then(() => true, () => false) && R.on) {
        rImg.src = url; await rImg.decode().catch(() => { });
        if (R.w !== img.naturalWidth || R.h !== img.naturalHeight) { R.w = img.naturalWidth; R.h = img.naturalHeight; place(); }
      }
      URL.revokeObjectURL(url);
    }
    drawing = false;
  };
  while (R.on) {
    if (document.hidden) { await new Promise(r => setTimeout(r, 500)); continue; }
    const t0 = performance.now();
    try {
      const width = Math.min(2560, Math.round(Math.min(rView.clientWidth * devicePixelRatio, 1280) * Math.min(R.z, 2)));
      const r = await fetch(`/api/remote/frame?have=${have}&width=${Math.ceil(width / 160) * 160}&quality=${away() ? 40 : 50}`, { headers: { "X-Rio-Token": TOKEN } });
      if (r.status === 409) {
        const why = (await r.json()).error;
        if (/stopped/.test(why)) return stopRemote(why);
        $("#rState").textContent = why; have = ""; await new Promise(k => setTimeout(k, 1500)); continue;
      }
      if (!r.ok) throw new Error(r.statusText);
      failed = 0; have = r.headers.get("X-Frame");
      const [px, py] = r.headers.get("X-Pointer").split(",");
      $("#rPointer").style.left = px * 100 + "%"; $("#rPointer").style.top = py * 100 + "%";
      if (r.status === 200) {
        next = await r.blob(); draw();
        $("#rState").textContent = `${away() ? "Tailscale" : "Wi-Fi"} · ${Math.round(performance.now() - t0)} ms`;
      }
    } catch (e) {
      if (++failed > 8) return stopRemote("Lost the connection to the PC");
      $("#rState").textContent = "Reconnecting…"; await new Promise(k => setTimeout(k, 800));
    }
  }
}

/** Fit the screen in the view, then the user's zoom and pan on top, never past its edges. */
function place() {
  const W = rView.clientWidth, H = rView.clientHeight, fit = Math.min(W / R.w, H / R.h), w = R.w * fit, h = R.h * fit;
  const hold = (v, size, room) => (size <= room ? (room - size) / 2 : Math.min(0, Math.max(room - size, v)));
  R.x = hold(R.x, w * R.z, W); R.y = hold(R.y, h * R.z, H);
  Object.assign(rStage.style, { width: w + "px", height: h + "px", transform: `translate(${R.x}px,${R.y}px) scale(${R.z})` });
  $("#rPointer").style.scale = 1 / R.z;
}
new ResizeObserver(() => R.on && place()).observe(rView);

function rSend(ev) {                                         // in order; moves and scrolling that pile up become one
  R.queue = R.queue.then(() => {
    const body = typeof ev === "function" ? ev() : ev;
    return R.on && body ? api("/remote/input", { method: "POST", body }) : null;
  }).then(r => { if (r && !r.ok && Date.now() - R.warned > 15000) { R.warned = Date.now(); toast("Something on the PC is holding the mouse, like a game. Open the keyboard and press Alt+Tab or Start.", true); } }).catch(e => { if (R.on) toast(e.message, true); });
}
function rMove(p) { const first = !R.move; R.move = p; if (first) rSend(() => { const m = R.move; R.move = null; return { type: "move", ...m }; }); }
function rWheel(dy, p) { const first = !R.wheel; R.wheel += dy; if (first && R.wheel) rSend(() => { const d = Math.round(R.wheel); R.wheel = 0; return { type: "wheel", dy: d, ...p }; }); }
const spot = e => { const r = rStage.getBoundingClientRect(); return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height }; };

// tap: click; two taps: double click; hold: right click; one finger: scroll (or drag); two fingers: zoom and move around
const fingers = new Map(); let g = null, lastTap = 0;
// a real mouse and keyboard, on another computer, work as they would at the PC
const MOUSE = ["left", "middle", "right"], isMouse = e => e.pointerType === "mouse";
rView.addEventListener("pointerdown", e => {
  if (isMouse(e)) { rView.setPointerCapture(e.pointerId); document.activeElement?.blur(); }
});
let byMouse = false;                                       // a finger's made-up mouse clicks are not real ones
rView.addEventListener("pointerdown", e => { byMouse = isMouse(e); }, true);
rView.addEventListener("mousedown", e => { e.preventDefault(); if (byMouse && MOUSE[e.button]) rSend({ type: "down", button: MOUSE[e.button], ...spot(e) }); });
rView.addEventListener("mouseup", e => { if (byMouse && MOUSE[e.button]) rSend({ type: "up", button: MOUSE[e.button], ...spot(e) }); });
rView.addEventListener("wheel", e => { e.preventDefault(); rWheel(-e.deltaY * (e.deltaMode === 1 ? 40 : 1), spot(e)); }, { passive: false });
const KEYNAME = { Escape: "esc", ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down", " ": "space", Enter: "enter", Tab: "tab", Backspace: "backspace", Delete: "delete", Insert: "insert", Home: "home", End: "end", PageUp: "pageup", PageDown: "pagedown" };
document.addEventListener("keydown", e => {
  if (!R.on || e.target === $("#rText") || $("dialog.ask") || e.isComposing) return;
  const typed = [...e.key].length === 1, sign = typed && (!(e.ctrlKey || e.altKey || e.metaKey) || e.getModifierState("AltGraph"));
  const key = KEYNAME[e.key] || (/^F([1-9]|1[0-2])$/.test(e.key) || (typed && /[a-z0-9]/i.test(e.key)) ? e.key.toLowerCase() : "");
  if (!sign && !key) return;
  e.preventDefault(); e.stopPropagation();
  if (sign && !R.mods.size) return rSend({ type: "text", text: e.key });
  if (key) press([e.ctrlKey && "ctrl", e.altKey && "alt", e.shiftKey && "shift", e.metaKey && "win", key].filter(Boolean).join("+"));
}, true);
rView.addEventListener("pointerdown", e => {
  if (isMouse(e)) return;
  rView.setPointerCapture(e.pointerId); fingers.set(e.pointerId, e);
  if (fingers.size === 1) {
    g = { start: e, last: e, kind: "tap" };
    g.hold = setTimeout(() => { if (g?.kind === "tap") { g.kind = "held"; navigator.vibrate?.(20); rSend({ type: "click", button: "right", ...spot(e) }); } }, 550);
  } else if (g) {
    clearTimeout(g.hold); if (g.kind === "drag") rSend({ type: "up", ...spot(g.last) });
    g = { kind: "pinch", ...pair(), z: R.z, x: R.x, y: R.y };
  }
});
function pair() { const [a, b] = [...fingers.values()], r = rView.getBoundingClientRect(); return { d: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) || 1, cx: (a.clientX + b.clientX) / 2 - r.left, cy: (a.clientY + b.clientY) / 2 - r.top }; }
rView.addEventListener("pointermove", e => {
  if (isMouse(e)) return void (R.on && rMove(spot(e)));
  if (!fingers.has(e.pointerId) || !g) return;
  fingers.set(e.pointerId, e);
  if (g.kind === "pinch") {
    if (fingers.size < 2) return;
    const p = pair(); R.z = Math.min(6, Math.max(1, g.z * p.d / g.d));
    R.x = p.cx - (g.cx - g.x) * R.z / g.z; R.y = p.cy - (g.cy - g.y) * R.z / g.z; return place();
  }
  if (g.kind === "tap" && Math.hypot(e.clientX - g.start.clientX, e.clientY - g.start.clientY) > 9) {
    clearTimeout(g.hold); g.kind = R.drag ? "drag" : "scroll";
    if (R.drag) rSend({ type: "down", ...spot(g.start) });
  }
  if (g.kind === "drag") rMove(spot(e));
  else if (g.kind === "scroll") rWheel((e.clientY - g.last.clientY) * 4, spot(g.start));
  g.last = e;
});
function lift(e) {
  if (!fingers.delete(e.pointerId) || !g) return;
  clearTimeout(g.hold);
  if (g.kind === "tap" && e.type === "pointerup") {
    const double = e.timeStamp - lastTap < 320; lastTap = double ? 0 : e.timeStamp;
    rSend({ type: "click", ...spot(e) });                    // Windows makes two quick clicks a double click
  } else if (g.kind === "drag") rSend({ type: "up", ...spot(e) });
  if (!fingers.size) g = null;
}
rView.addEventListener("pointerup", lift); rView.addEventListener("pointercancel", lift);
rView.addEventListener("contextmenu", e => e.preventDefault());

const MODKEYS = ["Ctrl", "Alt", "Shift", "Win"];
const PLAIN = [["Enter", "enter"], ["⌫", "backspace"], ["Esc", "esc"], ["Tab", "tab"], ["←", "left"], ["↑", "up"], ["↓", "down"], ["→", "right"], ["Del", "delete"], ["Start", "win"], ["Alt+Tab", "alt+tab"], ["Desktop", "win+d"], ["Copy", "ctrl+c"], ["Paste", "ctrl+v"], ["Undo", "ctrl+z"], ["Close window", "alt+f4"], ["PgUp", "pageup"], ["PgDn", "pagedown"], ["Vol −", "volumedown"], ["Vol +", "volumeup"], ["Mute", "mute"], ["Play/Pause", "playpause"]];
function press(keys) { rSend({ type: "key", keys: [...R.mods, keys].join("+") }); if (R.mods.size) { R.mods.clear(); renderKeys(); } }
function renderKeys() {
  const row = $("#rRow"), at = row.scrollLeft; row.textContent = "";
  for (const m of MODKEYS) { const k = m.toLowerCase(); row.append(el("button", { class: "r-key" + (R.mods.has(k) ? " on" : ""), onclick: () => { R.mods.has(k) ? R.mods.delete(k) : R.mods.add(k); renderKeys(); } }, m)); }
  for (const [label, keys] of PLAIN) row.append(el("button", { class: "r-key", onclick: () => press(keys) }, label));
  row.scrollLeft = at;
}
renderKeys();
$("#rType").onsubmit = e => {
  e.preventDefault(); const t = $("#rText").value; $("#rText").value = "";
  if (!t) return press("enter");
  if (R.mods.size && /^[a-z0-9]$/i.test(t)) return press(t.toLowerCase());      // Ctrl, then a letter
  rSend({ type: "text", text: t });
};
$$("[data-r]").forEach(b => (b.onclick = () => {
  if (b.dataset.r === "close") stopRemote();
  else if (b.dataset.r === "drag") b.classList.toggle("on", (R.drag = !R.drag));
  else if (b.dataset.r === "turn") window.RioPhone?.sideways(b.classList.toggle("on"));
  else { $("#rKeys").classList.toggle("hidden"); place(); }
}));
