"use strict";
/* Knowledge: files and websites that RioFlow has read. The list, a new one, one stack with its search, and its graph. */

$("#openKnowledge").onclick = () => knowledgeModal();
const stackOf = id => S.state.knowledge.find(k => k.id === id);
const sending = {};                                          // stack id -> what this page is sending to it now
const count = (n, one, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const busySource = s => ["waiting", "reading", "writing", "arriving"].includes(s.state);

function sourceLine(s) {
  if (s.state === "waiting") return "Waiting for its turn";
  if (s.state === "arriving") return "Being sent";
  if (s.state === "stopped") return s.problem || "Stopped";
  if (s.state === "done") return s.problem || "Ready";
  return (s.doing || "Starting") + (s.total ? `, ${s.done} of ${s.total}` : "") + "…";
}
function stackLine(k) {
  const now = k.sources.find(s => ["reading", "writing"].includes(s.state)) || k.sources.find(busySource), bad = k.sources.find(s => s.state === "stopped");
  return sending[k.id] || (now && `${now.name}: ${sourceLine(now)}`) || (bad && `${bad.name}: ${sourceLine(bad)}`) || `${count(k.pages, "page")}, ${count(k.things, "thing")} in its graph`;
}
function knowledgeModal() {
  const box = el("div", {});
  const draw = () => {
    box.textContent = "";
    if (!S.state.knowledge.length) box.append(el("p", { class: "muted" }, "Nothing here yet. Press New knowledge, then choose files or enter a website."));
    box.append(...S.state.knowledge.map(k => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, k.title), el("span", { class: "grow" }),
      el("button", { class: "btn sm", onclick: () => stackPage(k.id) }, "Open")), el("div", { class: "muted", style: "margin-top:6px;overflow-wrap:anywhere" }, stackLine(k)))));
  };
  modal([modalHead("Knowledge"), el("div", { class: "m-content" },
    el("p", { class: "muted", style: "margin-top:0" }, "RioFlow reads files and whole websites, writes down what they say and how things in them belong together. Every chat can then look it up."), box),
    el("div", { class: "m-foot" }, el("button", { class: "btn primary", onclick: newKnowledge }, "New knowledge"))]);
  draw(); followState(box, () => JSON.stringify(S.state.knowledge) + JSON.stringify(sending), draw);
}

