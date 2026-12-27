"use strict";
/* The first meeting: the assistant introduces itself, and you say who it should be and how it should work.
   It covers the app until it is finished or skipped; Settings > Identity changes one answer or starts it again. */

const showAnswer = t => t.split("; ").join(", ");
/** only: change just this answer, then close. */
async function meet(only = "") {
  let m = await api("/identity"), step = null, busy = false;
  const talk = el("div", { class: "meet-talk", "aria-live": "polite" });
  const reply = el("div", { class: "meet-reply" });
  const bar = el("div", { class: "meet-bar", role: "progressbar", "aria-label": "Getting to know each other", "aria-valuemin": 0, "aria-valuemax": m.steps.length });
  const back = el("button", { class: "btn sm", onclick: () => { const k = step === "finish" ? m.steps.length : m.steps.findIndex(s => s.id === step); if (k > 0) question(m.steps[k - 1].id); } }, "Back");
  const leave = el("button", { class: "btn sm", onclick: () => only ? close() : skip() }, only ? "Cancel" : "Skip for now");
  const strip = el("div", { class: "runtime-note meet-get hidden" });
  const page = el("div", { class: "meet", role: "dialog", "aria-modal": "true", "aria-label": "Meet your assistant" },
    el("header", { class: "meet-top" }, icon("rio-logo", "meet-logo"), bar, back, leave), only ? null : strip, talk, reply);
  const close = () => { page.remove(); $("#app").inert = false; };
  const at = id => m.steps.find(s => s.id === id);

  const says = text => { const b = el("div", { class: "body md" }); b.innerHTML = md(text); return el("div", { class: "msg-ai" }, icon("rio-logo", "who"), b); };
  const you = s => el("div", { class: "msg-user" }, el("button", { class: "bubble meet-said", title: "Change this answer", onclick: () => !busy && question(s.id) },
    s.skipped ? "Skipped" : showAnswer(s.answer), icon("i-pen", "ic sm")));
  const runs = () => !m.model ? "I don't have a model to think with yet; you can choose one later" : getting(S.state.default_model) ? `My model, **${m.model}**, is still downloading, so let's use the time` : `I'm running on **${m.model}** in the RioFlow app`;
  const hello = () => `Hello! It looks like this is our first time meeting. ${runs()}. I don't have a name of my own yet, so before we get started I'd like to get a few things sorted out.\n\nFirst: what would you like to call me?`;
  const again = () => `Hello again! ${runs()}. Let's go over who I am. Your earlier answers are filled in: keep them or change them.\n\nWhat would you like to call me?`;
  const opening = s => s.id !== m.steps[0].id ? s.ask : at("ai_name").answer ? again() : hello();
  const down = () => talk.scrollTo({ top: talk.scrollHeight, behavior: "smooth" });

  function draw() {
    const place = m.at === "finish" || m.at === "done" ? m.steps.length : m.steps.findIndex(s => s.id === m.at);
    bar.textContent = ""; bar.setAttribute("aria-valuenow", place);
    bar.append(...m.steps.map((s, i) => el("i", { class: i < place ? "done" : i === place ? "now" : "", title: s.title })));
    bar.classList.toggle("hidden", !!only); back.classList.toggle("hidden", !!only || step === m.steps[0].id);
  }
  /** Ask one question. text: the assistant's own way of asking it. */
  function question(id, text = "") {
    step = id; draw(); leave.classList.remove("hidden");
    const s = at(id);
    talk.append(says(text || (m.at === id && !only ? opening(s) : s.ask)));
    form(s); down();
  }
  function form(s) {
    const had = s.answer ? (s.many ? s.answer.split("; ") : [s.answer]) : [];
    const chosen = new Set(had.filter(a => s.options.includes(a)));
    const own = s.strict ? null : el(s.id === "about" ? "textarea" : "input", { class: "ask-in", maxlength: s.name ? 80 : 1000, rows: 3, autocomplete: "off",
      placeholder: s.options.length ? "Or say it your way" : "Type here", "aria-label": s.ask });
    if (own) own.value = had.filter(a => !s.options.includes(a)).join("; ");
    const send = el("button", { class: "btn primary", onclick: () => answer(s, value()) }, only ? "Save" : "Continue");
    const value = () => [...chosen, own?.value.trim()].filter(Boolean);
    const check = () => { send.disabled = !value().length; };
    const chips = s.options.map(o => {
      const b = el("button", { class: "chip", role: s.many ? "checkbox" : "radio", onclick: () => {
        if (s.many) chosen.has(o) ? chosen.delete(o) : chosen.add(o);
        else { chosen.clear(); chosen.add(o); if (own) own.value = ""; }
        mark(); check();
      } }, o);
      b._o = o; return b;
    });
    const mark = () => chips.forEach(b => { b.classList.toggle("on", chosen.has(b._o)); b.setAttribute("aria-checked", chosen.has(b._o)); });
    if (own) {
      own.oninput = () => { if (!s.many && own.value.trim()) { chosen.clear(); mark(); } check(); };
      own.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !send.disabled) { e.preventDefault(); send.click(); } };
    }
    reply.textContent = "";
    if (chips.length) reply.append(el("div", { class: "chips", role: s.many ? "group" : "radiogroup", "aria-label": s.ask }, chips));
    reply.append(el("div", { class: "meet-send" }, own || el("span", { class: "grow" }), only || s.strict ? null : el("button", { class: "btn", onclick: () => answer(s, null) }, "Skip this one"), send));
    mark(); check();
    if (!touch) (own || chips[0]).focus();
  }
  async function answer(s, value) {
    if (busy) return;
    busy = true; $$("button, input, textarea", reply).forEach(b => (b.disabled = true)); back.disabled = true;
    const said = value?.join("; ");
    const mine = you({ id: s.id, answer: said, skipped: value === null });
    const dots = el("div", { class: "msg-ai" }, icon("rio-logo", "who"), el("div", { class: "body thinking" }, el("i"), el("i"), el("i")));
    talk.append(mine, dots); down();
    try {
      m = await api("/identity/answer", { method: "POST", body: { step: s.id, answer: value } });
      dots.remove(); busy = back.disabled = false;
      if (value) $(".bubble", mine).firstChild.textContent = showAnswer(at(s.id).answer);      // "call me Sam" was understood as Sam
      if (only) { close(); await refreshState(); toast("Saved"); return openSettings("identity"); }
      if (m.at === "finish") finish(m.reply); else question(m.at, m.reply);
    } catch (e) {
      dots.remove(); mine.remove(); busy = back.disabled = false; toast(e.message, true); form(s);
      if (value) { const f = $(".ask-in", reply); if (f) { f.value = value.filter(v => !s.options.includes(v)).join("; "); f.oninput(); } }
    }
  }
  function finish(text) {
    step = "finish"; draw(); leave.classList.add("hidden");
    talk.append(says(text));
    reply.textContent = "";
    reply.append(el("p", { class: "muted" }, "Click any of your answers above to change it. It's all in Settings > Identity too."),
      el("div", { class: "meet-send" }, el("span", { class: "grow" }), el("button", { class: "btn primary", onclick: () => end() }, "Let's get started")));
    down(); $(".primary", reply).focus();
  }
  async function end() {
    try { await api("/identity/introduction", { method: "POST", body: { at: "done" } }); } catch (e) { return toast(e.message, true); }
    close(); await refreshState(); afterMeeting(); if (!touch) input.focus();
  }
  async function skip() {
    if (await ask({ title: "Skip the introduction?", text: "What you've answered so far is kept. You can finish it later in Settings > Identity.", ok: "Skip" })) end();
  }

  $(".meet")?.remove(); closeModal();
  $("#app").inert = true; document.body.append(page);
  if (only) return question(only);
  if (getting(S.state.default_model)) fillGetting(strip, S.state.default_model);
  // coming back halfway: what was said before, then the question it stopped at
  for (const s of m.steps.slice(0, m.at === "finish" ? m.steps.length : m.steps.findIndex(x => x.id === m.at)))
    talk.append(says(opening(s)), you({ ...s, skipped: !s.answer }));
  if (m.at === "finish") finish(m.reply); else question(m.at);
}
function afterMeeting() {                                      // KaliBridge was ticked in the installer: open its setup once
  if (!S.state.settings.kalibridge_offer) return;
  api("/settings", { method: "PATCH", body: { kalibridge_offer: false } }).catch(() => { });
  if (!S.state.kalibridge.setup) kaliModal();
}

