"use strict";
/* The settings window. */

// ------------------------------------------------------------------ settings
$("#openSettings").onclick = () => openSettings("general");
function openSettings(section = "general") {
  const nav = el("div", { class: "m-nav" });
  const content = el("div", { class: "m-content" });
  const sections = isMember() ? { mine: "Your account" } : { general: "General", people: "People", identity: "Identity", models: "Models & keys", accounts: "Accounts", messengers: "Messengers", mcp: "Tools", share: "API", data: "Your data", advanced: "Advanced" };
  if (!sections[section]) section = Object.keys(sections)[0];
  const show = k => { $$("button", nav).forEach(b => b.classList.toggle("active", b.dataset.k === k)); $(".active", nav).scrollIntoView({ block: "nearest", inline: "center" }); content.textContent = ""; ({ mine: sMine, share: sShare, messengers: sMessengers, data: sData, people: sPeople, general: sGeneral, identity: sIdentity, models: sModels, accounts: sAccounts, mcp: sMcp, advanced: sAdvanced })[k](content); };
  for (const [k, v] of Object.entries(sections)) nav.append(el("button", { "data-k": k, onclick: () => show(k) }, v));
  modal([el("div", { class: "m-head" }, "Settings", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))),
    el("div", { class: "m-body" }, nav, content)]);
  show(section);
}
async function saveSettings(changes, msg = "Saved") {
  try { await api("/settings", { method: "PATCH", body: changes }); await refreshState(); toast(msg); } catch (e) { toast(e.message, true); }
}
function startupField() {
  const s = S.state.settings, def = S.state.default_model.provider, d = inRio(def) ? null : providerOf(def), rows = el("div", {});
  const row = (key, label) => {
    const main = key === "start_with_windows", off = !main && !s.start_with_windows;
    return el("button", { class: "switch-row" + (main ? "" : " child"), role: "switch", "aria-checked": String(s[key]), disabled: off,
      onclick: async () => { await saveSettings({ [key]: !s[key] }); openSettings("general"); } }, el("span", { class: "grow" }, label), el("span", { class: "switch" + (s[key] && !off ? " on" : "") }, el("i")));
  };
  rows.append(row("start_with_windows", "Start RioFlow with Windows"));
  if (d ? d.launch : S.state.default_model.model) rows.append(row("start_model", `Load ${d ? provName(d) : modelName(S.state.default_model)}, the default model`));
  if (S.state.kalibridge.setup) rows.append(row("start_kalibridge", "Turn on KaliBridge"));
  return field("When Windows starts", rows, "RioFlow starts in the background. Open it with its icon by the clock.");
}
function updateField() {                                     // desktop/updates.py
  const auto = el("input", { type: "checkbox" }); auto.checked = S.state.settings.auto_update;
  auto.onchange = () => saveSettings({ auto_update: auto.checked }, auto.checked ? "RioFlow updates itself" : "RioFlow no longer updates itself");
  const line = el("div", { style: "display:flex;align-items:center;gap:10px;margin-top:8px;font-size:13.5px", "aria-live": "polite" });
  const go = (label, path) => el("button", { class: "btn sm", onclick: async e => {
    e.target.disabled = true;
    try { await api(path, { method: "POST" }); setTimeout(draw, 300); } catch (er) { toast(er.message, true); draw(); }
  } }, label);
  const draw = async () => {
    let u; try { u = await api("/updates"); } catch { if (line.isConnected) setTimeout(draw, 3000); return; }
    const say = { checking: "Looking for a new version…", downloading: `Downloading version ${u.new}…`, installing: "Installing. RioFlow closes and opens again in about a minute." }[u.state]
      || (u.state === "ready" ? `Version ${u.new} is ready.` + (u.stuck ? " It couldn't be installed by itself." : u.working ? ` RioFlow is still working on ${u.working}.` : u.auto ? " It is installed when nobody uses RioFlow." : "") : `This is version ${u.version}.`);
    line.replaceChildren(el("span", { class: "grow" }, [say, u.problem].filter(Boolean).join(" ")),
      ...(!u.can || u.state && u.state !== "ready" ? [] : [u.state ? go("Update now", "/updates/install") : go("Look for updates", "/updates/check")]));
    if (u.state && u.state !== "ready" && line.isConnected) setTimeout(draw, 1500);
  };
  setTimeout(draw);
  return field("Updates", el("div", {}, el("label", { class: "check" }, auto, "Install new versions by itself"), line), "They come from RioFlow's page on GitHub, and only versions signed by its maker are accepted. RioFlow waits until nothing is running and you are away.");
}
function sGeneral(c) {
  const s = S.state.settings;
  const cwd = el("input", { value: s.default_cwd });
  const instr = el("textarea", {}, s.instructions);
  const seg = el("div", { class: "seg" }, ["ask", "auto"].map(m => el("button", { class: s.permission_mode === m ? "on" : "", onclick: () => setPerm(m).then(() => openSettings("general")) }, m === "ask" ? "Ask first" : "Auto-approve")));
  const inj = el("input", { type: "checkbox" }); inj.checked = s.injection_guard;
  inj.onchange = () => saveSettings({ injection_guard: inj.checked }, inj.checked ? "Prompt injection protection is on" : "Prompt injection protection is off");
  const watch = el("input", { type: "checkbox" }); watch.checked = s.watch_pc;
  watch.onchange = () => saveSettings({ watch_pc: watch.checked });
  const quick = el("input", { type: "checkbox" }); quick.checked = s.quick_ask;
  quick.onchange = async () => { await saveSettings({ quick_ask: quick.checked }); quick.checked = S.state.settings.quick_ask; };
  c.append(field("Default working folder", cwd, "New chats start here. You can change it per chat with the folder chip."),
    field("Permissions", seg, "Ask first: you approve each command, file change and MCP server. Sky Wave always asks. Identity has finer choices."),
    startupField(), updateField(), voiceField(),
    field("Prompt injection protection", el("label", { class: "check" }, inj, "Watch for hidden instructions in web pages, files and tools"), "When on, RioFlow warns you about suspicious text and then asks before every action that changes something. When off, a web page or file could trick RioFlow, so take care with Auto-approve."),
    field("This PC", el("label", { class: "check" }, watch, "Tell me when the PC needs me"), "RioFlow looks at memory, drives, frozen apps, Windows' error log and Windows Defender now and then, and sends you a message when something is wrong. Nothing leaves the PC."),
    field("Quick question", el("label", { class: "check" }, quick, "Ctrl+Alt+Space opens RioFlow from anywhere"), "It works on this PC while RioFlow runs, also in the background."),
    field("Custom instructions", instr, "Added to every conversation."),
    el("button", { class: "btn primary", onclick: () => saveSettings({ default_cwd: cwd.value.trim(), instructions: instr.value }) }, "Save"));
}
function modelRow(p) {                                       // rename a model, give it a system prompt, make it the default
  const models = p.models || []; if (!models.length) return "";
  const row = el("div", { class: "top", style: "margin-top:10px" });
  const draw = m => {
    row.textContent = "";
    const sel = el("select", { "aria-label": "Model", style: "max-width:100%;background:var(--bg-input);border:1px solid var(--line);border-radius:9px;padding:6px 9px" }, models.map(x => el("option", { value: x }, nameOf(p, x))));
    sel.value = m; sel.onchange = () => draw(sel.value);
    row.append(models.length > 1 ? sel : el("span", {}, nameOf(p, m)), el("span", { class: "grow" }),
      el("button", { class: "btn sm", onclick: async () => { await customizeModel(p, m); openSettings("models"); } }, "Name and prompt"),
      isDefault(p, m) ? el("span", { class: "tag ok" }, "Default for new chats") : el("button", { class: "btn sm", onclick: async () => { if (await saveModel(p, m, { default: true }, `New chats start with ${nameOf(p, m)}`)) openSettings("models"); } }, "Make default"));
  };
  draw(models.find(m => isDefault(p, m)) || models[0]);
  return row;
}
function providerMenu(p, anchor) {
  const act = f => async () => { try { await f(); await refreshState(); openSettings("models"); } catch (e) { toast(e.message, true); } };
  showMenu(anchor, [
    { head: p.label },
    { label: "Load the model list again", act: act(async () => { const r = await api(`/providers/${p.id}/refresh`, { method: "POST" }); toast(`${r.models.length} ${r.models.length === 1 ? "model" : "models"} found`); }) },
    S.state.on_phone ? null : { label: p.launch ? "Change what Launch runs…" : "Set up a Launch button…", act: () => setLaunch(p) },
    { label: p.has_key ? "Change API key…" : "Add API key…", act: act(async () => {
      const k = (await ask({ title: "New API key", text: `For ${p.label}. It is saved in Windows Credential Manager.`, value: "", secret: true, ok: "Save key" }))?.trim();
      if (k) { await api(`/providers/${p.id}`, { method: "PATCH", body: { api_key: k } }); toast("Key updated"); }
    }) },
    { label: "Remove…", act: act(async () => { if (await ask({ title: `Remove ${p.label}?`, text: "Its saved key is deleted too.", ok: "Remove", danger: true })) await api(`/providers/${p.id}`, { method: "DELETE" }); }) },
  ].filter(Boolean));
}
function sModels(c) {
  const rt = S.state.runtime;
  if (providerOf("rio")) c.append(el("div", { class: "card" }, el("div", { class: "top" }, icon("rio-logo", "ic"), el("span", { class: "nm" }, nameOf(providerOf("rio"), "rio")), el("span", { class: "tag " + ({ ready: "ok", error: "bad", idle: "" }[rt.state] ?? "warn") }, { idle: "loads when used" }[rt.state] || rt.state), el("span", { class: "grow" }), el("span", { class: "tag" }, "On this PC")),
    el("div", { class: "muted", style: "margin-top:6px;font-size:13px" }, rt.message || "", rt.device ? ` · ${rt.device}` : ""), modelRow(providerOf("rio"))));
  const mine = providerOf("downloads")?.models || [];
  c.append(el("div", { class: "card" }, el("div", { class: "top" }, icon("i-chip", "ic"), el("span", { class: "nm" }, "Downloaded models"), el("span", { class: "grow" }), el("button", { class: "btn sm primary", onclick: openCatalogue }, "Get models")),
    el("div", { class: "muted", style: "margin-top:6px;font-size:13px" }, mine.length ? mine.join(", ") : "None yet. Find free models that run on this PC.")));
  const others = S.state.providers.filter(p => !inRio(p.id));
  for (const p of others) {
    const count = (p.models || []).length;
    c.append(el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, provName(p)),
      p.has_key ? el("span", { class: "tag ok" }, "key saved") : null,
      p.server ? el("span", { class: "tag " + SERVER_TAG[p.server.state][1] }, SERVER_TAG[p.server.state][0]) : null, el("span", { class: "grow" }),
      p.launch && !["running", "starting"].includes(p.server?.state) ? el("button", { class: "btn sm primary", onclick: async e => { await launchServer(p, e.currentTarget); openSettings("models"); } }, "Launch") : null,
      el("button", { class: "icon-btn", title: `Options for ${provName(p)}`, onclick: e => providerMenu(p, e.currentTarget) }, icon("i-dots"))),
      el("div", { class: "muted mono", style: "margin-top:6px" }, p.base_url), count === 1 ? null : el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" }, `${count} models`), modelRow(p)));
  }
  const online = S.state.providers.filter(p => !inRio(p.id) && !/^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])/.test(p.base_url)), now = S.state.settings.helper_model;
  if (online.length) {
    const pickH = el("select", {}, el("option", { value: "" }, "The same as the chat"), online.flatMap(p => (p.models || []).map(m => el("option", { value: JSON.stringify({ provider: p.id, model: m }), selected: now.provider === p.id && now.model === m }, `${nameOf(p, m)} (${provName(p)})`))));
    pickH.onchange = () => saveSettings({ helper_model: pickH.value ? JSON.parse(pickH.value) : {} }, "Saved");
    c.append(el("div", { style: "margin:18px 0" }, field("Model for helpers (sub-agents)", pickH, "A small, fast online model can research while your main model works. What a helper gets to see is sent to that provider.")));
    const ex = S.state.settings.expert_model, pickE = el("select", {}, el("option", { value: "" }, "None"), online.flatMap(p => (p.models || []).map(m => el("option", { value: JSON.stringify({ provider: p.id, model: m }), selected: ex.provider === p.id && ex.model === m }, `${nameOf(p, m)} (${provName(p)})`))));
    pickE.onchange = () => saveSettings({ expert_model: pickE.value ? JSON.parse(pickE.value) : {} }, "Saved");
    c.append(el("div", { style: "margin:18px 0" }, field("Model to ask for advice", pickE, "When RioFlow isn't sure, it can ask this one a question. Only that question is sent, nothing else from the chat.")));
  }
  // add form
  const presets = S.state.presets;
  const sel = el("select", {}, Object.entries(presets).map(([k, v]) => el("option", { value: k }, v.label)));
  const url = el("input", {}); const key = el("input", { type: "password", autocomplete: "off" }); const label = el("input", {}); const models = el("input", { placeholder: "optional: model-a, model-b" });
  const sync = () => { const p = presets[sel.value]; url.value = p.base_url; url.placeholder = p.base_url || "https://…/v1"; key.placeholder = p.key === false ? "not needed" : "paste your key"; label.placeholder = p.label; };
  sel.onchange = sync; sync();
  const add = el("button", { class: "btn primary" }, "Add provider");
  add.onclick = async () => {
    add.disabled = true;
    try {
      const r = await api("/providers", { method: "POST", body: { preset: sel.value, base_url: url.value.trim(), api_key: key.value.trim(), label: label.value.trim(), models: models.value.split(",").map(s => s.trim()).filter(Boolean) } });
      key.value = "";
      toast(r.warning ? `Added. ${r.warning}` : `Added ${r.label} with ${(r.models || []).length} models`, !!r.warning);
      await refreshState(); openSettings("models");
    } catch (e) { toast(e.message, true); add.disabled = false; }
  };
  c.append(el("details", { class: "add-provider", open: !others.length }, el("summary", {}, "Add a provider or API key"),
    el("div", { class: "row2" }, field("Type", sel), field("Name", label)),
    field("Base URL", url, "OpenAI-compatible endpoint. Local servers like Ollama and LM Studio work too."),
    field("API key", key, "Stored in Windows Credential Manager, never in RioFlow's files."),
    field("Models", models, "Leave empty to load the list from the provider."), add));
}
function sMcp(c) {
  const s = S.state.settings;
  const [kText, kCls] = kaliState(S.state.kalibridge);
  const imp = el("input", { type: "checkbox" }); imp.checked = s.use_claude_desktop_mcp;
  imp.onchange = () => saveSettings({ use_claude_desktop_mcp: imp.checked }).then(() => openSettings("mcp"));
  const own = S.state.skills.filter(k => k.own), fromClaude = S.state.skills.filter(k => !k.own).map(k => k.name);
  c.append(el("p", { class: "muted", style: "margin-top:0" }, "Connected programs (MCP servers) give RioFlow more tools. RioFlow can also install and add them itself: paste a GitHub link in a chat and ask."),
    el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, "KaliBridge"), el("span", { class: "tag " + kCls }, kText), el("span", { class: "grow" }),
      el("button", { class: "btn sm", onclick: kaliModal }, S.state.kalibridge.setup ? "Open" : "Set up")),
      el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" }, "Optional: a Kali Linux computer that RioFlow can use, in Docker.")),
    el("label", { class: "check" }, imp, "Also use the tools set up in Claude, Codex, OpenClaw and other AI apps on this PC"),
    el("div", { class: "muted", style: "font-size:12.5px;margin:4px 0 0 26px" }, S.state.tool_apps.length ? `Found here: ${S.state.tool_apps.join(", ")}. New ones are picked up by themselves.` : "None found here yet. When you set some up there, RioFlow finds them by itself."),
    fromClaude.length ? el("div", { class: "muted", style: "font-size:12.5px;margin:4px 0 0 26px" }, `Skills from Claude: ${fromClaude.join(", ")}`) : "",
    el("h3", { style: "margin:20px 0 8px;font-size:14px" }, "RioFlow's own skills"),
    own.length ? "" : el("p", { class: "muted", style: "font-size:12.5px;margin:0" }, "None yet. When RioFlow has done a job the way you like it, tell it to save that as a skill."),
    ...own.map(k => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, k.name), el("span", { class: "grow" }), el("button", { class: "btn sm", onclick: async () => {
      if (!await ask({ title: `Delete the skill “${k.name}”?`, text: "RioFlow forgets how to do this job.", ok: "Delete", danger: true })) return;
      try { await api(`/skills/${k.name}`, { method: "DELETE" }); } catch (e) { toast(e.message, true); }
      await refreshState(); openSettings("mcp");
    } }, "Delete")), el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" }, k.about))),
    ...ownToolCards(), ...pictureCard(), ...smartHomeCards(),
    el("h3", { style: "margin:20px 0 0;font-size:14px" }, "Connected programs"),
    el("div", { style: "margin:14px 0" }), el("div", { id: "mcpBox" }), el("button", { class: "btn primary", onclick: mcpForm }, "Add server"));
  const box = $("#mcpBox", c);
  const draw = () => { box._shown = JSON.stringify(S.state.mcp); box.textContent = ""; box.append(...S.state.mcp.filter(m => !m.account).map(m => serverCard(m, draw))); };
  draw(); follow(box, draw);
}
const TOOL_STATE = { running: ["on", "ok"], error: ["not working", "bad"], off: ["off", ""], starting: ["starting", "warn"], "sign in": ["needs you to sign in", "warn"], "signing in": ["waiting for you in the browser", "warn"] };
/** Redraw a list of servers while the settings window shows it and something changes. */
function follow(box, draw) {
  const timer = setInterval(async () => {
    if (!box.isConnected || $("#modal").classList.contains("hidden")) return clearInterval(timer);
    if (S.state.mcp.some(m => ["starting", "signing in"].includes(m.state))) await refreshState();
    if (box._shown !== JSON.stringify(S.state.mcp)) draw();
  }, 1500);
}
async function mcpAct(name, action, draw, body) {
  try { await (action === "remove" ? api(`/mcp/${name}`, { method: "DELETE" }) : api(`/mcp/${name}/${action}`, { method: "POST", body })); }
  catch (e) { toast(e.message, true); }
  await refreshState(); draw();
}
function serverActions(m, draw) {
  const b = (label, action, body, cls = "") => el("button", { class: "btn sm " + cls, onclick: e => { e.currentTarget.disabled = true; mcpAct(m.name, action, draw, body); } }, label);
  const kali = m.name === S.state.kalibridge.server;               // it has its own window
  return [m.state === "sign in" ? b("Sign in", "signin", undefined, "primary") : null, m.state === "signing in" ? b("Cancel", "cancel") : null,
    m.state === "error" && !kali ? b("Try again", m.account ? "signin" : "restart") : null,
    kali || m.account ? null : m.state === "off" ? b("Turn on", "switch", { on: true }) : b("Turn off", "switch", { on: false }),
    m.source !== "RioFlow" || kali ? null : el("button", { class: "btn sm", onclick: async () => {
      if (await ask({ title: m.account ? `Disconnect ${m.account}?` : `Remove ${m.name}?`, text: m.account ? "RioFlow forgets the sign-in. You can connect it again at any time." : "RioFlow stops using it. The program itself stays on your PC.", ok: m.account ? "Disconnect" : "Remove", danger: true })) mcpAct(m.name, "remove", draw);
    } }, m.account ? "Disconnect" : "Remove")];
}
function serverCard(m, draw) {
  const [text, cls] = TOOL_STATE[m.state] || [m.state, "warn"];
  return el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, m.name), el("span", { class: "tag " + cls }, text),
    m.source === "RioFlow" ? null : el("span", { class: "tag" }, `from ${m.source}`), el("span", { class: "grow" }), serverActions(m, draw)),
    el("div", { class: "mono muted", style: "margin-top:6px;overflow-wrap:anywhere" }, m.command), m.error ? el("div", { class: "mcp-err", style: "margin-left:0" }, m.error) : null,
    m.tools.length ? el("details", { class: "muted", style: "font-size:12.5px;margin-top:4px" }, el("summary", {}, `${m.tools.length} tools`), m.tools.join(", ")) : null);
}