/** The two ways to feed a stack; .value() gives {files, url, scope, most}. */
function feedFields() {
  const file = el("input", { type: "file", multiple: true, accept: ".pdf,.docx,.docm,.xlsx,.xlsm,.pptx,.txt,.md,.csv,.tsv,.json,.xml,.html,.htm,.log,.rst,.srt,.vtt,.png,.jpg,.jpeg,.webp,.bmp,.py,.js,.ts,.java,.c,.cpp,.h,.cs,.go,.rs,.php,.rb,.sql,.yaml,.yml,.toml,.ini" });
  const url = el("input", { type: "text", inputmode: "url", placeholder: "https://example.com", autocapitalize: "off", spellcheck: "false" });
  const scope = el("select", {}, el("option", { value: "site" }, "The whole website"), el("option", { value: "part" }, "Only what is under this address"), el("option", { value: "page" }, "Only this page"));
  const most = el("select", {}, [50, 200, 500, 1000, 5000].map(n => el("option", { value: n, selected: n === 200 }, `Up to ${n.toLocaleString()} pages`)));
  scope.onchange = () => { most.disabled = scope.value === "page"; };
  return {
    parts: [field("Files", file, "PDF, Word, Excel, PowerPoint, text, web pages and pictures with text. Up to 200 MB each."), field("Or a website", url), field("How much of it", scope),
      field("At most", most, "The model reads every page by itself, which can take a minute each on this PC. It goes on in the background, and you can stop it and go on later. It never signs in anywhere.")],
    value: () => ({ files: [...file.files], url: url.value.trim(), scope: scope.value, most: +most.value }),
  };
}
async function feed(id, { files, url, scope, most }) {
  const failed = [];
  try {
    if (url) await api(`/knowledge/${id}/link`, { method: "POST", body: { url, scope, most } });
    for (const [i, f] of files.entries()) {
      sending[id] = `Sending ${f.name}, ${i + 1} of ${files.length}…`;
      const r = await fetch(`/api/knowledge/${id}/file?name=${encodeURIComponent(f.name)}`, { method: "POST", headers: { "X-Rio-Token": TOKEN }, body: f }).catch(() => null);
      if (!r?.ok) failed.push(`${f.name}: ${(await r?.json().catch(() => ({})))?.error || "RioFlow on the PC didn't answer"}`);
    }
  } finally { delete sending[id]; }
  await refreshState();
  if (failed.length) toast(failed.join("\n"), true);
}
function newKnowledge() {
  const title = el("input", { type: "text", placeholder: "For example: My shop, or Physics course" }), feeds = feedFields(), model = modelPick();
  const go = el("button", { class: "btn primary" }, "Start reading");
  go.onclick = async () => {
    const what = feeds.value();
    if (!what.files.length && !what.url) return toast("Choose files or enter a website", true);
    const name = title.value.trim() || (what.url ? what.url.replace(/^\w+:\/\/(www\.)?/, "").split("/")[0] : what.files[0].name.replace(/\.\w+$/, ""));
    go.disabled = true;
    let made;
    try {
      const [provider, m] = model.value.split("\n");
      made = await api("/knowledge", { method: "POST", body: { title: name, provider, model: m } });
      if (what.url) { await api(`/knowledge/${made.id}/link`, { method: "POST", body: what }); what.url = ""; }
    } catch (e) {
      if (made) await api(`/knowledge/${made.id}`, { method: "DELETE" }).catch(() => null);         // the address was wrong
      go.disabled = false; return toast(e.message, true);
    }
    await refreshState(); stackPage(made.id);
    feed(made.id, what);
    searchModelReady();
  };
  modal([modalHead("New knowledge"), el("div", { class: "m-content" }, field("Name (optional)", title), ...feeds.parts, field("Model that reads", model, "An online model is faster but costs money for every page, and gets the text.")),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: knowledgeModal }, "Back"), go)], true);
}
/** Offers to download the search model, when it isn't here yet. */
async function searchModelReady() {
  const m = await api("/knowledge/model").catch(() => null);
  if (!m || m.ready || m.done != null) return;
  if (!await ask({ title: "Download the search model?", text: `With it, RioFlow finds things by what they mean, not only by the same words. It is ${Math.round(m.size / 1e6)} MB from Hugging Face (bge-small by BAAI, best in English), needed once, and runs on the PC's processor. Without it, the search goes by words and the graph.`, ok: "Download" })) return;
  try { await api("/knowledge/model", { method: "POST" }); toast("Downloading it in the background"); } catch (e) { toast(e.message, true); }
}

