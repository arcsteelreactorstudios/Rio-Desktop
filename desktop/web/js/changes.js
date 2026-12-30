"use strict";
/* What changed in a project that uses git: look, commit, have it reviewed, or work on a copy. */

async function changesModal(cwd) {
  const box = el("div", { class: "m-content" }, el("p", { class: "muted" }, "Looking…")), foot = el("div", { class: "m-foot" });
  modal([modalHead("Changes"), box, foot]); $("#modalCard").classList.add("wide");
  let r; try { r = await api("/changes", { method: "POST", body: { cwd } }); } catch (e) { box.textContent = ""; return box.append(el("p", {}, e.message)); }
  const ticks = new Map(r.files.map(f => [f.path, true])), message = el("input", { type: "text", placeholder: "What you changed", maxlength: 500 });
  const row = f => {
    const tick = el("input", { type: "checkbox", "aria-label": `Commit ${f.path}` }), view = el("div", { class: "ch-diff" }); tick.checked = true; tick.onchange = () => ticks.set(f.path, tick.checked);
    const d = el("details", { class: "card ch-file" }, el("summary", {}, el("span", { class: "nm" }, f.path), el("span", { class: "muted small" }, f.how), f.added ? el("span", { class: "plus" }, `+${f.added}`) : null, f.removed ? el("span", { class: "minus" }, `−${f.removed}`) : null), view);
    d.ontoggle = async () => {
      if (!d.open || view.firstChild) return;
      try { const x = await api("/changes/diff", { method: "POST", body: { cwd, path: f.path } }); view.append(x.diff.includes("@@") ? codeView({ diff: true, detail: x.diff.slice(x.diff.indexOf("@@")) }) : el("p", { class: "muted" }, x.diff.trim() ? "This file can't be shown as text." : "Nothing to show."), x.cut ? el("p", { class: "muted small" }, "It goes on; this is the first part.") : ""); } catch (e) { view.append(e.message); }
    };
    return el("div", { class: "ch-row" }, tick, d);
  };
  box.textContent = "";
  box.append(note(`${r.root}${r.branch ? ` · branch ${r.branch}` : ""}`), ...(r.files.length ? [...r.files.map(row), field("Commit message", message)] : [el("p", {}, "Nothing has changed since the last commit.")]),
    r.log.length ? el("div", {}, smallHead("Last commits"), r.log.map(l => el("div", { class: "muted small" }, `${l.id}  ${l.text}  (${l.when})`))) : "");
  const commit = el("button", { class: "btn primary", onclick: async () => {
    commit.disabled = true;
    try { toast(`Committed as ${(await api("/changes/commit", { method: "POST", body: { cwd, message: message.value, paths: [...ticks].filter(([, on]) => on).map(([p]) => p) } })).id}`); changesModal(cwd); } catch (e) { toast(e.message, true); commit.disabled = false; }
  } }, "Commit");
  foot.append(el("button", { class: "btn", onclick: async () => {
    const name = (await ask({ title: "Work on a copy", text: "RioFlow makes a second folder of this project next to it, on a new branch. Changes that aren't committed stay here.", value: "", hint: "name, such as new-menu", ok: "Make it" }))?.trim(); if (!name) return;
    try { const w = await api("/changes/separate", { method: "POST", body: { cwd, name } }); closeModal(); goHome(); S.draft.cwd = w.cwd; renderComposer(); toast(`Your next chat works in ${base(w.cwd)}, on the branch ${w.branch}`); } catch (e) { toast(e.message, true); }
  } }, "Work on a copy…"), el("span", { class: "grow" }));
  if (r.files.length) foot.append(el("button", { class: "btn", disabled: S.running, onclick: () => { closeModal(); send("Review the changes in this project that aren't committed yet (git status, git diff, and new files). Look for bugs, security problems and things that were forgotten. List what you find with file and line, the most serious first. Don't change anything."); } }, "Review them"), commit);
}
