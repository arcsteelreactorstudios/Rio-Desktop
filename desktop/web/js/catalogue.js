"use strict";
/* The Models window: find models on Hugging Face, download them, use and delete them. */

const cat = { box: null, mine: null, list: [], found: null, drawn: "", asked: 0, going: 1 };     // going: downloads under way; asked about once at the start
const FIT = { good: ["Runs well", "ok"], slow: ["Slow", "warn"], big: ["Too big", "bad"] };
const gb = n => (n >= 1e9 ? `${(n / 1e9).toFixed(n < 1e10 ? 1 : 0)} GB` : `${Math.max(1, Math.round(n / 1e6))} MB`);
const many = n => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n));
const catOpen = () => !!cat.box?.isConnected && !$("#modal").classList.contains("hidden");

function openCatalogue() {
  if (narrow.matches) showSide(false);
  const find = el("input", { class: "ask-in", type: "search", placeholder: "Search, such as Qwen3 8B or gemma", autocomplete: "off", spellcheck: "false", "aria-label": "Search models" });
  const all = el("input", { type: "checkbox" });
  const mine = el("div", { "aria-label": "On this PC" }), found = el("div", { "aria-live": "polite" });
  const go = () => findModels(find.value, all.checked);
  let wait; find.oninput = () => { clearTimeout(wait); wait = setTimeout(go, 500); };
  find.onkeydown = e => { if (e.key === "Enter") { clearTimeout(wait); go(); } };
  all.onchange = go;
  cat.box = el("div", { class: "m-content" },
    el("div", { class: "cat-find" }, find, el("label", { class: "check" }, all, "Also show unknown publishers")),
    el("p", { class: "muted", style: "font-size:12.5px;margin:10px 0 0" }, "Free models from Hugging Face that run on this PC. Every download is checked for damage. Nobody tests how good or how safe the answers are: “known publisher” only says who made the file. The speed labels are estimates."),
    mine, found);
  Object.assign(cat, { mine, found, drawn: "", got: showDownload });
  modal([el("div", { class: "m-head" }, "Models", el("span", { class: "grow" }), el("button", { class: "icon-btn", title: "Close", onclick: closeModal }, icon("i-close"))), cat.box]);
  $("#modalCard").classList.add("cat");
  askMine(); go(); if (!touch) find.focus();
}
$("#openCatalogue").onclick = openCatalogue;

async function findModels(q, everyone) {
  const nr = ++cat.asked, box = cat.found;
  box.textContent = ""; box.append(el("h2", {}, q.trim() ? "Results" : "Popular now"), el("p", { class: "muted" }, "Searching…"));
  try {
    const r = await api(`/catalogue?q=${encodeURIComponent(q.trim())}&everyone=${everyone}`);
    if (nr !== cat.asked) return;                             // typed on: a newer search is running
    box.lastChild.remove();
    if (!r.models.length) box.append(el("p", { class: "muted" }, everyone ? "Nothing found." : "Nothing found from known publishers. You can also show unknown ones."));
    box.append(...r.models.map(m => foundCard(m, cat.got)));
  } catch (e) { if (nr === cat.asked) { box.lastChild.remove(); box.append(el("p", { class: "cat-sub bad" }, e.message)); } }
}
const showDownload = m => { toast(`Downloading ${m.name}. You can close this window.`); cat.box.scrollTo({ top: 0, behavior: "smooth" }); };
/** got(m, id): what happens once its download has started. */
function foundCard(m, got = showDownload) {
  const pick = el("select", { "aria-label": `Version of ${m.name}` }, m.versions.map(v => el("option", { value: v.file, selected: v.file === m.best, disabled: v.fit === "big" }, `${v.quant || v.file.split("/").pop()} · ${gb(v.size)} · ${FIT[v.fit][0].toLowerCase()}`)));
  const tag = el("span", {}), now = () => m.versions.find(v => v.file === pick.value) || m.versions[0];
  const get = el("button", { class: "btn sm primary" }, "Download");
  const sync = () => { const f = FIT[now().fit]; tag.className = `tag ${f[1]}`; tag.textContent = f[0]; get.disabled = now().fit === "big"; };
  pick.onchange = sync;
  get.onclick = async () => {
    get.disabled = true;
    try { const { id } = await api("/catalogue", { method: "POST", body: { repo: m.id, file: pick.value } }); await got(m, id); await askMine(); }
    catch (e) { toast(e.message, true); }
    sync();
  };
  const can = m.runs && !m.gated && m.versions.length;
  if (can) sync();
  return el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, m.name), can ? tag : null, el("span", { class: "tag" + (m.known ? "" : " warn") }, m.known ? "known publisher" : "unknown publisher")),
    m.about ? el("div", { class: "cat-about" }, m.about) : null,
    el("div", { class: "cat-sub" }, [`by ${m.owner}`, `${many(m.downloads)} downloads`, m.context ? `up to ${ctxName(m.context)} context` : ""].filter(Boolean).join(" · ")),
    can ? el("div", { class: "cat-get" }, pick, get)
      : el("div", { class: "cat-sub" }, m.gated ? "Its maker only gives this one to people who signed up on Hugging Face." : "RioFlow's engine can't run this kind of model yet."));
}

