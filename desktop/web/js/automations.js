"use strict";
/* Jobs the user taught RioFlow: the list, teaching one with words or a video, and what it learned. */

$("#openAutomations").onclick = () => automationsModal();
const cutting = {};                                          // id -> what the page is doing with its video now
const autoOf = id => S.state.automations.find(a => a.id === id);

function studyLine(a) {
  const s = a.study;
  if (cutting[a.id]) return cutting[a.id];
  if (!s || s.state === "done") return "";
  if (s.state === "watching") return { downloading: `Downloading Whisper, ${Math.floor(100 * s.done / s.total)}%`, listening: `Writing down what is said, part ${s.done + 1} of ${s.total}`, watching: `Looking at the pictures, ${s.done} of ${s.total}`, writing: "Writing the steps" }[s.doing] || "Starting";
  return s.problem || (s.state === "sending" ? "Another device is sending the video" : "Stopped while watching the video");
}
const stuck = a => ["stopped", "lost"].includes(a.study?.state) && !cutting[a.id];

async function runAutomation(a, note = "") {
  try {
    if (a.computer == null && places().length > 1) {
      const at = await askPlace("The files, commands and apps of the computer you choose. RioFlow remembers it for this automation; you can change it on its page.");
      if (at === null) return;
      await api(`/automations/${a.id}`, { method: "PUT", body: at ? { computer: at, cwd: "" } : { computer: "" } });
    }
    const r = await api(`/automations/${a.id}/run`, { method: "POST", body: { note } }); await refreshState(); closeModal(); openChat(r.chat);
  }
  catch (e) { toast(e.message, true); }
}
function followState(box, shown, draw) {                     // draws again when what it shows has changed
  let was = shown();
  const timer = setInterval(() => {
    if (!box.isConnected || $("#modal").classList.contains("hidden")) return clearInterval(timer);
    const now = shown(); if (now !== was) { was = now; draw(); }
  }, 1000);
}
const modalHead = title => el("div", { class: "m-head" }, title, el("span", { class: "grow" }), el("button", { class: "icon-btn", "aria-label": "Close", onclick: closeModal }, icon("i-close")));

function automationsModal() {
  const box = el("div", {});
  const draw = () => {
    box.textContent = "";
    if (!S.state.automations.length) box.append(el("p", { class: "muted" }, "Nothing taught yet. Teach RioFlow a job here, or explain it in a chat and ask it to save it as an automation."));
    box.append(...S.state.automations.map(a => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, a.title),
      a.running ? el("span", { class: "tag ok" }, "running") : null, el("span", { class: "grow" }),
      el("button", { class: "btn sm primary", disabled: !!studyLine(a) && !stuck(a) || a.running, onclick: () => runAutomation(a) }, "Run"),
      el("button", { class: "btn sm", onclick: () => automationPage(a.id) }, "Open")),
      el("div", { class: "muted", style: "margin-top:6px" }, studyLine(a) || [a.runs ? `Ran ${a.runs === 1 ? "once" : a.runs + " times"}. Last: ${clock(a.last)}` : "Not run yet", a.learned ? `Learned ${a.learned} ${a.learned === 1 ? "thing" : "things"}` : ""].filter(Boolean).join(". ")))));
  };
  modal([modalHead("Automations"),
    el("div", { class: "m-content" }, el("p", { class: "muted", style: "margin-top:0" }, "Teach RioFlow a job once, with words or a video. It asks when it is stuck and remembers the answer, so every run builds on the last one."), box),
    el("div", { class: "m-foot" }, el("button", { class: "btn primary", onclick: newAutomation }, "Teach a new one"))]);
  draw(); followState(box, () => JSON.stringify(S.state.automations) + JSON.stringify(cutting), draw);
}

