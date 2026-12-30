"use strict";
/* Plans: big jobs that RioFlow works off task by task. The list, a new one, and one plan with its tasks and results. */

$("#openPlans").onclick = () => plansModal();
const planOf = id => S.state.plans.find(p => p.id === id);
const PLAN_STATE = { planning: "Making the tasks", review: "Ready to start", running: "Working", paused: "Needs you", done: "Finished" };
const TASK_STATE = { waiting: "Waiting", running: "Working", problem: "Being looked at", done: "Done", skipped: "Skipped" };
const planLine = p => [PLAN_STATE[p.state], p.tasks ? `${p.done} of ${plural(p.tasks, "1 task", "tasks")} done` : "", p.state === "running" && p.doing.length ? p.doing.join(", ") : "", p.problem].filter(Boolean).join(". ");

function plansModal() {
  const box = el("div", {});
  const draw = () => {
    box.textContent = "";
    if (!S.state.plans.length) box.append(el("p", { class: "muted" }, "No plans yet. Press New plan and give RioFlow a document that says what you want."));
    box.append(...S.state.plans.map(p => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, p.name), el("span", { class: "grow" }),
      el("button", { class: "btn sm" + (["review", "paused"].includes(p.state) ? " primary" : ""), onclick: () => planPage(p.id) }, "Open")),
      el("div", { class: "muted", style: "margin-top:6px;overflow-wrap:anywhere" }, planLine(p)))));
  };
  modal([modalHead("Plans"), el("div", { class: "m-content" },
    el("p", { class: "muted", style: "margin-top:0" }, "For big jobs. RioFlow splits your plan into tasks, and a new worker does each one. Their results are saved, so it goes on after a crash or a restart."), box),
    el("div", { class: "m-foot" }, el("button", { class: "btn primary", onclick: newPlan }, "New plan"))]);
  draw(); followState(box, () => JSON.stringify(S.state.plans), draw);
}

function newPlan() {
  const text = el("textarea", { style: "min-height:180px", placeholder: "# My project\nWhat it should do, what matters, and how to check that it works…" });
  const file = el("input", { type: "file", accept: ".md,.txt,.markdown" });
  file.onchange = async () => { if (file.files[0]) text.value = await file.files[0].text(); };
  const cwd = el("input", { type: "text", value: S.state.settings.default_cwd, spellcheck: "false", autocapitalize: "off" });
  const pick = window.pywebview?.api?.pick_folder ? el("button", { class: "btn", style: "flex:none", onclick: async () => { cwd.value = await window.pywebview.api.pick_folder(cwd.value) || cwd.value; } }, "Choose…") : null;
  const helper = S.state.settings.helper_model, boss = modelPick(), hand = modelPick(helper?.provider, helper?.model);
  const go = el("button", { class: "btn primary" }, "Make the tasks");
  const chosen = s => { const [provider, model] = s.value.split("\n"); return { provider, model }; };
  go.onclick = async () => {
    if (!text.value.trim()) return toast("Write the plan, or choose a file", true);
    go.disabled = true;
    try {
      const p = await api("/plans", { method: "POST", body: { text: text.value, cwd: cwd.value, coordinator: chosen(boss), worker: chosen(hand) } });
      await refreshState(); planPage(p.id);
    } catch (e) { toast(e.message, true); go.disabled = false; }
  };
  modal([modalHead("New plan"), el("div", { class: "m-content" },
    field("The plan", text, "The more exact it is, the better: the goal, what it must do, and how to check the result."), field("Or a file", file),
    field("Working folder", el("div", { style: "display:flex;gap:8px" }, cwd, pick), "The workers make and change files here."),
    field("Coordinator", boss, "Makes the tasks, decides what to do about problems, and writes the report. Choose a strong model."),
    field("Workers", hand, "Do the tasks. This can be a smaller or cheaper model. Two different models on this PC don't fit on the graphics card together.")),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: plansModal }, "Back"), go)], true);
}

