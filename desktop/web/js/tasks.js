"use strict";
/* Planned tasks: the list, and the form to add or change one. */

$("#openTasks").onclick = () => tasksModal();
const DAY_NAMES = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
const clock = sec => new Date(sec * 1000).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function tasksModal() {
  const box = el("div", {});
  const act = async (path, method, body, said) => {
    try { await api(path, { method, body }); if (said) toast(said); } catch (e) { toast(e.message, true); }
    await refreshState(); draw();
  };
  const card = t => t.wake ? el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, t.title), el("span", { class: "tag" }, "RioFlow wakes itself"), el("span", { class: "grow" }),
    el("button", { class: "btn sm", onclick: () => act(`/tasks/${t.id}`, "DELETE", undefined, "RioFlow won't go on by itself there") }, "Cancel")),
    el("div", { class: "muted", style: "margin-top:6px" }, `${clock(t.next)}: ${t.prompt}`)) : el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, t.title),
    el("span", { class: "tag " + (t.on ? "ok" : "") }, t.on ? "on" : t.repeat === "once" && t.last ? "done" : "off"), el("span", { class: "grow" }),
    el("button", { class: "btn sm", onclick: () => act(`/tasks/${t.id}/run`, "POST", undefined, "Started") }, "Run now"),
    t.on || t.repeat !== "once" ? el("button", { class: "btn sm", onclick: () => act(`/tasks/${t.id}/switch`, "POST", { on: !t.on }) }, t.on ? "Turn off" : "Turn on") : null,
    el("button", { class: "btn sm", onclick: () => taskForm(t) }, "Edit"),
    el("button", { class: "btn sm", onclick: async () => {
      if (await ask({ title: `Delete “${t.title}”?`, text: "RioFlow stops doing it. The chat with its results stays.", ok: "Delete", danger: true })) act(`/tasks/${t.id}`, "DELETE");
    } }, "Delete")),
    el("div", { class: "muted", style: "margin-top:6px" }, t.when + (t.on && t.next ? `. Next: ${clock(t.next)}` : "") + (t.last ? `. Last: ${clock(t.last)}` : "")),
    t.problem ? el("div", { class: "mcp-err", style: "margin-left:0" }, t.problem) : null,
    t.chat && S.state.chats.some(c => c.id === t.chat) ? el("button", { class: "d-link", style: "margin-top:4px", onclick: () => { closeModal(); openChat(t.chat); } }, "Open its chat") : null);
  const draw = () => {
    box._shown = JSON.stringify(S.state.tasks); box.textContent = "";
    if (!S.state.tasks.length) box.append(el("p", { class: "muted" }, "Nothing planned yet. Add a task here, or tell RioFlow in a chat: “every morning at 8, look up the news about…”"));
    box.append(...S.state.tasks.map(card));
  };
  modal([el("div", { class: "m-head" }, "Scheduled tasks", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))),
    el("div", { class: "m-content" }, el("p", { class: "muted", style: "margin-top:0" }, "RioFlow does these by itself while it is running, also in the background, and while the PC is awake. What it missed while closed, it does once when it opens."), box),
    el("div", { class: "m-foot" }, el("button", { class: "btn primary", onclick: () => taskForm() }, "Add task"))]);
  draw();
  const timer = setInterval(() => {
    if (!box.isConnected || $("#modal").classList.contains("hidden")) return clearInterval(timer);
    if (box._shown !== JSON.stringify(S.state.tasks)) draw();
  }, 1500);
}