// ------------------------------------------------------------------ on this PC
let askingMine = false;
async function askMine() {
  if (askingMine) return;
  askingMine = true;
  try {
    const r = await api("/catalogue/mine", { wait: 8000 }), ready = r.models.filter(m => m.state === "ready").length;
    const going = r.models.filter(m => ["waiting", "downloading", "checking"].includes(m.state)).length;
    $("#getCount").textContent = going || "";
    if (cat.going && !going || ready !== (providerOf("downloads")?.models.length || 0)) refreshState();
    cat.going = going;
    cat.list = r.models;
    if (catOpen()) drawMine(r.models);
    renderRuntime();
    if ($(".meet-get")) fillGetting($(".meet-get"), S.state.default_model);
  } catch { /* the bar at the top says that the PC isn't answering */ } finally { askingMine = false; }
}
setInterval(() => { if (!document.hidden && S.state && (catOpen() || cat.going)) askMine(); }, 2000);

const mineText = m => ({ waiting: "Waiting for the download before it", checking: "Checking it for damage…", error: m.error,
  paused: `${m.error || "Paused."} ${gb(m.done)} of ${gb(m.size)}`, ready: `${gb(m.size)} · ${ctxName(m.context)} context`,
  downloading: `${gb(m.done)} of ${gb(m.size)}${m.speed ? ` · ${gb(m.speed)}/s · ${timeLeft((m.size - m.done) / m.speed)} left` : ""}` })[m.state];