async function stackPage(id) {
  let k; try { k = await api(`/knowledge/${id}`); } catch (e) { return toast(e.message, true); }
  const act = async (path, method = "POST", body) => { try { await api(`/knowledge/${path}`, { method, body }); await refreshState(); return true; } catch (e) { toast(e.message, true); return false; } };
  const sources = el("div", { "aria-live": "polite" }), pages = el("div", {}), hint = el("div", {});
  const asked = el("input", { type: "text", placeholder: "Ask it something", "aria-label": "Ask it something", onkeydown: e => { if (e.key === "Enter") look(); } }), answer = el("div", {});
  const look = async () => {
    if (!asked.value.trim()) return;
    answer.textContent = "Looking…";
    let r; try { r = await api(`/knowledge/${id}/search`, { method: "POST", body: { question: asked.value } }); } catch (e) { answer.textContent = ""; return toast(e.message, true); }
    answer.textContent = "";
    if (!r.found.length) answer.append(el("p", { class: "muted" }, "Nothing about that in here."));
    answer.append(...r.found.slice(0, 5).map(f => el("div", { class: "card" }, el("button", { class: "k-link nm", onclick: () => pageNotes(f.page, id) }, f.title), el("div", { class: "muted k-text" }, f.text))),
      r.connections.length ? el("p", { class: "muted small" }, r.connections.slice(0, 8).join("  ·  ")) : "");
  };
  const draw = () => {
    sources.textContent = pages.textContent = hint.textContent = "";
    if (sending[id]) sources.append(el("p", { class: "muted" }, sending[id]));
    sources.append(...k.sources.map(s => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm", style: "overflow-wrap:anywhere;min-width:0" }, s.name), el("span", { class: "grow" }),
      busySource(s) ? el("button", { class: "btn sm", onclick: () => act(`source/${s.id}/stop`) }, "Stop") : null,
      s.state === "stopped" || s.state === "done" && s.problem ? el("button", { class: "btn sm primary", onclick: () => act(`source/${s.id}/go_on`) }, "Go on") : null,
      s.state === "done" && s.more ? el("button", { class: "btn sm", onclick: () => act(`source/${s.id}/more`) }, "Read more") : null,
      el("button", { class: "icon-btn", title: "Remove", "aria-label": `Remove ${s.name}`, onclick: async () => { if (await ask({ title: `Remove “${s.name}”?`, text: "Everything RioFlow learned from it is forgotten.", ok: "Remove", danger: true }) && await act(`source/${s.id}`, "DELETE")) stackPage(id); } }, icon("i-trash", "ic sm"))),
      el("div", { class: "muted", style: "margin-top:4px;overflow-wrap:anywhere" }, sourceLine(s) + (s.state === "done" && s.more ? ` The site has at least ${count(s.more, "more page")}.` : "")))));
    const first = k.pieces.filter(p => !p.part), good = first.filter(p => p.state === "done"), left = first.filter(p => ["left", "failed"].includes(p.state));
    const row = p => el("li", {}, p.state === "done" ? el("button", { class: "k-link", onclick: () => pageNotes(p.id, id) }, p.title || p.address) : el("span", {}, p.title || p.address, el("span", { class: "muted small" }, ` ${p.why}`)));
    if (good.length) pages.append(el("details", {}, el("summary", {}, `What it wrote down: ${count(good.length, "page")}`), el("ul", { class: "k-pages" }, good.map(row))));
    if (left.length) pages.append(el("details", {}, el("summary", {}, `Left out: ${count(left.length, "page")}`), el("ul", { class: "k-pages" }, left.map(row))));
    if (k.unsearched && !k.sources.some(busySource)) hint.append(el("p", { class: "muted small" }, "The search goes by words so far. ", el("button", { class: "k-link", onclick: searchModelReady }, "Get the search model"), " to find things by what they mean."));
    draw.open = [...pages.querySelectorAll("details")];
    draw.open.forEach((d, i) => { d.open = !!shut[i]; d.ontoggle = () => { shut[i] = d.open; }; });
  };
  const shut = [];
  const more = async () => {
    const feeds = feedFields(), go = el("button", { class: "btn primary" }, "Start reading");
    go.onclick = async () => {
      const what = feeds.value(); if (!what.files.length && !what.url) return toast("Choose files or enter a website", true);
      go.disabled = true;
      try { if (what.url) { await api(`/knowledge/${id}/link`, { method: "POST", body: what }); what.url = ""; } } catch (e) { go.disabled = false; return toast(e.message, true); }
      await refreshState(); stackPage(id); feed(id, what);
    };
    modal([modalHead(`Add to ${k.title}`), el("div", { class: "m-content" }, ...feeds.parts), el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: () => stackPage(id) }, "Back"), go)], true);
  };
  const title = el("input", { type: "text", value: k.title }), model = modelPick(k.provider, k.model);
  modal([modalHead(k.title), el("div", { class: "m-content" }, sources,
    el("div", { style: "display:flex;gap:8px;flex-wrap:wrap;margin:2px 0 14px" }, el("button", { class: "btn sm", onclick: more }, "Add files or a website"), el("button", { class: "btn sm", onclick: () => graphPage(id) }, "Show its graph")),
    el("div", { class: "field line" }, asked, el("div", { style: "flex:none" }, el("button", { class: "btn", onclick: look }, "Search"))), hint, answer, pages,
    el("details", { style: "margin-top:14px" }, el("summary", {}, "Name and model"), el("div", { style: "margin-top:10px" }, field("Name", title), field("Model that reads", model),
      el("button", { class: "btn sm", onclick: async () => { const [provider, m] = model.value.split("\n"); if (await act(id, "PUT", { title: title.value, provider, model: m })) { toast("Saved"); stackPage(id); } } }, "Save")))),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: knowledgeModal }, "Back"),
      el("button", { class: "btn", onclick: async () => { if (await ask({ title: `Delete “${k.title}”?`, text: "With everything RioFlow wrote down from its files and websites. This can't be undone.", ok: "Delete", danger: true }) && await act(id, "DELETE")) knowledgeModal(); } }, "Delete"))]);
  draw();
  followState(sources, () => JSON.stringify([stackOf(id), sending[id]]), async () => { try { k = await api(`/knowledge/${id}`); } catch { return; } if (sources.isConnected) draw(); });
}

async function pageNotes(pid, id) {
  let p; try { p = await api(`/knowledge/page/${pid}`); } catch (e) { return toast(e.message, true); }
  const link = /^https?:/.test(p.source) ? el("a", { href: p.source, target: "_blank", rel: "noreferrer noopener" }, p.source) : p.source;
  modal([modalHead(p.title), el("div", { class: "m-content" }, el("p", { class: "muted small", style: "margin-top:0;overflow-wrap:anywhere" }, link), el("div", { class: "md", html: md(p.notes || p.why) }),
    el("details", { style: "margin-top:14px" }, el("summary", {}, "The text it read"), el("div", { class: "muted k-text", style: "margin-top:8px" }, p.text))),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: () => stackPage(id) }, "Back"))]);
}