function modelPick(provider, model) {                        // its .value is "provider\nmodel"
  const d = S.state.default_model, every = S.state.providers.flatMap(p => (p.models || []).map(m => [`${p.id}\n${m}`, `${nameOf(p, m)} (${p.label})`]));
  const want = provider ? `${provider}\n${model}` : `${d.provider}\n${d.model}`;
  if (!every.some(([v]) => v === want)) every.unshift([want, model || d.model || "Default model"]);
  return el("select", {}, every.map(([v, t]) => el("option", { value: v, selected: v === want }, t)));
}
function newAutomation() {
  const title = el("input", { type: "text", placeholder: "Weekly invoice" }), told = el("textarea", { style: "min-height:130px", placeholder: "Every Friday I open… then I copy… and save it as…" });
  const file = el("input", { type: "file", accept: "video/*" }), model = modelPick();
  const code = el("input", { type: "checkbox" }), place = placePick(companion(), places().length > 1); code.checked = true;
  const go = el("button", { class: "btn primary" }, "Teach it");
  go.onclick = async () => {
    const video = file.files[0];
    if (!title.value.trim() || !told.value.trim() && !video) return toast("Give it a name, and explain the job or choose a video", true);
    go.disabled = true;
    const [provider, name] = model.value.split("\n");
    try {
      const a = await api("/automations", { method: "POST", body: { title: title.value, told: told.value, mode: code.checked ? "code" : "chat", ...(place.value === "?" ? {} : { computer: place.value }), provider, model: name } });
      await refreshState(); automationPage(a.id);
      if (video) teachVideo(a.id, video);
    } catch (e) { toast(e.message, true); go.disabled = false; }
  };
  modal([modalHead("Teach a new automation"), el("div", { class: "m-content" }, field("Name", title), field("Explain the job", told, "As you would to a person: what to open, what to do, and how to tell it is done. With a video, this can stay short or empty."),
    field("Show it in a video (optional)", file, "A screen recording works best; talk while you do it. RioFlow looks at a picture of every change and writes down what you say. Up to 2 hours, however big the file is; it stays where it is."),
    field("Model", model, "For a video it has to be one that can see pictures."),
    el("label", { class: "check" }, code, "It may work with files, commands and apps"), placeField(place)),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: automationsModal }, "Back"), go)], true);
}

/** The user's yes to get Whisper, or true when it is here already or on its way. */
async function whisperReady() {
  const w = await api("/whisper");
  if (w.ready || Object.values(w.sizes).some(s => s.done != null)) return true;
  const gb = size => (w.sizes[size].size / 1e9).toFixed(1) + " GB";
  const pick = el("select", { "aria-label": "Version" }, el("option", { value: "full" }, `Most exact, ${gb("full")}`), el("option", { value: "small" }, `Smaller, ${gb("small")}: for a PC with less than 16 GB of memory`));
  return new Promise(done => {
    const box = el("dialog", { class: "ask", "aria-label": "Download Whisper?" }, el("form", { onsubmit: e => { e.preventDefault(); box.close("ok"); } },
      el("div", { class: "ask-t" }, "Download Whisper?"), el("div", { class: "ask-x" }, "RioFlow needs it once, to write down what you say in the video. It comes from Hugging Face and runs on the PC's processor, so no sound leaves your devices."),
      field("Version", pick), el("div", { class: "ask-b" }, el("button", { class: "btn", type: "button", onclick: () => box.close() }, "Cancel"), el("button", { class: "btn primary", type: "submit" }, "Download"))));
    box.addEventListener("close", async () => {
      box.remove();
      if (box.returnValue !== "ok") return done(false);
      try { await api("/whisper/download", { method: "POST", body: { size: pick.value } }); done(true); } catch (e) { toast(e.message, true); done(false); }
    });
    document.body.append(box); box.showModal();
  });
}
async function teachVideo(id, file) {
  if (cutting[id]) return;
  cutting[id] = "Opening the video…";
  let sent;
  try {
    sent = await sendVideo(id, file, text => { cutting[id] = text; });
    if (!sent) return;
    if (sent.moments > sent.pictures) toast(`The video changes at ${sent.moments} moments. RioFlow looks at the ${sent.pictures} where the most changed.`);
    if (sent.sound && !await whisperReady()) { await api(`/automations/${id}/stop`, { method: "POST" }); return; }
    await api(`/automations/${id}/watch`, { method: "POST" });
  } catch (e) {
    toast(e.message, true);
    if (!sent) await api(`/automations/${id}/stop`, { method: "POST", body: { lost: true } }).catch(() => null);
  } finally { delete cutting[id]; await refreshState(); }
}
async function goOn(id) {
  try { await api(`/automations/${id}/watch`, { method: "POST" }); }
  catch (e) {
    if (!/Whisper/.test(e.message)) return toast(e.message, true);
    if (await whisperReady()) await api(`/automations/${id}/watch`, { method: "POST" }).catch(x => toast(x.message, true));
  }
  await refreshState();
}