// ------------------------------------------------------------------ accounts: email, and services with a sign-in page
function sAccounts(c) {
  const box = el("div", {});
  const draw = () => {
    box._shown = JSON.stringify(S.state.mcp); box.textContent = "";
    box.append(el("h3", { style: "margin:4px 0 8px;font-size:14px" }, "Email"),
      ...S.state.mail.map(m => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, m.label), el("span", { class: "tag ok" }, "connected"), el("span", { class: "grow" }),
        el("button", { class: "btn sm", onclick: async () => {
          if (!await ask({ title: `Disconnect ${m.address}?`, text: "RioFlow deletes the saved app password. Your emails are not touched.", ok: "Disconnect", danger: true })) return;
          try { await api(`/mail/${encodeURIComponent(m.address)}`, { method: "DELETE" }); } catch (e) { toast(e.message, true); }
          await refreshState(); draw();
        } }, "Disconnect")), el("div", { class: "muted", style: "margin-top:4px" }, m.address))),
      el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, S.state.mail.length ? "Another email account" : "Gmail, Yahoo, iCloud and more"), el("span", { class: "grow" }), el("button", { class: "btn sm primary", onclick: mailForm }, "Connect")),
        el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" }, "RioFlow can search and read your emails and write new ones. It always shows you an email before it is sent, and it can't delete any.")),
      el("h3", { style: "margin:20px 0 8px;font-size:14px" }, "Other accounts"));
    for (const [id, a] of Object.entries(S.state.accounts)) {
      const m = S.state.mcp.find(x => x.name === id && x.account), [text, cls] = m ? TOOL_STATE[m.state] || [m.state, "warn"] : [];
      box.append(el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, a.label), m ? el("span", { class: "tag " + cls }, m.state === "running" ? "connected" : text) : null, el("span", { class: "grow" }),
        m ? serverActions(m, draw) : el("button", { class: "btn sm", disabled: S.state.on_phone, onclick: e => { e.currentTarget.disabled = true; mcpAct(id, "signin", draw); } }, "Connect")),
        el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" }, a.about), m?.error ? el("div", { class: "mcp-err", style: "margin-left:0" }, m.error) : null));
    }
    box.append(el("p", { class: "muted", style: "font-size:12.5px" }, (S.state.on_phone ? "Connect these on the PC. " : "") + "Connect opens the service's own sign-in page in your browser. RioFlow never sees that password. RioFlow asks before it changes something in these accounts, until you choose Always allow."));
  };
  c.append(box); draw(); follow(box, draw);
}
function mailForm() {
  const sv = S.state.mail_services, sel = el("select", {}, Object.entries(sv).map(([k, v]) => el("option", { value: k }, v.label)));
  const address = el("input", { type: "email", autocomplete: "off", placeholder: "you@gmail.com" }), pass = el("input", { type: "password", autocomplete: "off", placeholder: "16 letters" });
  const page = el("button", { class: "btn", type: "button", onclick: () => api("/mail/page", { method: "POST", body: { service: sel.value } }).catch(e => toast(e.message, true)) });
  const sync = () => { page.textContent = `Open ${sv[sel.value].label}'s page`; }; sel.onchange = sync; sync();
  const go = el("button", { class: "btn primary" }, "Connect");
  go.onclick = async () => {
    go.disabled = true; go.textContent = "Checking…";
    try { await api("/mail", { method: "POST", body: { service: sel.value, address: address.value, password: pass.value } }); pass.value = ""; toast("Your email is connected"); await refreshState(); openSettings("accounts"); }
    catch (e) { toast(e.message, true); go.disabled = false; go.textContent = "Connect"; }
  };
  modal([el("div", { class: "m-head" }, "Connect your email", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))),
    el("div", { class: "m-content" }, field("Email service", sel), field("Your address", address),
      field("App password", pass, "Not your normal password. It is a separate one that you make on your account's security page, and you can cancel it there at any time. Google only offers it when 2-Step Verification is on. RioFlow keeps it in Windows Credential Manager."), page),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: () => openSettings("accounts") }, "Back"), go)], true);
}
function phoneButton(label, action, done) {
  const b = el("button", { class: "btn" }, label);
  b.onclick = async () => {
    b.disabled = true; b.textContent = "One moment…";
    try { await api(`/phone/${action}`, { method: "POST" }); toast(done); await refreshState(); openSettings("advanced"); }
    catch (e) { toast(e.message, true); b.disabled = false; b.textContent = label; }
  };
  return b;
}
function remoteBox() {
  const b = el("input", { type: "checkbox" }); b.checked = S.state.settings.remote_control;
  b.onchange = () => saveSettings({ remote_control: b.checked }, b.checked ? "Your phone and other computers can control this PC" : "Remote control is off");
  return b;
}
function sAdvanced(c) {
  const s = S.state.settings;
  const url = el("input", { value: s.rio_server_url, placeholder: "leave empty to run RioFlow here" });
  const ctx = el("input", { type: "number", value: s.rio_context || "", placeholder: "262144", min: 4096, step: 4096 });
  const dev = el("select", {}, ...[["auto", "Auto (fastest)"], ["gpu", "Graphics card"], ["cpu", "CPU only"]].map(([v, t]) => el("option", { value: v, selected: s.rio_device === v }, t)));
  const always = el("div", {}, s.always_allow.length ? s.always_allow.map(n => el("span", { class: "tag", style: "margin:0 6px 6px 0;display:inline-block" }, n)) : el("span", { class: "muted" }, "None"));
  const rio = !!providerOf("rio");
  c.append(...[rio && field("Rio 9B server URL", url, "Use a Rio 9B server that is already running (an OpenAI-compatible llama-server). Empty: RioFlow starts its own."),
    field("Run models on", dev, "Auto uses the fastest engine for this PC: CUDA on NVIDIA cards, Vulkan on AMD and Intel GPUs, and the CPU when there is no usable GPU."),
    rio && field("Rio 9B context size (tokens)", ctx, "The most a chat can use. RioFlow starts small and makes more room as a chat grows. Empty means up to the full 256K."),
    el("button", { class: "btn primary", onclick: () => saveSettings({ rio_server_url: url.value.trim(), rio_context: +ctx.value || 0, rio_device: dev.value }, "Saved. A model that is loaded starts again") }, "Save"),
    window.pywebview ? [el("h3", { style: "margin:22px 0 8px;font-size:14px" }, "RioFlow on your phone"),
      el("p", { class: "muted", style: "margin:0 0 10px;font-size:13px" }, "Plug in your Android phone once, with USB debugging on. RioFlow installs its app there and signs it in. After that it works while RioFlow is running here, also with its window closed. The phone can do everything RioFlow can do here, so press Disconnect if you lose it."),
      el("p", { class: "muted", style: "margin:0 0 10px;font-size:13px" }, S.state.addresses.away ? `Away from home: ready, through Tailscale (${S.state.addresses.away}). The phone needs Tailscale switched on, signed in to the same account.` : "Away from home: install Tailscale (free, tailscale.com/download) on this PC and on the phone, and sign in to the same account on both. Then open RioFlow on the phone once at home."),
      el("div", { style: "display:flex;gap:8px" }, phoneButton("Connect phone", "connect", "RioFlow is open on your phone"),
        S.state.phone ? phoneButton("Disconnect", "disconnect", "The phone can no longer use RioFlow") : null),
      el("div", { style: "margin-top:12px" }, field("Remote control", el("label", { class: "check" }, remoteBox(), "Let the phone and your other computers show this PC's screen and use its mouse and keyboard"), "You start it from the phone or the other computer. Ctrl+Alt+X on this PC stops it.")),
      el("h3", { style: "margin:22px 0 8px;font-size:14px" }, "RioFlow on another computer"),
      el("p", { class: "muted", style: "margin:0 0 10px;font-size:13px" }, "Use RioFlow Companion on a Windows laptop, or open RioFlow in the web browser of a Mac or any other device. It can do everything the phone can. RioFlow can also do its work on that laptop instead of this PC: switch on “Let RioFlow work on this computer” at the bottom of the Companion window."),
      ...S.state.devices.filter(d => !d.person).map(d => el("div", { class: "mem" }, el("span", { class: "grow" }, d.name, el("span", { class: "muted" }, ` since ${new Date(d.added * 1000).toLocaleDateString()}`)),
        el("button", { class: "btn sm", onclick: async () => {
          if (!await ask({ title: `Remove “${d.name}”?`, text: "It can no longer use RioFlow, until you give it a new code.", ok: "Remove", danger: true })) return;
          try { await api(`/devices/${d.id}`, { method: "DELETE" }); } catch (e) { toast(e.message, true); }
          await refreshState(); openSettings("advanced");
        } }, "Remove"))),
      el("button", { class: "btn", style: "margin-top:6px", onclick: deviceModal }, "Connect a computer")] : null,
    el("h3", { style: "margin:22px 0 8px;font-size:14px" }, "Always allowed"), always,
    s.always_allow.length ? el("button", { class: "btn sm", onclick: () => saveSettings({ always_allow: [] }, "Cleared").then(() => openSettings("advanced")) }, "Ask again for all of these") : null,
    el("p", { class: "muted", style: "font-size:12.5px;margin-top:22px" }, "RioFlow keeps chats, settings and the model in your user folder under .rio. RioFlow is made by Arcsteel Reactor Studios."),
    el("p", { class: "muted", style: "font-size:12.5px" }, `Version ${S.state.version}`)].flat().filter(Boolean));
}