const timeLeft = s => (s < 90 ? "about a minute" : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} hours`);
function drawMine(models) {
  const key = JSON.stringify([models.map(m => [m.id, m.state]), target().model, S.state.runtime.model, S.state.runtime.state]);
  if (key !== cat.drawn) {                                    // else only the numbers change: redrawing could swallow a tap
    cat.drawn = key; cat.mine.textContent = "";
    if (models.length) cat.mine.append(el("h2", {}, "On this PC"), ...models.map(mineCard));
  }
  models.forEach((m, i) => {
    const card = cat.mine.children[i + 1];
    $(".cat-sub", card).textContent = mineText(m);
    const bar = $(".cat-bar i", card); if (bar) bar.style.width = `${100 * m.done / m.size}%`;
  });
}
function mineCard(m) {
  const act = (label, cls, run) => el("button", { class: "btn sm " + cls, onclick: async e => { e.target.disabled = true; try { await run(); } catch (err) { toast(err.message, true); } e.target.disabled = false; await askMine(); } }, label);
  const going = ["waiting", "downloading", "checking"].includes(m.state), used = target().provider === "downloads" && target().model === m.id, loaded = S.state.runtime.model === m.id && S.state.runtime.state === "ready";
  return el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, m.id), loaded ? el("span", { class: "tag ok" }, "loaded") : null, el("span", { class: "tag " + FIT[m.fit][1] }, FIT[m.fit][0]), el("span", { class: "grow" }), el("span", { class: "cat-acts" }, ...[
    going ? act("Pause", "", () => api(`/catalogue/${encodeURIComponent(m.id)}/pause`, { method: "POST" })) : null,
    m.state === "paused" || m.state === "error" ? act("Continue", "primary", () => api(`/catalogue/${encodeURIComponent(m.id)}/resume`, { method: "POST" })) : null,
    m.state === "ready" ? (used ? el("span", { class: "tag" }, "in this chat") : act("Use", "primary", async () => { await refreshState(); await pickModel("downloads", m.id); closeModal(); toast(`This chat now uses ${m.id}`); })) : null,
    act("Delete", "", async () => {
      if (!await ask({ title: `Delete ${m.id}?`, text: `Its ${gb(m.size)} of files are deleted from this PC. You can download it again. Your chats stay.`, ok: "Delete", danger: true })) return;
      await api(`/catalogue/${encodeURIComponent(m.id)}`, { method: "DELETE" }); await refreshState();
    })].filter(Boolean))),
    el("div", { class: "cat-sub" + (m.state === "error" ? " bad" : "") }, mineText(m)),
    m.state === "ready" ? null : el("div", { class: "cat-bar" }, el("i", {})));
}

// ------------------------------------------------------------------ the first model
/** The model that is still being downloaded, if this is one. */
const getting = t => t.provider === "downloads" && cat.list.find(m => m.id === t.model && m.state !== "ready");
/** Shows in this box how the download of a model goes, or that there is no model. False when neither is so. */
function fillGetting(box, t) {
  const m = getting(t);
  if (!m && t.model) return false;
  box.className = box.className.replace(/ (hidden|error)\b/g, "") + (m?.state === "error" ? " error" : "");
  box.textContent = "";
  if (!m) box.append(icon("rio-logo"), el("span", { class: "grow" }, "There is no model yet."), isMember() ? "" : el("button", { class: "btn sm primary", onclick: () => chooseModel() }, "Choose a model"));
  else {
    box.append(icon("rio-logo"), el("span", { class: "grow" }, `${m.id} · ${mineText(m)}`), el("span", { class: "bar" }, el("i", { style: `width:${100 * m.done / m.size}%` })));
    if (["paused", "error"].includes(m.state)) box.append(el("button", { class: "btn sm", onclick: async () => { try { await api(`/catalogue/${encodeURIComponent(m.id)}/resume`, { method: "POST" }); } catch (e) { toast(e.message, true); } askMine(); } }, "Continue"));
  }
  return true;
}
/** Covers the app until a model was chosen, or that was put off. The download goes on by itself. */
function chooseModel() {
  return new Promise(done => {
    const list = el("div", {}, el("p", { class: "muted" }, "Looking for models that suit this PC…")), found = el("div", { "aria-live": "polite" }), pc = el("p", { class: "muted" });
    const find = el("input", { class: "ask-in", type: "search", placeholder: "Search all of Hugging Face, such as Mistral or Llama", autocomplete: "off", spellcheck: "false", "aria-label": "Search models" });
    const close = () => { page.remove(); $("#app").inert = false; done(); };
    const use = async (provider, model) => {
      await api("/models", { method: "PATCH", body: { provider, model, default: true } });
      await refreshState();
      if (!S.chat) Object.assign(S.draft, S.state.default_model); else if (!S.chat.model) await pickModel(provider, model);
      await askMine(); renderAll(); close();
    };
    const got = (m, id) => use("downloads", id);
    let wait; find.oninput = () => { clearTimeout(wait); wait = setTimeout(() => { if (find.value.trim()) findModels(find.value, false); else { cat.asked++; found.textContent = ""; } }, 500); };
    const own = S.state.providers.filter(p => !inRio(p.id) && p.models?.length).map(p => {
      const pick = el("select", { "aria-label": `Model from ${p.label}` }, p.models.map(m => el("option", { value: m }, nameOf(p, m))));
      return el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, provName(p))), el("div", { class: "cat-get" }, pick,
        el("button", { class: "btn sm primary", onclick: () => use(p.id, pick.value).catch(e => toast(e.message, true)) }, "Use")));
    });
    const other = async () => {                               // Settings has the form for it; back here when nothing was added
      page.remove(); $("#app").inert = false; openSettings("models");
      while (!$("#modal").classList.contains("hidden")) await new Promise(k => setTimeout(k, 250));
      await refreshState();
      if (S.state.default_model.model) { renderAll(); done(); } else chooseModel().then(done);
    };
    const page = el("div", { class: "meet", role: "dialog", "aria-modal": "true", "aria-label": "Choose a model" },
      el("header", { class: "meet-top" }, icon("rio-logo", "meet-logo"), el("span", { class: "grow" }), el("button", { class: "btn sm", onclick: close }, "Not now")),
      el("div", { class: "choose" }, el("h1", {}, "Choose a model"),
        el("p", {}, "The model is the AI that does the thinking. These are free, come from Hugging Face and run on this PC, so what you write to them stays here. You can change it later or have several."), pc,
        own, list, find, found,
        el("p", { class: "choose-other" }, "Already have one? ", el("button", { class: "btn sm", onclick: other }, "Use Ollama, LM Studio or an API key"))));
    $(".meet")?.remove(); closeModal(); $("#app").inert = true; document.body.append(page);
    Object.assign(cat, { found, got });
    api("/catalogue/suggested").then(r => {
      list.textContent = "";
      pc.textContent = `This PC has ${gb(r.pc.memory)} of memory${r.pc.graphics ? ` and a graphics card with ${gb(r.pc.graphics)}` : ""}, and ${gb(r.pc.free)} of free disk space.`;
      if (!r.models.length) list.append(el("p", { class: "muted" }, "None of our suggestions fit this PC. Search for a smaller one below."));
      list.append(...r.models.map((m, i) => { const c = foundCard(m, got); if (!i) $(".nm", c).after(el("span", { class: "tag ok" }, "suggested")); return c; }));
    }).catch(e => { list.textContent = ""; list.append(el("p", { class: "cat-sub bad" }, e.message), el("button", { class: "btn sm", onclick: () => { page.remove(); chooseModel().then(done); } }, "Try again")); });
  });
}