async function automationPage(id) {
  let a; try { a = await api(`/automations/${id}`); } catch (e) { return toast(e.message, true); }
  const act = async (path, method, body) => { try { await api(`/automations/${id}${path}`, { method, body }); await refreshState(); return true; } catch (e) { toast(e.message, true); return false; } };
  const title = el("input", { type: "text", value: a.title }), told = el("textarea", { style: "min-height:90px" }, a.told), steps = el("textarea", { style: "min-height:190px" }, a.steps);
  const model = modelPick(a.provider, a.model), cwd = el("input", { type: "text", value: a.cwd, placeholder: S.state.settings.default_cwd || "" });
  const code = el("input", { type: "checkbox" }); code.checked = a.mode === "code";
  const place = placePick(a.computer, a.computer == null && places().length > 1); place.addEventListener("change", () => { cwd.value = ""; });
  const note = el("input", { type: "text", placeholder: "Anything different this time? (optional)", "aria-label": "Note for this run" });
  const file = el("input", { type: "file", accept: "video/*", class: "hidden", onchange: () => { if (file.files[0]) teachVideo(id, file.files[0]); file.value = ""; } });
  const all = [title, told, steps, model, cwd, place], start = () => all.map(x => x.value).join("\0") + code.checked;
  const was = start(), changed = () => start() !== was;
  const save = async () => {
    const [provider, name] = model.value.split("\n");
    return act("", "PUT", { title: title.value, told: told.value, steps: steps.value, cwd: cwd.value.trim(), ...(place.value === "?" ? {} : { computer: place.value }), mode: code.checked ? "code" : "chat", provider, model: name });
  };
  const live = el("div", { "aria-live": "polite" });
  const drawLive = () => {
    const now = autoOf(id); live.textContent = ""; if (!now) return;
    const line = studyLine(now), busy = line && !stuck(now);
    if (line) live.append(el("div", { class: "card" }, el("div", { class: "top" }, el("span", {}, line), el("span", { class: "grow" }),
      stuck(now) && now.study.state === "stopped" ? el("button", { class: "btn sm primary", onclick: () => goOn(id) }, "Go on") : null,
      now.study?.state === "watching" ? el("button", { class: "btn sm", onclick: () => act("/stop", "POST") }, "Stop") : null)));
    run.disabled = !!busy || now.running; run.textContent = now.running ? "Running…" : "Run now";
  };
  const run = el("button", { class: "btn primary", onclick: async () => { if (!changed() || await save()) runAutomation(a, note.value); } }, "Run now");
  const plans = S.state.tasks.filter(t => t.automation === id);
  const fixes = a.fixes.length ? a.fixes.map(f => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, f.problem), el("span", { class: "grow" }),
    el("button", { class: "icon-btn", title: "Forget this", "aria-label": "Forget this", onclick: async e => { const card = e.target.closest(".card"); a.fixes = a.fixes.filter(x => x.id !== f.id); if (await act("", "PUT", { fixes: a.fixes.map(x => x.id) })) card.remove(); } }, icon("i-trash", "ic sm"))),
    el("div", { class: "muted", style: "margin-top:4px;white-space:pre-wrap" }, f.fix))) : [el("p", { class: "muted small" }, "Nothing yet. When a run gets past a problem, or you help it, it is kept here and used from then on.")];
  modal([modalHead(a.title), el("div", { class: "m-content" }, live,
    el("div", { class: "field line" }, note, el("div", { style: "flex:none" }, run)), placeField(place),
    field("Name", title), field("What you told it", told), field("The steps, as it knows them", steps, a.steps ? "RioFlow improves these after a run. You can change them too." : "Empty until it has watched a video or finished a first run."),
    el("div", { style: "display:flex;gap:8px;flex-wrap:wrap;margin:4px 0 14px" }, file, el("button", { class: "btn sm", onclick: () => cutting[id] ? toast("It is still working on the last video") : file.click() }, a.pictures.length ? "Teach with another video" : "Teach with a video"),
      a.chat ? el("button", { class: "btn sm", onclick: () => { closeModal(); openChat(a.chat); } }, "Open its chat") : null),
    a.pictures.length ? el("details", { style: "margin-bottom:14px" }, el("summary", {}, `From the video: ${a.pictures.length} pictures${a.said.length ? ", and what you said" : ""}`),
      a.said.length ? el("div", { class: "muted", style: "white-space:pre-wrap;margin:8px 0" }, a.said.map(s => s.text).join("\n")) : null,
      el("div", { style: "display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:6px;margin-top:8px" }, a.pictures.map(p => el("img", { loading: "lazy", alt: `At ${p.at} seconds`, style: "width:100%;border-radius:6px", src: imageUrl(`${id}/${p.file}`) })))) : null,
    el("h3", { style: "margin:6px 0 8px;font-size:14px" }, "What it learned"), ...fixes,
    el("h3", { style: "margin:16px 0 8px;font-size:14px" }, "When it runs by itself"),
    ...plans.map(t => el("div", { class: "card" }, el("div", { class: "top" }, el("span", {}, t.when + (t.on ? "" : " (off)")), el("span", { class: "grow" }), el("button", { class: "btn sm", onclick: () => taskForm(t) }, "Edit")))),
    el("button", { class: "btn sm", style: "margin-bottom:14px", onclick: () => taskForm(null, a) }, "Add a time or a program"),
    field("Model", model), field("Working folder", cwd), el("label", { class: "check" }, code, "It may work with files, commands and apps")),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: automationsModal }, "Back"),
      el("button", { class: "btn", onclick: async () => { if (await ask({ title: `Start “${a.title}” fresh?`, text: "The next run is a new one, in a new chat, and forgets what earlier runs learned. What you taught and the steps stay.", ok: "Start fresh", danger: true }) && await act("/fresh", "POST")) automationPage(id); } }, "Start fresh"),
      el("button", { class: "btn", onclick: async () => { if (await ask({ title: `Delete “${a.title}”?`, text: "With its video, its times and everything it learned. Its chat stays. This can't be undone.", ok: "Delete", danger: true }) && await act("", "DELETE")) automationsModal(); } }, "Delete"),
      el("button", { class: "btn primary", onclick: async () => { if (await save()) { toast("Saved"); automationPage(id); } } }, "Save"))]);
  drawLive();
  let state = autoOf(id)?.study?.state, learned = autoOf(id)?.learned;
  followState(live, () => JSON.stringify([autoOf(id), cutting[id]]), () => {
    const now = autoOf(id); if (!now) return;
    const done = now.study?.state === "done" && state !== "done" || now.learned !== learned && !now.running;
    state = now.study?.state; learned = now.learned;
    if (done && !changed()) return automationPage(id);
    drawLive();
  });
}