// ------------------------------------------------------------------ smaller windows: memory, adding an MCP server
async function memoryModal() {
  const list = el("div", { class: "mem-list" });
  const draw = async () => {
    const facts = await api("/memory"); list.textContent = "";
    if (!facts.length) list.append(el("p", { class: "muted" }, "Nothing yet. RioFlow saves useful things as you chat, or add one below."));
    for (const f of [...facts].reverse()) list.append(el("div", { class: "mem" }, el("span", { class: "grow" }, f.text),
      el("button", { class: "icon-btn", title: "Forget this", onclick: async () => { await api(`/memory/${f.id}`, { method: "DELETE" }); draw(); refreshState(); } }, icon("i-trash", "ic sm"))));
  };
  const learn = el("input", { type: "checkbox" }); learn.checked = S.state.settings.learn;
  learn.onchange = () => saveSettings({ learn: learn.checked }, learn.checked ? "RioFlow learns about you as you chat" : "RioFlow only remembers what you ask it to");
  const add = el("input", { placeholder: "Add something for RioFlow to remember, then press Enter" });
  add.onkeydown = async e => {
    if (e.key !== "Enter" || !add.value.trim()) return;
    try { await api("/memory", { method: "POST", body: { text: add.value } }); add.value = ""; draw(); refreshState(); } catch (er) { toast(er.message, true); }
  };
  modal([el("div", { class: "m-head" }, "Memory", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))),
    el("div", { class: "m-content" }, el("p", { class: "muted", style: "margin-top:0" }, "RioFlow remembers these in every chat. Delete anything you don't want kept."),
      el("label", { class: "check", style: "margin-bottom:12px" }, learn, "Learn about me by itself: after a reply, RioFlow checks what you wrote for things worth remembering"), list, add)], true);
  await draw();
}