/** The tasks as numbered dots in columns: each one stands right of everything it needs. */
function planGraph(tasks, open) {
  const col = {}, at = {}, rows = [], svg = (tag, attrs, ...kids) => { const n = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); n.append(...kids); return n; };
  for (let round = 0; round < tasks.length; round++) for (const t of tasks) col[t.id] = Math.max(0, ...t.needs.map(n => (col[n] ?? 0) + 1));
  tasks.forEach((t, i) => { const c = col[t.id]; rows[c] = (rows[c] || 0) + 1; at[t.id] = [c, rows[c] - 1, i + 1]; });
  const high = Math.max(...rows), place = id => { const [c, r] = at[id]; return [28 + c * 74, 24 + (r + (high - rows[c]) / 2) * 44]; };
  const g = svg("svg", { width: 56 + (rows.length - 1) * 74, height: 48 + (high - 1) * 44, role: "group", "aria-label": "How the tasks depend on each other" });
  for (const t of tasks) for (const n of t.needs) if (at[n]) { const [x1, y1] = place(n), [x2, y2] = place(t.id); g.append(svg("path", { d: `M${x1 + 15} ${y1}C${x1 + 42} ${y1} ${x2 - 42} ${y2} ${x2 - 15} ${y2}` })); }
  for (const t of tasks) {
    const [x, y] = place(t.id), label = svg("text", { x, y: y + 4 }, String(at[t.id][2]));
    const dot = svg("g", { class: "is-" + t.state, tabindex: 0, role: "button", "aria-label": `${t.title}: ${TASK_STATE[t.state]}` }, svg("title", {}, `${t.title}: ${TASK_STATE[t.state]}`), svg("circle", { cx: x, cy: y, r: 15 }), label);
    dot.onclick = () => open(t.id); dot.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(t.id); } };
    g.append(dot);
  }
  return el("div", { class: "p-graph" }, g);
}