function taskForm(t, auto) {                                  // auto: the automation it runs, when it is new
  const soon = new Date(Date.now() + 3600000), two = n => String(n).padStart(2, "0");
  const title = el("input", { type: "text", placeholder: "Morning news", value: t?.title || auto?.title || "" });
  const runs = t?.automation || auto?.id || "";
  const prompt = el("textarea", { style: "min-height:110px", placeholder: "Look up today's news about… and give me the five most important points with links." }, t?.prompt || "");
  const repeat = el("select", {}, Object.entries({ once: "Once", daily: "Every day", weekly: "On certain days", hours: "Every few hours", app: "When a program is opened", folder: "When new files are in a folder" }).map(([k, v]) => el("option", { value: k, selected: (t?.repeat || "daily") === k }, v)));
  const time = el("input", { type: "time", value: t?.time || `${two(soon.getHours())}:00` });
  const date = el("input", { type: "date", value: t?.date || `${soon.getFullYear()}-${two(soon.getMonth() + 1)}-${two(soon.getDate())}` });
  const hours = el("input", { type: "number", min: "0.25", max: "720", step: "0.25", value: t?.every_hours || 3 });
  const app = el("input", { type: "text", value: t?.app || "", placeholder: "steam.exe" });
  const folder = el("input", { type: "text", value: t?.folder || "", placeholder: "C:\\Users\\you\\Downloads", spellcheck: "false" });
  const days = Object.entries(DAY_NAMES).map(([k, v]) => { const c = el("input", { type: "checkbox", value: k }); c.checked = !!t?.days?.includes(k); return el("label", { class: "check day" }, c, v); });
  const code = el("input", { type: "checkbox" }); code.checked = t ? t.mode === "code" : true;
  const cwd = el("input", { type: "text", value: t?.cwd || S.chat?.cwd || S.draft.cwd || "" });
  const place = placePick(t ? t.computer : target().computer); place.onchange = () => { cwd.value = place.value ? "" : S.state.settings.default_cwd; };
  const rows = { place: placeField(place), date: field("Date", date), time: field("Time", time), days: field("Days", el("div", { class: "days" }, days)), hours: field("Hours between", hours, "0.5 is every 30 minutes."), app: field("Program", app, "Its file name. Task Manager > Details shows it."), folder: field("Folder to watch", folder, "RioFlow is told the names of the new files. Give it Code mode if it should do something with them."), cwd: field("Working folder", cwd) };
  const sync = () => {
    const r = repeat.value, on = { date: r === "once", time: !["hours", "app", "folder"].includes(r), app: r === "app", folder: r === "folder", days: r === "weekly", hours: r === "hours", cwd: code.checked && !runs, place: code.checked && !runs };
    for (const k in rows) rows[k].classList.toggle("hidden", !on[k]);
  };
  repeat.onchange = code.onchange = sync; sync();
  const freely = S.state.settings.permission_mode === "auto";
  const go = el("button", { class: "btn primary" }, t ? "Save" : "Add task");
  go.onclick = async () => {
    go.disabled = true;
    const body = { title: title.value, prompt: prompt.value, repeat: repeat.value, time: time.value, date: date.value, days: days.map(d => $("input", d)).filter(c => c.checked).map(c => c.value), every_hours: +hours.value, app: app.value, folder: folder.value.trim(), automation: runs, mode: code.checked ? "code" : "chat", computer: runs ? "" : place.value, cwd: code.checked ? cwd.value.trim() : "" };
    if (!t) Object.assign(body, S.state.default_model);
    try { const r = await api("/tasks" + (t ? `/${t.id}` : ""), { method: t ? "PUT" : "POST", body }); toast(r.when + (r.next ? `. Next: ${clock(r.next)}` : "")); await refreshState(); tasksModal(); }
    catch (e) { toast(e.message, true); go.disabled = false; }
  };
  modal([el("div", { class: "m-head" }, t ? "Edit task" : "New task", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))),
    el("div", { class: "m-content" }, field("Name", title), runs ? field("Anything to add? (optional)", prompt, "It runs the automation as you taught it. This is an extra note for these runs.") : field("What should RioFlow do?", prompt, "Write it completely. RioFlow reads this each time, together with what it did before in the same chat."),
      field("When", repeat), rows.days, rows.date, rows.time, rows.hours, rows.app, rows.folder, runs ? null : el("label", { class: "check", style: "margin:4px 0 12px" }, code, "It may work with files and commands"), rows.place, rows.cwd,
      el("p", { class: "muted small" }, freely ? "Auto-approve is on, so RioFlow runs its commands without asking, also when you are away." : "RioFlow still asks before commands and changes. If you are away, the task waits for you.")),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: () => auto ? automationPage(auto.id) : tasksModal() }, "Back"), go)], true);
}