function mcpForm() {
  const f = { name: el("input", { placeholder: "github" }), command: el("input", { placeholder: "npx, or an https:// address" }),
    args: el("input", { placeholder: "-y @modelcontextprotocol/server-github" }), env: el("textarea", { placeholder: "KEY=value (one per line)" }), cwd: el("input", { placeholder: "optional" }) };
  const go = el("button", { class: "btn primary" }, "Add and start");
  go.onclick = async () => {
    go.disabled = true; go.textContent = "Starting…";
    const env = Object.fromEntries(f.env.value.split("\n").map(l => l.trim()).filter(Boolean).map(l => [l.split("=")[0].trim(), l.slice(l.indexOf("=") + 1)]));
    const cmd = f.command.value.trim(), web = /^https?:\/\//i.test(cmd);
    try {
      const r = await api("/mcp", { method: "POST", body: { name: f.name.value.trim(), ...(web ? { url: cmd } : { command: cmd }), args: splitArgs(f.args.value), env, cwd: f.cwd.value.trim() } });
      if (r.error) throw new Error(r.error + (r.hint ? "\n" + r.hint : ""));
      if (r.sign_in) { await refreshState(); toast("Added. Now press Sign in."); return openSettings("mcp"); }
      toast(`${r.name || f.name.value} is running with ${(r.tools || []).length} tools`); closeModal(); refreshState();
    } catch (e) { toast(e.message, true); go.disabled = false; go.textContent = "Add and start"; }
  };
  modal([el("div", { class: "m-head" }, "Add tools (MCP server)", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))),
    el("div", { class: "m-content" },
      field("Name", f.name, "Letters, digits, - and _. Its tools appear to RioFlow as name__tool."),
      el("div", { class: "row2" }, field("Command or web address", f.command), field("Working folder", f.cwd)),
      field("Arguments", f.args, "Separated by spaces; use quotes for arguments with spaces."),
      field("Environment variables", f.env, "Stored in ~/.rio/mcp.json on this PC.")),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: closeModal }, "Cancel"), go)], true);
}
function splitArgs(s) { return (s.match(/"[^"]*"|'[^']*'|\S+/g) || []).map(a => a.replace(/^["']|["']$/g, "")); }
function field(label, control, help) { return el("div", { class: "field" }, el("label", {}, label), control, help ? el("div", { class: "help" }, help) : null); }
