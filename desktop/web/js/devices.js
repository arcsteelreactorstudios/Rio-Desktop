"use strict";
/* RioFlow in the browser of another computer: signing in there, and the code for it on the PC. */

function signIn(byCode = false) {                             // on the other computer: nothing else of the app is there yet
  const mac = /Mac/.test(navigator.platform), kind = /iPhone|iPad/.test(navigator.userAgent) ? "iPhone or iPad" : /Android/.test(navigator.userAgent) ? "Android browser" : mac ? "Mac" : /Win/.test(navigator.platform) ? "Windows laptop" : "Computer";
  const code = el("input", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", placeholder: "1234 5678", maxlength: 12, "aria-label": "Code" });
  const person = el("input", { type: "text", autocomplete: "username", autocapitalize: "words", maxlength: 40, "aria-label": "Your name" });
  const password = el("input", { type: "password", autocomplete: "current-password", maxlength: 200, "aria-label": "Password" });
  const name = el("input", { type: "text", value: kind, maxlength: 40, "aria-label": "Name of this device" });
  const go = el("button", { class: "btn primary", type: "submit" }, "Sign in"), wrong = el("div", { class: "sign-bad", role: "alert" });
  const form = el("form", { class: "sign-in", onsubmit: async e => {
    e.preventDefault(); go.disabled = true; wrong.textContent = "";
    try {
      const { key } = await (byCode ? api("/pair", { method: "POST", body: { code: code.value, name: name.value } })
        : api("/sign-in", { method: "POST", body: { person: person.value, password: password.value, name: name.value } }));
      localStorage.setItem("rio_key", key); sessionStorage.removeItem("rio_t"); location.reload();
    } catch (er) { wrong.textContent = er.message; go.disabled = false; (byCode ? code : password).select(); }
  } }, icon("rio-logo", "logo"), el("h2", {}, "RioFlow"),
    byCode ? [el("p", { class: "muted" }, "For the admin: on the PC, open RioFlow's settings, then Advanced, and press “Connect a computer”. Type the code it shows."), field("Code", code)]
      : [field("Your name", person), field("Password", password)],
    field("Name of this device", name), wrong, go,
    el("button", { class: "btn", type: "button", onclick: () => signIn(!byCode) }, byCode ? "Sign in with a name and password" : "I'm the admin: use a code"),
    el("p", { class: "muted small" }, byCode ? "Only use a code on a device that is yours. It can do everything RioFlow can do on your PC." : "No account yet? Ask the person whose PC runs RioFlow."));
  ($("#app") || $(".sign-in")).replaceWith(form); (byCode ? code : person).focus();
}

async function deviceModal() {                               // on the PC
  let r; try { r = await api("/devices/code", { method: "POST" }); } catch (e) { return toast(e.message, true); }
  const at = ip => { const url = `https://${ip}:${r.port}`; return el("div", { class: "mem" }, el("code", { class: "grow" }, url), el("button", { class: "btn sm", onclick: async () => { await copyText(url); toast("Copied"); } }, "Copy")); };
  const box = el("div", { class: "m-content" },
    el("p", { style: "margin-top:0" }, "1. Open this address in RioFlow Companion, or in the browser of the other computer:"),
    r.home ? [el("div", { class: "muted small" }, "On the same Wi-Fi or network"), at(r.home)] : null,
    r.away ? [el("div", { class: "muted small", style: "margin-top:8px" }, "Anywhere, when Tailscale is on there too"), at(r.away)] : el("p", { class: "muted small" }, "For other places, install Tailscale (free, tailscale.com/download) on both computers and sign in to the same account."),
    el("p", {}, "2. RioFlow Companion shows a safety code. It must be the same as this one:"), el("div", { class: "pair-check" }, r.check),
    el("p", { class: "muted small" }, "A browser instead warns that the connection isn't private, because this PC made its own certificate. Choose Advanced, then Continue. Do this at home or through Tailscale, not on a public Wi-Fi."),
    el("p", {}, "3. Type this code there:"), el("div", { class: "pair-code" }, r.code), el("p", { class: "muted small" }, `It works once, for ${r.minutes} minutes.`));
  modal([el("div", { class: "m-head" }, "Connect a computer", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: () => openSettings("advanced") }, icon("i-close"))), box], true);
  const before = new Set(S.state.devices.map(d => d.id));
  const timer = setInterval(async () => {
    if (!box.isConnected || $("#modal").classList.contains("hidden")) return clearInterval(timer);
    await refreshState().catch(() => { });
    const added = S.state.devices.find(d => !before.has(d.id));
    if (added && box.isConnected) { clearInterval(timer); toast(`${added.name} is connected`); openSettings("advanced"); }
  }, 2000);
}

// ------------------------------------------------------------------ messages from RioFlow, while its page is open somewhere
async function allowMessages() {
  if (Notification.permission === "denied") return toast("This browser blocks messages from RioFlow. Allow them in its site settings.", true);
  if (await Notification.requestPermission() === "granted") { toast("RioFlow can message you here while its page is open"); webMessages(); }
}
async function webMessages() {
  if (webMessages.on || window.RioPhone || !S.state?.on_phone || !("Notification" in window) || Notification.permission !== "granted") return;
  webMessages.on = true;
  let after = 0;
  for (;;) {
    try {
      const r = await api(`/notices?after=${after}&wait=50`, { wait: 75000 }); after = r.last;
      if (document.hidden || !document.hasFocus()) for (const n of r.items) {
        const box = new Notification(n.title, { body: n.text, icon: "rio.svg", tag: String(n.id) });
        box.onclick = () => { window.focus(); if (n.chat) openChat(n.chat); box.close(); };
      }
    } catch { await new Promise(k => setTimeout(k, 5000)); }
  }
}
