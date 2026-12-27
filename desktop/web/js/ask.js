"use strict";
/* RioFlow asks you: the form with questions, and the next-step box under a finished reply. */

// ------------------------------------------------------------------ the question form
function questionCard(ev) {
  const card = Object.values(S.cards).filter(c => c.name === "AskUserQuestion" && c.state === "running").pop();
  if (card) setState(card, "wait");
  const qs = ev.questions;
  const picks = S.picks[ev.approval_id] ||= { at: 0, chosen: qs.map(() => []), own: qs.map(() => "") };
  const answer = i => [...picks.chosen[i], picks.own[i].trim()].filter(Boolean);
  const box = el("div", { class: "approval", "data-aid": ev.approval_id });
  box._question = true; box._call = card?.id;
  const body = el("div", { class: "ap-card" });
  box.append(el("div", { class: "needs" }, el("span", { class: "pulse" }), qs.length > 1 ? `RioFlow has ${qs.length} questions for you` : "RioFlow has a question for you"), body);

  async function finish(decision) {
    $$("button, input", box).forEach(b => (b.disabled = true));
    try { await api(`/chats/${S.chat.id}/approvals/${ev.approval_id}`, { method: "POST", body: { decision, answers: qs.map((_, i) => answer(i)) } }); }
    catch (e) { toast(e.message, true); draw(); }
  }
  function go(i) { picks.at = i; draw(); }
  const missing = i => { const open = qs.map((_, k) => k).filter(k => k !== i && !answer(k).length); return open.find(k => k > i) ?? open[0]; };
  function next() {
    if (!answer(picks.at).length) return;
    const k = missing(picks.at);
    if (k === undefined) finish("answer"); else go(k);
  }
  function draw() {
    const i = picks.at, q = qs[i];
    const main = el("button", { class: "btn primary", onclick: next });
    const label = () => { main.disabled = !answer(i).length; main.textContent = missing(i) === undefined ? "Send answers" : "Next"; };
    const own = el("input", { class: "ask-in q-own", type: "text", placeholder: q.options.length ? "Or type your own answer" : "Type your answer", value: picks.own[i], "aria-label": "Your own answer" });
    own.addEventListener("input", () => {
      picks.own[i] = own.value;
      if (!q.multiSelect && own.value.trim() && picks.chosen[i].length) { picks.chosen[i] = []; $$(".q-opt", body).forEach(mark); }
      label();
    });
    own.addEventListener("keydown", e => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); next(); } });
    const mark = b => { const on = picks.chosen[i].includes(b._label); b.classList.toggle("on", on); b.setAttribute("aria-checked", on); };
    const options = q.options.map(o => {
      const b = el("button", { class: "q-opt" + (q.multiSelect ? " many" : ""), role: q.multiSelect ? "checkbox" : "radio" }, el("span", { class: "q-mark" }),
        el("span", {}, el("span", { class: "q-label" }, o.label), o.description && el("span", { class: "q-desc" }, o.description)));
      b._label = o.label; mark(b);
      b.onclick = () => {
        const had = picks.chosen[i].includes(o.label);
        if (q.multiSelect) picks.chosen[i] = had ? picks.chosen[i].filter(x => x !== o.label) : [...picks.chosen[i], o.label];
        else { picks.chosen[i] = [o.label]; picks.own[i] = own.value = ""; }
        $$(".q-opt", body).forEach(mark); label();
        if (!q.multiSelect && missing(i) !== undefined) next();        // one click is the answer: on to the next question
      };
      return b;
    });
    body.textContent = "";
    if (qs.length > 1) body.append(el("div", { class: "q-tabs" }, qs.map((x, k) =>
      el("button", { class: "q-tab" + (k === i ? " sel" : "") + (answer(k).length ? " done" : ""), "aria-current": k === i ? "step" : null, onclick: () => go(k) }, x.header || `Question ${k + 1}`))));
    body.append(el("div", { class: "ap-title" }, q.question), q.multiSelect ? el("div", { class: "ap-hint" }, "Choose as many as you like.") : "",
      el("div", { class: "q-opts", role: q.multiSelect ? "group" : "radiogroup", "aria-label": q.question }, options), own,
      el("div", { class: "acts" }, el("button", { class: "btn", onclick: () => finish("deny") }, qs.length > 1 ? "Skip all" : "Skip"),
        i > 0 && el("button", { class: "btn", onclick: () => go(i - 1) }, "Back"), main));
    label();
  }
  draw();
  (S.aiBody || lastAiBody()).append(box);
  scrollEnd();
}
// what you answered stays readable in the chat
function answersBlock(card, result) {
  let r; try { r = JSON.parse(result); } catch { return; }
  if (!r.answers) return;
  card.g.after(el("div", { class: "answers" }, r.answers.map(a => el("div", {}, el("span", { class: "q" }, a.question), el("span", { class: "a" }, a.answer)))));
}

// ------------------------------------------------------------------ the next-step box
function renderNext() {
  const box = $("#nextStep"), n = !S.running && S.chat?.next;
  box.textContent = ""; box.classList.toggle("hidden", !n);
  if (!n) return;
  box.append(el("div", { class: "next-top" }, el("div", { class: "next-recap" }, n.recap),
    el("button", { class: "icon-btn", title: "Close", onclick: closeNext }, icon("i-close", "ic sm"))));
  if (n.question) box.append(el("div", { class: "next-q" }, n.question));
  if (n.options.length) box.append(el("div", { class: "next-acts" }, n.options.map((o, i) =>
    el("button", { class: "btn" + (i ? "" : " primary"), onclick: () => say(o) }, o, !i && !touch && el("kbd", {}, "Ctrl ⏎")))));
}
async function closeNext() {
  const id = S.chat.id;
  S.chat.next = null; renderNext();
  await api(`/chats/${id}`, { method: "PATCH", body: { next: null } }).catch(e => toast(e.message, true));
}
document.addEventListener("keydown", e => {
  if (e.key !== "Enter" || !e.ctrlKey || input.value.trim() || S.attachments.length || !$("#modal").classList.contains("hidden")) return;
  const first = $("#nextStep:not(.hidden) .next-acts .btn");
  if (first) { e.preventDefault(); e.stopPropagation(); first.click(); }
}, true);                                                  // before the message box sends and empties itself
