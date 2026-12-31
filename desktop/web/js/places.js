"use strict";
/* The computer a chat or job works on: the PC that runs RioFlow, or a laptop whose user switched that on in RioFlow Companion. */

const companion = () => (window.chrome?.webview && S.state?.device) || "";         // this page is in RioFlow Companion, on this computer
/** RioFlow Companion on this computer can't show its own updates yet: those since 1.5.0 give their version to the page. */
const oldCompanion = () => !!companion() && !window.RioCompanion;
async function updateCompanion() {
  if (!await ask({ title: "Update RioFlow Companion", text: `This computer has a version older than 1.5.0. Download ${S.state.companion}, close this window, then open the downloaded file. You stay connected, and from then on Companion shows its updates at the bottom of its window.`, ok: "Download" })) return;
  window.open(`https://github.com/arcsteelreactorstudios/RioFlow/releases/download/v${S.state.version}/RioFlowCompanionSetup-${S.state.companion}.exe`);
}
$("#oldCompanion").onclick = updateCompanion;
const placeOn = id => !id || !!S.state.laptops.find(x => x.id === id)?.on;
const placeHome = id => (id ? S.state.laptops.find(x => x.id === id)?.home : S.state.home);
function placeName(id, title = false) {
  if (!id) return S.state.on_phone ? (title ? "Main PC" : "the main PC") : title ? "This PC" : "this PC";
  return S.state.devices.find(d => d.id === id)?.name || "a computer that was removed";
}
/** The computers to choose from, the one you sit at first. */
function places() {
  const own = companion(), ids = [...new Set([own, ...S.state.laptops.filter(x => x.on).map(x => x.id)].filter(Boolean))];
  return own ? [own, "", ...ids.filter(x => x !== own)] : ["", ...ids];
}
const placeSub = id => (!id ? "where RioFlow and its model run" : id === companion() ? (placeOn(id) ? "the computer you are using now" : "this computer: first switch on “Let RioFlow work on this computer” at the bottom of this window") : placeOn(id) ? "connected" : "not reachable now");

/** Asks where a new chat (or something else, in its own words) works: an id, "" for the PC that runs RioFlow, or null when it was closed. */
function askPlace(words = "Its files, commands and apps for this chat. You can change it later under Details.") {
  return new Promise(done => {
    let at = null;
    const pick = id => { at = id; box.close(); };
    const box = el("dialog", { class: "ask", "aria-label": "Where should RioFlow work?" }, el("div", { class: "ask-in-box" }, el("div", { class: "ask-t" }, "Where should RioFlow work?"),
      el("div", { class: "ask-x" }, words),
      el("div", { class: "places" }, places().map(id => el("button", { class: "btn place", onclick: () => pick(id) }, icon("i-laptop"), el("span", {}, el("b", {}, placeName(id, true)), el("small", {}, placeSub(id))))))));
    box.addEventListener("keydown", e => e.stopPropagation());
    box.addEventListener("close", () => { box.remove(); done(at); });
    document.body.append(box); box.showModal();
  });
}
function setPlace(id) { S.draft.computer = id; S.draft.cwd = id ? "" : S.state.settings.default_cwd; renderAll(); }
function placeMenu(anchor) {
  const now = target().computer || "";
  showMenu(anchor, [{ head: "Where RioFlow works in this chat" }, ...[...new Set([...places(), now])].map(id => ({ label: placeName(id, true), sub: placeSub(id), sel: id === now, act: async () => {
    if (id === now) return;
    if (!S.chat) return setPlace(id);
    try { const c = await api(`/chats/${S.chat.id}`, { method: "PATCH", body: { computer: id, cwd: "" } }); Object.assign(S.chat, { computer: c.computer, cwd: c.cwd }); await refreshState(); renderAll(); toast(`This chat works on ${placeName(id)} now`); }
    catch (e) { toast(e.message, true); }
  } }))]);
}
/** The same choice in a form. */
function placePick(now = "", ask = false) {                 // ask: nothing is chosen until the user does
  const pick = el("select", { "aria-label": "Works on" }, [...new Set([...places(), now || ""])].map(id => el("option", { value: id }, placeName(id, true) + (placeOn(id) ? "" : " (not reachable now)"))));
  if (ask) pick.prepend(el("option", { value: "?" }, "Ask me at the first run"));
  pick.value = ask ? "?" : now || "";
  return pick;
}
const placeField = pick => field("Works on", pick, "The computer whose files, commands and apps it uses. For a laptop: open RioFlow Companion there and switch on “Let RioFlow work on this computer”.");
