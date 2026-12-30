"use strict";
/* One question to 2 to 4 models, their answers side by side. */

function compareModal() {
  const text = el("textarea", { style: "min-height:80px", placeholder: "What do you want to ask?" }, input.value), rows = el("div", {}), out = el("div", { class: "cmp" });
  const go = el("button", { class: "btn primary" }, "Ask them"), stop = el("button", { class: "btn hidden", onclick: () => job && api(`/compare/${job.id}/stop`, { method: "POST" }).catch(() => { }) }, "Stop");
  let job = null, timer = 0;
  const add = (effort = "medium") => {
    if (rows.children.length >= 4) return;
    const eff = el("select", { "aria-label": "Effort" }, Object.entries(EFFORT_INFO).map(([k, [n]]) => el("option", { value: k, selected: k === effort }, n)));
    const row = el("div", { class: "cmp-row" }, modelPick(), eff, el("button", { class: "icon-btn", title: "Leave out", onclick: () => rows.children.length > 2 && row.remove() }, icon("i-close", "ic sm")));
    rows.append(row);
  };
  add("low"); add("high");
  const others = S.state.providers.flatMap(p => (p.models || []).filter(m => !isDefault(p, m)).map(m => `${p.id}\n${m}`));
  if (others.length) $("select", rows.children[1]).value = others[0];
  const draw = () => {
    out.textContent = "";
    out.append(...job.answers.map((a, i) => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, modelName(a)), el("span", { class: "muted small" }, `${EFFORT_INFO[a.effort][0]}${a.took ? ` · ${Math.round(a.took)} s` : ""}`)),
      a.state === "failed" ? el("div", { class: "muted" }, a.problem) : el("div", { class: "md" + (a.state === "writing" ? " cursor" : ""), html: md(a.text || (a.state === "waiting" ? "Waiting for its turn…" : "")) }),
      a.state === "ready" && a.text ? el("button", { class: "btn sm", onclick: async () => { try { const c = await api(`/compare/${job.id}/pick`, { method: "POST", body: { which: i } }); closeModal(); await refreshState(); openChat(c.id); } catch (e) { toast(e.message, true); } } }, "Go on with this one") : null)));
    stop.classList.toggle("hidden", !job.busy); go.disabled = job.busy;
  };
  const follow = async () => {
    if (!out.isConnected) { if (job.busy) api(`/compare/${job.id}/stop`, { method: "POST" }).catch(() => { }); return; }       // closed: nobody reads it
    try { job = await api(`/compare/${job.id}`); draw(); } catch (e) { go.disabled = false; return toast(e.message, true); }
    if (job.busy) timer = setTimeout(follow, 700);
  };
  go.onclick = async () => {
    clearTimeout(timer); go.disabled = true;
    try {
      job = await api("/compare", { method: "POST", body: { text: text.value, models: [...rows.children].map(r => { const [m, e] = $$("select", r), [provider, model] = m.value.split("\n"); return { provider, model, effort: e.value }; }) } });
      draw(); follow();
    } catch (e) { toast(e.message, true); go.disabled = false; }
  };
  modal([modalHead("Compare models"), el("div", { class: "m-content" }, field("Question", text), field("Models", el("div", {}, rows, el("button", { class: "btn sm", onclick: () => add() }, "Add one")),
    "Only one model of this PC can take part, because two don't fit on the graphics card. It can take part twice, with another effort. They answer without tools."), out), el("div", { class: "m-foot" }, stop, go)]);
  $("#modalCard").classList.add("wide");
}