function planPage(id) {
  const box = el("div", {}), foot = el("div", { class: "m-foot" }), opened = new Set();
  const answer = el("textarea", { style: "min-height:70px", "aria-label": "Your answer", placeholder: "What it should do (optional)" });      // kept while the rest is drawn again
  let plan = null, asked = 0;
  const act = f => async e => { const b = e.currentTarget; b.disabled = true; try { await f(); await refreshState(); await load(); } catch (er) { toast(er.message, true); b.disabled = false; } };
  const start = () => api(`/plans/${id}/start`, { method: "POST", body: { answer: answer.value } }).then(() => { answer.value = ""; });
  const show = tid => { opened.add(tid); const d = $(`[data-task="${tid}"]`, box); if (d) { d.open = true; d.scrollIntoView({ block: "center" }); } };
  const list = (name, items) => items?.length ? [el("h4", {}, name), el("ul", {}, items.map(x => el("li", {}, x)))] : null;
  const taskCard = (t, i) => {
    const r = t.result, chat = t.chats.at(-1), live = S.state.chats.some(c => c.id === chat), after = t.needs.map(n => plan.tasks.findIndex(o => o.id === n) + 1).filter(Boolean);
    const d = el("details", { class: `card p-task is-${t.state}`, "data-task": t.id, open: opened.has(t.id) },
      el("summary", {}, el("span", { class: "a-dot" }), el("span", { class: "nm" }, `${i + 1}. ${t.title}`), el("span", { class: "muted" }, TASK_STATE[t.state])),
      el("div", { class: "p-body" },
        after.length ? el("div", { class: "muted" }, `After ${after.join(", ")}`) : null,
        el("p", {}, t.work), t.done_when ? el("p", {}, el("b", {}, "Done when: "), t.done_when) : null,
        r ? [el("h4", {}, t.state === "skipped" ? "Why it was skipped" : "Result"), el("p", {}, r.summary), list("Findings", r.findings), list("Files", r.files), list("Checks", r.checks?.map(c => `${c.passed ? "Passed" : "Failed"}: ${c.what}`))] : null,
        t.notes.length ? list("What happened before", t.notes) : null,
        el("div", { class: "p-act" },
          live ? el("button", { class: "btn sm", onclick: () => { closeModal(); openChat(chat); } }, "Open the worker's chat") : null,
          t.state === "waiting" && plan.state !== "done" ? el("button", { class: "btn sm", onclick: () => editPlanTask(plan, t) }, "Change") : null)));
    d.ontoggle = () => (d.open ? opened.add(t.id) : opened.delete(t.id));
    return d;
  };
  const draw = () => {
    const p = plan, needs = p.state === "paused", card = $(".m-content", $("#modalCard")), top = card?.scrollTop, typing = document.activeElement === answer;
    box.textContent = ""; foot.textContent = "";
    box.append(...[el("div", { class: "muted", role: "status" }, planLine({ ...p, tasks: p.tasks.length, done: p.tasks.filter(t => ["done", "skipped"].includes(t.state)).length, doing: p.tasks.filter(t => t.state === "running").map(t => t.title) })), p.goal ? el("p", {}, p.goal) : null,
      p.question ? el("div", { class: "p-ask" }, p.question) : null, needs ? field("Your answer", answer) : null,
      p.report ? el("div", { class: "card md", html: md(p.report) }) : null,
      p.tasks.length ? planGraph(p.tasks, show) : p.state === "planning" ? el("p", { class: "muted" }, "The coordinator reads your plan. This can take a few minutes on this PC, and you can close this window.") : null,
      ...p.tasks.map(taskCard),
      el("details", { class: "p-doc" }, el("summary", { class: "muted" }, "Your plan"), el("pre", {}, p.source)),
      el("div", { class: "muted small", style: "overflow-wrap:anywhere" }, `Folder: ${p.cwd}. Coordinator: ${modelName(p.coordinator)}. Workers: ${modelName(p.worker)}.`)].filter(Boolean));
    foot.append(...[el("button", { class: "btn", onclick: async () => {
      if (!await ask({ title: `Delete “${p.name}”?`, text: "Its tasks and results are deleted. What the workers made in the folder stays.", ok: "Delete", danger: true })) return planPage(id);
      try { await api(`/plans/${id}`, { method: "DELETE" }); } catch (e) { toast(e.message, true); }
      await refreshState(); plansModal();
    } }, "Delete"), el("span", { class: "grow" }), el("button", { class: "btn", onclick: plansModal }, "All plans"),
      ["planning", "running"].includes(p.state) ? el("button", { class: "btn", onclick: act(() => api(`/plans/${id}/pause`, { method: "POST" })) }, "Pause") : null,
      p.state === "review" ? el("button", { class: "btn primary", onclick: act(start) }, "Start") : null,
      needs ? el("button", { class: "btn primary", onclick: act(start) }, "Continue") : null].filter(Boolean));
    if (card) card.scrollTop = top;
    if (typing) answer.focus();
  };
  const load = async () => {
    const n = ++asked;
    try { const p = await api(`/plans/${id}`); if (n === asked && box.isConnected) { plan = p; draw(); } } catch (e) { if (box.isConnected && !planOf(id)) plansModal(); else toast(e.message, true); }
  };
  modal([modalHead(planOf(id)?.name || "Plan"), el("div", { class: "m-content" }, box), foot]);
  load(); followState(box, () => JSON.stringify([planOf(id), plan?.tasks.map(t => S.state.chats.some(c => c.id === t.chats.at(-1)))]), load);
}

function editPlanTask(plan, t) {
  const title = el("input", { type: "text", value: t.title }), work = el("textarea", { style: "min-height:170px" }, t.work), when = el("textarea", {}, t.done_when);
  modal([modalHead("Change this task"), el("div", { class: "m-content" }, field("Name", title), field("What to do", work, "The worker sees this, the goal, and the results of the tasks before it."), field("Done when", when)),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: () => planPage(plan.id) }, "Cancel"), el("button", { class: "btn primary", onclick: async () => {
      try { await api(`/plans/${plan.id}/tasks/${t.id}`, { method: "PUT", body: { title: title.value, work: work.value, done_when: when.value } }); planPage(plan.id); } catch (e) { toast(e.message, true); }
    } }, "Save"))], true);
}
