"use strict";
/* The library: prompts, assistants and notes. And the list that opens when you type / in the message box. */

$("#openLibrary").onclick = () => libraryModal();
const LIBRARY = {
  prompts: { name: "Prompts", one: "prompt", add: "New prompt", none: "No prompts yet. A prompt is a text you use again and again.", help: "Type / and its name in the message box. Words in {{double brackets}} are asked for each time." },
  assistants: { name: "Assistants", one: "assistant", add: "New assistant", none: "No assistants yet. An assistant has its own instructions, and its own model if you like.", help: "Start a chat with it, and it follows its instructions." },
  notes: { name: "Notes", one: "note", add: "New note", none: "No notes yet.", help: "The assistant can read your notes in every chat, and writes one when you ask." },
};
function libraryModal(kind = "prompts") {
  const L = LIBRARY[kind], box = el("div", {}, el("p", { class: "muted" }, "Loading…"));
  const use = { prompts: ["Use", x => { closeModal(); usePrompt(x.id); }], assistants: ["Start a chat", x => startAssistant(x)] }[kind];
  modal([modalHead("Library"), el("div", { class: "m-body" }, el("div", { class: "m-nav" }, Object.entries(LIBRARY).map(([k, v]) => el("button", { class: k === kind ? "active" : "", onclick: () => libraryModal(k) }, v.name))),
    el("div", { class: "m-content" }, note(L.help), box)), el("div", { class: "m-foot" }, el("button", { class: "btn primary", onclick: () => libraryForm(kind) }, L.add))]);
  api(`/library/${kind}`).then(all => {
    box.textContent = "";
    if (!all.length) box.append(el("p", { class: "muted" }, L.none));
    box.append(...all.map(x => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, x.name), el("span", { class: "grow" }),
      use ? el("button", { class: "btn sm primary", onclick: () => use[1](x) }, use[0]) : null, el("button", { class: "btn sm", onclick: () => libraryForm(kind, x) }, kind === "notes" ? "Open" : "Edit")),
      el("div", { class: "muted clip2" }, x.about || x.text || x.instructions || ""))));
  }, e => { box.textContent = e.message; });
}
function libraryForm(kind, x) {
  const L = LIBRARY[kind], big = kind === "assistants" ? "instructions" : "text";
  const name = el("input", { type: "text", value: x?.name || "", maxlength: kind === "notes" ? 100 : 60 });
  const text = el("textarea", { style: `min-height:${kind === "notes" ? 300 : 170}px`, placeholder: { prompts: "Write a friendly email to {{who}} about {{what}}.", assistants: "You are a patient maths teacher. Never give the answer at once…", notes: "" }[kind] }, x?.[big] || "");
  const about = el("input", { type: "text", value: x?.about || "", maxlength: 200, placeholder: "Helps with homework" });
  const model = kind === "assistants" ? modelPick(x?.provider || undefined, x?.model) : null;
  if (model) { model.prepend(el("option", { value: "" }, "The default model")); if (!x?.model) model.value = ""; }
  const save = el("button", { class: "btn primary" }, "Save");
  save.onclick = async () => {
    save.disabled = true;
    const [provider, m] = (model?.value || "\n").split("\n");
    try { await api(`/library/${kind}` + (x ? `/${x.id}` : ""), { method: x ? "PUT" : "POST", body: { name: name.value, [big]: text.value, about: about.value, provider, model: m } }); await refreshState(); libraryModal(kind); } catch (e) { toast(e.message, true); save.disabled = false; }
  };
  modal([modalHead(x ? x.name : L.add), el("div", { class: "m-content" }, field("Name", name), kind === "assistants" ? field("What it is for (optional)", about) : null, field({ prompts: "Text", assistants: "Instructions", notes: "Note" }[kind], text, L.help), model ? field("Model", model) : null),
    el("div", { class: "m-foot" }, x ? el("button", { class: "btn", onclick: async () => { if (!await ask({ title: `Delete “${x.name}”?`, text: "This can't be undone.", ok: "Delete", danger: true })) return; try { await api(`/library/${kind}/${x.id}`, { method: "DELETE" }); await refreshState(); libraryModal(kind); } catch (e) { toast(e.message, true); } } }, "Delete") : null,
      el("span", { class: "grow" }), el("button", { class: "btn", onclick: () => libraryModal(kind) }, "Back"), save)]);
  if (!x && !touch) name.focus();
}
function startAssistant(x) {
  closeModal(); goHome(); S.draft.assistant = x.id;
  if (x.model) Object.assign(S.draft, { provider: x.provider, model: x.model });
  renderComposer(); drawDraft();
}
async function usePrompt(id) {
  let p;
  try { p = await api(`/library/prompts/${id}`); } catch (e) { return toast(e.message, true); }
  const put = text => { input.value = text; autosize(); updateSend(); if (!touch) input.focus(); };
  const holes = [...new Set([...p.text.matchAll(/\{\{\s*([^{}\n]{1,60}?)\s*\}\}/g)].map(m => m[1]))];
  if (!holes.length) return put(p.text);
  const fill = holes.map(h => [h, el("textarea", { rows: 1, style: "min-height:40px" })]);
  modal([modalHead(p.name), el("div", { class: "m-content" }, fill.map(([h, f]) => field(h, f))), el("div", { class: "m-foot" }, el("button", { class: "btn primary", onclick: () => {
    const value = Object.fromEntries(fill.map(([h, f]) => [h, f.value.trim()]));
    closeModal(); put(p.text.replace(/\{\{\s*([^{}\n]{1,60}?)\s*\}\}/g, (_, h) => value[h]));
  } }, "Put it in the message box"))], true);
  fill[0][1].focus();
}

// ------------------------------------------------------------------ typing /
let slashAt = 0;
function slashFor() {
  const m = /^\/([^\n]*)$/.exec(input.value), box = $("#slash");
  const q = m?.[1].toLowerCase(), hits = m ? [...(S.chat && "compact".startsWith(q) ? [{ name: "compact", text: "Summarise this chat to make room", act: () => { input.value = "/compact"; send(); } }] : []),
    ...(S.state?.library.prompts || []).filter(p => p.name.toLowerCase().includes(q)).map(p => ({ name: p.name, text: p.text, act: () => { input.value = ""; usePrompt(p.id); } }))].slice(0, 8) : [];
  slashAt = Math.min(slashAt, Math.max(0, hits.length - 1));
  box.textContent = ""; box.classList.toggle("hidden", !hits.length);
  hits.forEach((h, i) => box.append(el("button", { class: "mi" + (i === slashAt ? " sel" : ""), onmousedown: e => { e.preventDefault(); box.classList.add("hidden"); h.act(); } }, h.name, el("span", { class: "sub-t" }, h.text))));
  return hits;
}
input.addEventListener("input", () => { slashAt = 0; slashFor(); });
input.addEventListener("blur", () => $("#slash").classList.add("hidden"));
input.addEventListener("keydown", e => {                     // before the message box sends it
  if ($("#slash").classList.contains("hidden") || e.isComposing) return;
  const hits = slashFor(), move = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (!hits.length || input.value === "/compact") return;
  if (move) slashAt = (slashAt + move + hits.length) % hits.length;
  else if (e.key === "Enter" || e.key === "Tab") { $("#slash").classList.add("hidden"); hits[slashAt].act(); }
  else if (e.key === "Escape") $("#slash").classList.add("hidden");
  else return;
  e.preventDefault(); e.stopImmediatePropagation(); if (move) slashFor();
}, true);