// ------------------------------------------------------------------ the graph
async function graphPage(id) {
  let g; try { g = await api(`/knowledge/${id}/graph`); } catch (e) { return toast(e.message, true); }
  const about = el("div", { class: "k-about", "aria-live": "polite" }, el("span", { class: "muted" }, g.things.length ? "Press a name to see how it belongs to the others." : "There is no graph yet. It grows while RioFlow reads."));
  const canvas = el("canvas", { class: "k-graph", role: "img", "aria-label": "Graph of the things in this knowledge" });
  const find = el("select", { "aria-label": "Go to" }, el("option", { value: "" }, g.every > g.things.length ? `The ${g.things.length} most connected of ${g.every}` : count(g.things.length, "thing")),
    [...g.things].sort((a, b) => a.name.localeCompare(b.name)).map(t => el("option", { value: t.id }, t.name)));
  modal([modalHead("Knowledge graph"), el("div", { class: "m-content" }, el("div", { class: "field" }, find), g.things.length ? canvas : null, about),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: () => stackPage(id) }, "Back"))]);
  if (!g.things.length) return;
  const dots = settle(g), at = Object.fromEntries(dots.map(d => [d.id, d])), view = { x: 0, y: 0, zoom: 1 };
  let picked = 0;
  const pen = canvas.getContext("2d"), css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const draw = () => {
    const w = canvas.clientWidth, h = canvas.clientHeight, dpr = devicePixelRatio || 1, scale = Math.min(w, h) / 2.2 * view.zoom;
    canvas.width = w * dpr; canvas.height = h * dpr; pen.setTransform(dpr, 0, 0, dpr, 0, 0);
    const px = d => [w / 2 + (d.x - view.x) * scale, h / 2 + (d.y - view.y) * scale];
    const near = new Set([picked]);
    for (const l of g.links) if (l.a === picked) near.add(l.b); else if (l.b === picked) near.add(l.a);
    pen.font = "12px " + css("--sans"); pen.textAlign = "center";
    for (const l of g.links) {
      const on = picked && (l.a === picked || l.b === picked), [x1, y1] = px(at[l.a]), [x2, y2] = px(at[l.b]);
      pen.strokeStyle = on ? css("--accent") : css("--line"); pen.lineWidth = on ? 1.6 : 1; pen.globalAlpha = picked && !on ? .35 : 1;
      pen.beginPath(); pen.moveTo(x1, y1); pen.lineTo(x2, y2); pen.stroke();
      if (on) { pen.fillStyle = css("--text-2"); const t = l.a === picked ? .62 : .38; pen.fillText(l.how, x1 + (x2 - x1) * t, y1 + (y2 - y1) * t - 3); }
    }
    const taken = [];                                        // names don't cover each other: the most connected ones come first
    for (const d of dots) {
      const [x, y] = px(d), r = 4 + Math.min(9, Math.sqrt(d.links) * 1.7), on = near.has(d.id);
      d.at = [x, y, r];
      pen.globalAlpha = picked && !on ? .35 : 1; pen.fillStyle = d.id === picked ? css("--text") : css("--accent-2");
      pen.beginPath(); pen.arc(x, y, r, 0, 7); pen.fill();
      const name = d.name.length > 26 ? d.name.slice(0, 25) + "…" : d.name, half = pen.measureText(name).width / 2 + 3, top = y + r + 2;
      if (!on && taken.some(t => Math.abs(t[0] - x) < t[1] + half && Math.abs(t[2] - top) < 15)) continue;
      taken.push([x, half, top]); pen.fillStyle = css("--text"); pen.fillText(name, x, top + 11);
    }
    pen.globalAlpha = 1;
  };
  const pick = async tid => {
    picked = tid; find.value = tid || ""; draw(); if (!tid) return;
    let t; try { t = await api(`/knowledge/thing/${tid}`); } catch (e) { return toast(e.message, true); }
    if (picked !== tid) return;
    about.textContent = "";
    about.append(el("div", {}, el("b", {}, t.name), " ", el("span", { class: "tag" }, t.kind)), el("div", { class: "muted" }, t.about),
      t.links.length ? el("ul", { class: "k-pages" }, t.links.map(l => el("li", {}, `${l.a} — ${l.how} — ${l.b}`))) : "",
      el("div", { class: "small" }, "On: ", t.pages.map((p, i) => [i ? ", " : "", el("button", { class: "k-link", onclick: () => pageNotes(p.id, id) }, p.title || p.address)]).flat()));
  };
  find.onchange = () => { const d = at[find.value]; if (d) { view.x = d.x; view.y = d.y; view.zoom = Math.max(view.zoom, 1.6); } pick(d ? d.id : 0); };
  const fingers = new Map(); let moved = 0;
  const unit = () => Math.min(canvas.clientWidth, canvas.clientHeight) / 2.2 * view.zoom;
  const zoom = (by, x, y) => {                               // what is under the pointer stays there
    const w = canvas.clientWidth / 2, h = canvas.clientHeight / 2, was = unit(), to = Math.min(8, Math.max(.5, view.zoom * by));
    view.zoom = to; const now = unit(); view.x += (x - w) / was - (x - w) / now; view.y += (y - h) / was - (y - h) / now; draw();
  };
  canvas.onpointerdown = e => { canvas.setPointerCapture(e.pointerId); fingers.set(e.pointerId, [e.offsetX, e.offsetY]); if (fingers.size === 1) moved = 0; };
  canvas.onpointermove = e => {
    const was = fingers.get(e.pointerId); if (!was) return;
    const other = [...fingers].find(([k]) => k !== e.pointerId)?.[1], now = [e.offsetX, e.offsetY];
    fingers.set(e.pointerId, now); moved += Math.hypot(now[0] - was[0], now[1] - was[1]);
    if (other) zoom(Math.hypot(now[0] - other[0], now[1] - other[1]) / Math.max(1, Math.hypot(was[0] - other[0], was[1] - other[1])), (now[0] + other[0]) / 2, (now[1] + other[1]) / 2);
    else { view.x -= (now[0] - was[0]) / unit(); view.y -= (now[1] - was[1]) / unit(); draw(); }
  };
  canvas.onpointerup = e => {
    if (fingers.size === 1 && moved < 6) { const hit = dots.filter(d => Math.hypot(d.at[0] - e.offsetX, d.at[1] - e.offsetY) < d.at[2] + 14).sort((a, b) => Math.hypot(a.at[0] - e.offsetX, a.at[1] - e.offsetY) - Math.hypot(b.at[0] - e.offsetX, b.at[1] - e.offsetY))[0]; pick(hit ? hit.id : 0); }
    fingers.delete(e.pointerId);
  };
  canvas.onpointercancel = e => fingers.delete(e.pointerId);
  canvas.onwheel = e => { e.preventDefault(); zoom(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.offsetX, e.offsetY); };
  new ResizeObserver((_, o) => canvas.isConnected ? draw() : o.disconnect()).observe(canvas);
  graphPage.dots = dots;                                     // for the test
}
/** Places for the dots, between -1 and 1: they push each other away, and connected ones pull together. */
function settle(g) {
  const n = g.things.length, dots = g.things.map((t, i) => ({ ...t, x: Math.cos(i * 2.4) * Math.sqrt((i + 1) / n), y: Math.sin(i * 2.4) * Math.sqrt((i + 1) / n) }));
  const at = Object.fromEntries(dots.map(d => [d.id, d])), room = 1.1 / Math.sqrt(n);
  for (let step = 0; step < 250; step++) {
    const heat = .12 * (1 - step / 250) + .002;
    for (const d of dots) { d.dx = -d.x * .25; d.dy = -d.y * .25; }
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
      const a = dots[i], b = dots[j], x = a.x - b.x || .001, y = a.y - b.y || .001, f = room * room / Math.max(1e-4, x * x + y * y);
      a.dx += x * f; a.dy += y * f; b.dx -= x * f; b.dy -= y * f;
    }
    for (const l of g.links) { const a = at[l.a], b = at[l.b], x = a.x - b.x, y = a.y - b.y, f = Math.hypot(x, y) / room; a.dx -= x * f * .5; a.dy -= y * f * .5; b.dx += x * f * .5; b.dy += y * f * .5; }
    for (const d of dots) { const len = Math.hypot(d.dx, d.dy) || 1, go = Math.min(len, heat); d.x += d.dx / len * go; d.y += d.dy / len * go; }
  }
  const far = Math.max(.01, ...dots.map(d => Math.max(Math.abs(d.x), Math.abs(d.y))));
  for (const d of dots) { d.x /= far; d.y /= far; }
  return dots;
}
