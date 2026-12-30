"use strict";
/* The files a reply names, under it (desktop/shown.py finds them): pictures, videos and audio play here, the rest can be read here. */

const FILE_OPENS = ["image", "video", "audio", "html", "svg", "markdown", "pdf", "document"];
const fileSize = n => n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : n < 1073741824 ? `${(n / 1048576).toFixed(1)} MB` : `${(n / 1073741824).toFixed(1)} GB`;

function fileCards(files) {
  const id = S.chat.id;
  let open = 0;                                              // what is made to be seen is open at once, code is one press away
  return el("div", { class: "files" }, files.map(f => fileCard(id, f, f.kind !== "file" && open++ < 4)));
}
function fileCard(cid, f, open) {
  const url = `/chats/${cid}/files/${f.id}`, source = `/api${url}?v=${f.v}&t=${encodeURIComponent(TOKEN)}`, here = !S.state.on_phone;
  const view = el("div", { class: "art-view" }), media = ["image", "video", "audio"].includes(f.kind);
  const note = text => el("div", { class: "file-note" }, text);
  const cant = (n, text) => n.replaceWith(note(text));
  const drawn = (r, big) => {
    if (f.kind === "image") return el("img", { src: source, alt: f.name, onload: () => scrollEnd(), onerror: e => cant(e.target, "This picture can't be shown."), onclick: () => big || enlarge() });
    if (f.kind === "video") return el("video", { src: source, controls: true, preload: "metadata", playsinline: true, onloadedmetadata: () => scrollEnd(), onerror: e => cant(e.target, `This kind of video can't be played here.${here ? " “Open” plays it in your video player." : ""}`) });
    if (f.kind === "audio") return el("audio", { src: source, controls: true, preload: "metadata", onerror: e => cant(e.target, `This kind of audio can't be played here.${here ? " “Open” plays it in your music player." : ""}`) });
    if (r.kind === "pdf") return pdfPages(r, url, f.name);
    if (r.kind === "markdown") return el("div", { class: "md art-md", html: md(r.text) || "This file is empty." });
    if (r.kind === "code") return el("div", { class: "md art-md", html: md("```" + r.language + "\n" + r.text.replace(/```/g, "``\u200b`") + "\n```") });
    return artifactFrame(r.kind, r.text, f.name, m => {
      const i = $("iframe", view);
      if (m.height && !big && i) { i.style.height = Math.min(560, Math.max(80, +m.height || 0)) + "px"; scrollEnd(); }
    });
  };
  let got = null;
  const look = async () => got || (got = media ? {} : await api(url + "/look", { wait: 70000 }));
  const enlarge = async () => {
    try {
      const r = await look(); $$("video, audio", view).forEach(v => v.pause());
      modal([el("div", { class: "m-head" }, f.name, el("span", { class: "grow" }), el("button", { class: "icon-btn", title: "Close", onclick: closeModal }, icon("i-close"))), el("div", { class: "art-big" }, drawn(r, true))]);
      $("#modalCard").classList.add("art-modal");
    } catch (e) { toast(e.message, true); }
  };
  const act = reveal => api(url + "/open", { method: "POST", body: { reveal } }).catch(e => toast(e.message, true));
  const show = el("button", { class: "btn sm", onclick: () => { open = !open; card._draw(); } });
  const label = () => { show.textContent = open ? "Hide" : "Show"; view.classList.toggle("hidden", !open); };
  const card = el("div", { class: "art file" }, el("div", { class: "art-head" }, el("span", { class: "nm", title: f.path }, f.name), el("span", { class: "file-size grow" }, fileSize(f.size)),
    show, f.kind !== "audio" && el("button", { class: "btn sm", onclick: enlarge }, "Enlarge"),
    here && FILE_OPENS.includes(f.kind) && el("button", { class: "btn sm", title: "Open it with its program on this PC", onclick: () => act(false) }, "Open"),
    here && el("button", { class: "icon-btn", title: "Show in its folder", "aria-label": "Show in its folder", onclick: () => act(true) }, icon("i-folder", "ic sm"))), view);
  card._draw = async () => {
    label();
    if (!open) return view.replaceChildren();
    if (!got && !media) view.replaceChildren(note("Opening…"));
    try { const r = await look(); if (open) view.replaceChildren(drawn(r)); } catch (e) { view.replaceChildren(note(e.message)); }
    scrollEnd();
  };
  label(); whenSeen.observe(card);
  return card;
}
function pdfPages(r, url, name) {
  const box = el("div", { class: "pdf-pages" }), more = el("button", { class: "btn sm" });
  let shown = 0;
  const add = pages => {
    for (const p of pages) more.before(el("img", { src: p, alt: `${name}, page ${++shown}`, onload: () => scrollEnd() }));
    more.disabled = false; more.textContent = `Show more pages (${r.of - shown})`; more.classList.toggle("hidden", shown >= r.of);
  };
  more.onclick = async () => {
    more.disabled = true; more.textContent = "Opening…";
    try { add((await api(`${url}/look?start=${shown}`, { wait: 70000 })).pages); } catch (e) { toast(e.message, true); add([]); }
  };
  box.append(more); add(r.pages);
  return box;
}
