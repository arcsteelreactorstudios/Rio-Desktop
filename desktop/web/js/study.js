"use strict";
/* Study: flashcards, quizzes, mind maps, study guides and spoken conversations, made from knowledge or a text. */

$("#openStudy").onclick = () => studyModal();
const STUDY = { cards: ["Flashcards", "They come back after days, as long as you know them."], quiz: ["Quiz", "Questions with four answers."], map: ["Mind map", "The subject at a glance."], guide: ["Study guide", "The key ideas, terms and mistakes."], talk: ["Conversation", "Two voices explain it to you. Needs the voices of voice mode."] };
const studyState = s => [STUDY[s.kind][0], { waiting: "waiting", working: s.doing || "being made", stopped: s.problem || "stopped" }[s.state] || (s.kind === "cards" ? (s.due ? `${s.due} to go through now` : "nothing due now") : s.kind === "quiz" && s.score ? `last time ${s.score[0]} of ${s.score[1]} right` : "")].filter(Boolean).join(" · ");

function studyModal() {
  const box = el("div", {});
  const draw = () => {
    box.textContent = "";
    if (!S.state.study.length) box.append(el("p", { class: "muted" }, "Nothing here yet. Choose something from your knowledge, or paste a text, and RioFlow makes learning material from it."));
    box.append(...S.state.study.map(s => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, s.title), el("span", { class: "grow" }), el("button", { class: "btn sm" + (s.due ? " primary" : ""), onclick: () => studyPage(s.id) }, "Open")), el("div", { class: "muted" }, studyState(s)))));
  };
  modal([modalHead("Study"), el("div", { class: "m-content" }, box), el("div", { class: "m-foot" }, el("button", { class: "btn primary", onclick: newStudy }, "Make something"))]);
  draw(); followState(box, () => JSON.stringify(S.state.study), draw);
}
function newStudy() {
  const kind = el("select", {}, Object.entries(STUDY).map(([k, [n]]) => el("option", { value: k }, n))), what = el("div", { class: "help" });
  const stack = el("select", {}, el("option", { value: "" }, "A text I paste"), S.state.knowledge.map(k => el("option", { value: k.id }, k.title)));
  const text = el("textarea", { style: "min-height:150px" }), title = el("input", { type: "text", maxlength: 80 }), many = el("input", { type: "number", min: 3, max: 60, placeholder: "automatic" }), model = modelPick();
  const words = field("Text", text), number = field("How many", many), go = el("button", { class: "btn primary" }, "Make it");
  const sync = () => { what.textContent = STUDY[kind.value][1]; words.classList.toggle("hidden", !!stack.value); number.classList.toggle("hidden", !["cards", "quiz", "talk"].includes(kind.value)); };
  kind.onchange = stack.onchange = sync; sync();
  go.onclick = async () => {
    go.disabled = true; const [provider, m] = model.value.split("\n");
    try { const s = await api("/study", { method: "POST", body: { kind: kind.value, stack: stack.value, text: text.value, title: title.value, many: +many.value || 0, provider, model: m } }); await refreshState(); studyPage(s.id); } catch (e) { toast(e.message, true); go.disabled = false; }
  };
  modal([modalHead("Make something to study"), el("div", { class: "m-content" }, field("What", el("div", {}, kind, what)), field("From", stack), words, field("Name (optional)", title), number, field("Model", model)),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: studyModal }, "Back"), go)], true);
}
async function studyPage(id) {
  let s; try { s = await api(`/study/${id}`); } catch (e) { return toast(e.message, true); }
  const box = el("div", { class: "m-content" }), act = (path, after) => async () => { try { await api(`/study/${id}${path}`, { method: "POST" }); await refreshState(); after(); } catch (e) { toast(e.message, true); } };
  const making = ["waiting", "working"].includes(s.state);
  modal([modalHead(s.title), box, el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: async () => { if (!await ask({ title: `Delete “${s.title}”?`, ok: "Delete", danger: true })) return; try { await api(`/study/${id}`, { method: "DELETE" }); await refreshState(); studyModal(); } catch (e) { toast(e.message, true); } } }, "Delete"),
    making ? el("button", { class: "btn", onclick: act("/stop", () => studyPage(id)) }, "Stop") : el("button", { class: "btn", onclick: act("/again", () => studyPage(id)) }, "Make it again"), el("span", { class: "grow" }), el("button", { class: "btn", onclick: studyModal }, "Back"))]);
  if (making) {
    const line = el("p", { class: "muted" }, studyState(s)); box.append(line);
    return followState(line, () => { const n = S.state.study.find(x => x.id === id); return n ? n.state + n.doing : ""; }, () => studyPage(id));
  }
  if (s.state === "stopped") return box.append(el("p", {}, s.problem || "It was stopped."));
  if (s.note) box.append(note(s.note));
  ({ cards: studyCards, quiz: studyQuiz, map: (b, x) => b.append(el("div", { class: "mind" }, mindBranch(x.tree))), guide: (b, x) => b.append(el("div", { class: "md", html: md(x.text) })), talk: studyTalk })[s.kind](box, s);
}
function studyCards(box, s) {
  const now = Date.now() / 1000, todo = s.cards.map((c, i) => [c, i]).filter(([c]) => c.due <= now), stage = el("div", {}); let known = 0, all = todo.length;
  const next = () => {
    stage.textContent = ""; refreshState();
    if (!todo.length) return stage.append(el("div", { class: "s-card" }, all ? `Done. You knew ${known} of ${all} at once.` : `Nothing is due now. The next card comes on ${new Date(Math.min(...s.cards.map(c => c.due)) * 1000).toLocaleDateString()}.`));
    const [card, i] = todo[0], back = el("div", { class: "s-back hidden" }, card.back);
    const say = (yes, t) => el("button", { class: "btn" + (yes ? " primary" : ""), onclick: async () => {
      try { await api(`/study/${s.id}/card`, { method: "POST", body: { card: i, known: yes } }); } catch (e) { return toast(e.message, true); }
      todo.shift(); if (yes) { if (!card.missed) known++; } else { card.missed = true; todo.push([card, i]); }
      next();
    } }, t);
    const show = el("button", { class: "btn primary", onclick: () => { back.classList.remove("hidden"); show.replaceWith(say(false, "Didn't know it"), say(true, "Knew it")); } }, "Show the answer");
    stage.append(el("div", { class: "muted small" }, `${todo.length} to go`), el("div", { class: "s-card" }, el("div", {}, card.front), back), el("div", { class: "s-act" }, show));
  };
  box.append(stage, el("details", { style: "margin-top:16px" }, el("summary", {}, `All ${s.cards.length} cards`), s.cards.map(c => el("div", { class: "card" }, el("b", {}, c.front), el("div", { class: "muted" }, c.back)))));
  next();
}
function studyQuiz(box, s) {
  let at = 0, right = 0; const stage = el("div", {}); box.append(stage);
  const next = () => {
    stage.textContent = "";
    if (at === s.questions.length) {
      api(`/study/${s.id}/score`, { method: "POST", body: { right, of: at } }).then(refreshState, e => toast(e.message, true));
      return stage.append(el("div", { class: "s-card" }, `${right} of ${at} right`), el("div", { class: "s-act" }, el("button", { class: "btn primary", onclick: () => { at = right = 0; next(); } }, "Once more")));
    }
    const q = s.questions[at], why = el("div", { class: "s-why" });
    const buttons = q.answers.map((a, i) => el("button", { class: "s-answer", onclick: () => {
      buttons.forEach((b, k) => { b.disabled = true; if (k === q.right) b.classList.add("right"); else if (k === i) b.classList.add("wrong"); });
      if (i === q.right) right++; at++;
      why.append(el("p", {}, el("b", {}, i === q.right ? "Right. " : "Not quite. "), q.why), el("button", { class: "btn primary", onclick: next }, at === s.questions.length ? "See the result" : "Next"));
    } }, a));
    stage.append(el("div", { class: "muted small" }, `Question ${at + 1} of ${s.questions.length}`), el("div", { class: "s-q" }, q.question), ...buttons, why);
  };
  next();
}
const mindBranch = n => n.branches?.length ? el("details", { open: true }, el("summary", {}, n.name), el("div", {}, n.branches.map(mindBranch))) : el("div", { class: "leaf" }, n.name);
function studyTalk(box, s) {
  box.append(el("audio", { controls: "", preload: "metadata", style: "width:100%", src: `/api/study/${s.id}/sound?t=${encodeURIComponent(TOKEN)}` }), el("div", { class: "s-talk" }, s.turns.map(t => el("p", { class: "is-" + t.who }, t.says))));
}
