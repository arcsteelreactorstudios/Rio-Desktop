"use strict";
/* The people who use this RioFlow: the admin's list of accounts, and what everyone else can set for themself. */

const isMember = () => S.state?.me?.admin === false;
const smallHead = t => el("h3", { style: "margin:20px 0 8px;font-size:14px" }, t);
const note = t => el("p", { class: "muted", style: "margin:0 0 10px;font-size:13px" }, t);
const newPassword = () => el("input", { type: "password", autocomplete: "new-password", maxlength: 200, placeholder: "at least 8 characters" });

/** Settings > People, for the admin. */
function sPeople(c) {
  const again = async () => { await refreshState(); openSettings("people"); };
  const act = f => async e => { const b = e.currentTarget; b.disabled = true; try { await f(); await again(); } catch (er) { toast(er.message, true); b.disabled = false; } };
  const st = S.state, row = p => {
    const online = el("input", { type: "checkbox" }); online.checked = p.online;
    online.onchange = async () => { try { await api(`/people/${p.id}`, { method: "PATCH", body: { online: online.checked } }); toast("Saved"); } catch (e) { toast(e.message, true); } refreshState(); };
    const on = st.devices.filter(d => d.person === p.id);
    return el("div", { class: "card person" }, el("div", { class: "top" }, el("span", { class: "nm" }, p.name), el("span", { class: "grow" }),
      window.pywebview ? el("button", { class: "btn sm", onclick: act(async () => {
        if (!await ask({ title: `Connect ${p.name}'s phone?`, text: "Plug their Android phone in, with USB debugging on. RioFlow installs its app there, signed in as them. A phone that already has RioFlow asks first.", ok: "Connect" })) return;
        await api("/phone/connect", { method: "POST", body: { person: p.id } }); toast(`RioFlow is open on ${p.name}'s phone`);
      }) }, "Connect phone") : null,
      el("button", { class: "btn sm", onclick: act(async () => {
        const password = await ask({ title: `New password for ${p.name}`, text: "At least 8 characters. Their devices are signed out.", value: "", secret: true, ok: "Save" });
        if (password !== null) { await api(`/people/${p.id}`, { method: "PATCH", body: { password } }); toast("Password changed"); }
      }) }, "New password"),
      el("button", { class: "btn sm", onclick: act(async () => {
        if (!await ask({ title: `Remove ${p.name}?`, text: "Their chats and memory are deleted too. This can't be undone.", ok: "Remove", danger: true })) return;
        await api(`/people/${p.id}`, { method: "DELETE" }); toast(`${p.name} is removed`);
      }) }, "Remove")),
      el("label", { class: "check", style: "margin-top:8px" }, online, "May use my online models, which can cost me money"),
      on.length ? el("div", { class: "muted small", style: "margin-top:4px" }, `Signed in on: ${on.map(d => d.name).join(", ")}`) : null);
  };
  const name = el("input", { maxlength: 40, autocomplete: "off" }), password = newPassword(), online = el("input", { type: "checkbox" }), where = el("div", {});
  c.append(note("Give everyone their own account. Each person sees only their own chats and memory, on any phone or computer they sign in on."),
    el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, st.settings.user_name || "You"), el("span", { class: "tag ok" }, "Admin"), el("span", { class: "grow" })),
      el("div", { class: "muted small", style: "margin-top:4px" }, "This is you: everything you already had in RioFlow. Your phone and your connected computers are yours too.")),
    ...st.people.map(row), smallHead("Add a person"),
    el("div", { class: "row2" }, field("Name", name), field("Password", password)),
    el("label", { class: "check", style: "margin-bottom:12px" }, online, "May use my online models, which can cost me money"),
    el("button", { class: "btn primary", onclick: act(async () => { await api("/people", { method: "POST", body: { name: name.value, password: password.value, online: online.checked } }); toast(`${name.value.trim()} can sign in now`); }) }, "Add"),
    el("p", { class: "muted small" }, "They can chat, search the web and make drawings and pages. They can't run commands, open your files, use your email or connected programs, or control this PC."),
    where);
  if (st.people.length) api("/people/address").then(r => {
    const at = ip => { const url = `https://${ip}:${r.port}`; return el("div", { class: "mem" }, el("code", { class: "grow" }, url), el("button", { class: "btn sm", onclick: async () => { await copyText(url); toast("Copied"); } }, "Copy")); };
    where.append(smallHead("Where they sign in"), note("Open this address in a phone's or computer's browser, while RioFlow is running here. The browser warns once that the connection isn't private, because this PC made its own certificate: choose Advanced, then Continue."),
      r.home ? at(r.home) : note("This PC isn't on a network right now."), r.away ? [note("Away from home, with Tailscale on their device and access to this PC:"), at(r.away)].reduce((box, x) => (box.append(x), box), el("div", { style: "margin-top:10px" })) : "");
  }).catch(e => toast(e.message, true));
}

/** Settings for everyone else. */
function sMine(c) {
  const old = el("input", { type: "password", autocomplete: "current-password", maxlength: 200 }), fresh = newPassword();
  const save = el("button", { class: "btn", onclick: async () => {
    try { await api("/me/password", { method: "POST", body: { old: old.value, new: fresh.value } }); old.value = fresh.value = ""; toast("Password changed. Your other devices are signed out."); } catch (e) { toast(e.message, true); }
  } }, "Change password");
  c.append(note(`You are signed in as ${S.state.me.name}. Your chats and memory are only shown to you here. They are kept on the PC that runs RioFlow, so its owner could open the files.`),
    voiceField(), field("Memory", el("button", { class: "btn", onclick: memoryModal }, S.state.memory ? `${S.state.memory} saved` : "Empty"), "What RioFlow remembers about you in every chat."),
    smallHead("Password"), el("div", { class: "row2" }, field("Current password", old), field("New password", fresh)), save,
    window.RioPhone ? "" : el("div", { style: "margin-top:22px" }, el("button", { class: "btn", onclick: async () => {
      if (!await ask({ title: "Sign out on this device?", ok: "Sign out" })) return;
      try { await api("/me/out", { method: "POST" }); } catch (e) { return toast(e.message, true); }
      localStorage.removeItem("rio_key"); sessionStorage.removeItem("rio_t"); location.reload();
    } }, "Sign out")),
    el("p", { class: "muted", style: "font-size:12.5px;margin-top:22px" }, `Version ${S.state.version}`));
}