// ------------------------------------------------------------------ Settings > Identity
async function sIdentity(c) {
  const m = await api("/identity");
  if ($(".m-nav .active")?.dataset.k !== "identity") return;   // another section was opened meanwhile
  c.append(el("p", { class: "muted", style: "margin-top:0" }, "Who your assistant is. It stays the same whichever model you use."),
    el("div", { class: "id-rows" }, m.steps.map(s => el("button", { class: "id-row", onclick: () => meet(s.id) },
      el("span", { class: "id-t" }, s.title), el("span", { class: "id-a" + (s.answer ? "" : " none") }, s.answer ? showAnswer(s.answer) : "Not set"), icon("i-pen", "ic sm")))),
    el("button", { class: "btn", onclick: async () => { try { await api("/identity/introduction", { method: "POST", body: { at: "" } }); meet(); } catch (e) { toast(e.message, true); } } }, "Do the introduction again"));
  const boxes = Object.entries(m.files).map(([name, text]) => { const t = el("textarea", { spellcheck: "false", "aria-label": name }); t.value = text; t._name = name; return t; });
  c.append(el("details", { class: "add-provider", style: "margin-top:16px" }, el("summary", {}, "Edit the files"),
    el("p", { class: "muted", style: "font-size:12.5px" }, `Every model reads these at the start of each reply. They are in ${m.folder}, next to MEMORY.md, which holds what it remembers. They can't change what needs your approval.`),
    boxes.map(t => field(t._name, t)),
    el("button", { class: "btn primary", onclick: async () => {
      try { await api("/identity", { method: "PATCH", body: Object.fromEntries(boxes.map(t => [t._name, t.value])) }); await refreshState(); toast("Saved"); openSettings("identity"); } catch (e) { toast(e.message, true); }
    } }, "Save files")));
}
