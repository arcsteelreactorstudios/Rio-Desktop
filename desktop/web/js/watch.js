"use strict";
/* Surveillance: the cameras of the home, who lives there, when you are out, and what was seen. */

$("#openWatch").onclick = () => watchModal();
const watchPic = (kind, id) => `/api/watch/${kind}/${id}/${kind === "cameras" ? "now" : "picture"}?t=${encodeURIComponent(TOKEN)}`;
const timeOf = sec => new Date(sec * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

function watchModal(tab = "now") {
  const tabs = { now: ["Now", watchNow], cameras: ["Cameras", watchCameras], people: ["Who lives here", watchPeople], rules: ["Alerts", watchRules] }, box = el("div", { class: "m-content" });
  modal([modalHead("Surveillance"), el("div", { class: "m-body" }, el("div", { class: "m-nav" }, Object.entries(tabs).map(([k, [t]]) => el("button", { class: k === tab ? "active" : "", onclick: () => watchModal(k) }, t))), box)]);
  const load = async () => { try { return await api("/watch"); } catch (e) { toast(e.message, true); } };
  load().then(d => d && tabs[tab][1](box, d, load, tab));
}
const watchDo = (tab, f) => async e => { const b = e.currentTarget; b.disabled = true; try { await f(); await refreshState(); watchModal(tab); } catch (er) { toast(er.message, true); b.disabled = false; } };

function watchNow(box, d, load) {
  let was = "";
  const talk = said => async () => { try { const c = await api("/watch/chat", { method: "POST" }); closeModal(); await refreshState(); await openChat(c.id); if (said) send(said); } catch (e) { toast(e.message, true); } };
  const draw = () => {
    was = JSON.stringify([d.on, d.away, d.state, d.events, d.cameras]); box.textContent = "";
    if (!d.cameras.length) return box.append(el("p", {}, "RioFlow can watch your home through the cameras of this PC or your network, and message you when someone is there who shouldn't be."), el("p", { class: "muted" }, "Start with a camera, then add a picture of everyone who lives here."), el("button", { class: "btn primary", onclick: () => watchModal("cameras") }, "Add a camera"));
    const go = watchDo("now", () => api("/watch/switch", { method: "POST", body: { on: !d.on } }));
    const minutes = el("select", { "aria-label": "How long" }, [[30, "30 minutes"], [60, "1 hour"], [120, "2 hours"], [240, "4 hours"], [480, "8 hours"], [1440, "a day"], [0, "until I say so"]].map(([v, t]) => el("option", { value: v, selected: v === 120 }, t))), why = el("input", { type: "text", maxlength: 300, placeholder: "Anything to know? A parcel comes at 3…" });
    box.append(el("button", { class: "switch-row w-main" + (d.on ? " on" : ""), role: "switch", "aria-checked": String(d.on), onclick: go }, el("span", { class: "grow" }, d.on ? "RioFlow is watching" : "Surveillance is off"), el("span", { class: "switch" + (d.on ? " on" : "") }, el("i"))),
      d.sees ? "" : el("p", { class: "warn-t" }, "The chosen model can't see pictures. Pick another one under Alerts."),
      el("div", { class: "card" }, d.away ? el("div", { class: "top" }, el("span", {}, `You are out since ${timeOf(d.away.since)}${d.away.until ? `, back at about ${timeOf(d.away.until)}` : ""}${d.state === "late" ? " (that time is over)" : ""}`), el("span", { class: "grow" }), el("button", { class: "btn sm primary", onclick: watchDo("now", () => api("/watch/away", { method: "POST", body: {} })) }, "I'm back"))
        : el("div", {}, el("div", { class: "top w-out" }, "I'm going out for", minutes, el("button", { class: "btn sm primary", onclick: watchDo("now", async () => { await api("/watch/away", { method: "POST", body: { minutes: +minutes.value, note: why.value } }); if (!d.on) await api("/watch/switch", { method: "POST", body: { on: true } }); }) }, "Go")), why, el("div", { class: "muted small" }, "This switches surveillance on. You can also just say it in any chat."))),
      el("div", { class: "p-act" }, el("button", { class: "btn", onclick: talk("What happened at home while you were watching? Give me a recap.") }, "Give me a recap"), el("button", { class: "btn", onclick: talk() }, "Talk about your home")),
      ...d.cameras.filter(c => c.problem).map(c => el("p", { class: "warn-t" }, `${c.name}: ${c.problem}`)), smallHead("What was seen"),
      ...(d.events.length ? d.events.map(e => el("div", { class: "w-event" + (e.alert ? " alert" : "") }, e.picture ? el("img", { src: watchPic("events", e.id), alt: "", loading: "lazy", onclick: () => bigPicture(watchPic("events", e.id)) }) : null,
        el("div", {}, el("div", {}, e.what), el("div", { class: "muted small" }, [e.camera, `${new Date(e.at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })} ${timeOf(e.at)}`, e.names.join(", "), e.alert && "you were told"].filter(Boolean).join(" · "))))) : [el("p", { class: "muted" }, "Nothing yet.")]),
      d.events.length ? el("button", { class: "btn sm", onclick: async e => { const b = e.currentTarget; if (await ask({ title: "Delete everything that was seen?", text: "The pictures and the list are deleted. This can't be undone.", ok: "Delete", danger: true })) watchDo("now", () => api("/watch/events", { method: "DELETE" }))({ currentTarget: b }); } }, "Delete all of this") : "");
  };
  draw();
  const timer = setInterval(async () => {
    if (!box.isConnected) return clearInterval(timer);
    if (box.contains(document.activeElement) && ["INPUT", "SELECT"].includes(document.activeElement.tagName)) return;                // you are typing there
    const n = await api("/watch").catch(() => null); if (!n || !box.isConnected) return;
    if (JSON.stringify([n.on, n.away, n.state, n.events, n.cameras]) !== was) { d = n; draw(); }
  }, 3000);
}
const bigPicture = src => { const box = el("dialog", { class: "ask cam", onclick: () => box.close() }, el("img", { src, alt: "", style: "width:100%;border-radius:10px" })); box.addEventListener("close", () => box.remove()); document.body.append(box); box.showModal(); };

function watchCameras(box, d) {
  const live = c => {
    const img = el("img", { class: "w-live hidden", alt: `The picture of ${c.name}` }), b = el("button", { class: "btn sm" }, "Look"); let on = false;
    b.onclick = async () => {
      on = !on; b.textContent = on ? "Stop looking" : "Look"; img.classList.toggle("hidden", !on);
      while (on && img.isConnected) {
        const r = await fetch(watchPic("cameras", c.id)).catch(() => null);
        if (!r?.ok) { on = false; b.textContent = "Look"; img.classList.add("hidden"); return toast((await r?.json().catch(() => null))?.error || "The camera doesn't answer", true); }
        const old = img.src; img.src = URL.createObjectURL(await r.blob()); if (old) URL.revokeObjectURL(old);
        await new Promise(k => setTimeout(k, 700));
      }
    };
    return [b, img];
  };
  const pick = el("select", {}, el("option", { value: "" }, "Press Find cameras")), name = el("input", { type: "text", maxlength: 40, placeholder: "Front door" }), url = el("input", { type: "text", placeholder: "http://192.168.1.20/snapshot.jpg", spellcheck: "false", autocapitalize: "off" });
  const find = el("button", { class: "btn", style: "flex:none", onclick: async () => { find.disabled = true; try { const all = await api("/watch/found"); pick.textContent = ""; pick.append(...(all.length ? all.map(x => el("option", { value: x }, x)) : [el("option", { value: "" }, "No camera is connected")])); } catch (e) { toast(e.message, true); } find.disabled = false; } }, "Find cameras");
  box.append(...d.cameras.map(c => { const [b, img] = live(c); return el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, c.name), el("span", { class: "grow" }), b,
    el("button", { class: "btn sm", onclick: async e => { const t = e.currentTarget; if (await ask({ title: `Remove ${c.name}?`, ok: "Remove", danger: true })) watchDo("cameras", () => api(`/watch/cameras/${c.id}`, { method: "DELETE" }))({ currentTarget: t }); } }, "Remove")), c.problem ? el("div", { class: "warn-t" }, c.problem) : null, img); }),
    smallHead("Add a camera"), field("Name", name), field("Connected to this PC", el("div", { style: "display:flex;gap:8px" }, pick, find), "RioFlow asks Windows for the cameras; their light may go on for a moment."), field("Or one in your network", url, "The address of its picture (snapshot) or MJPEG stream. A password can be in it, as http://name:password@…; it is kept in Windows Credential Manager."),
    el("button", { class: "btn primary", onclick: watchDo("cameras", () => api("/watch/cameras", { method: "POST", body: url.value.trim() ? { name: name.value, url: url.value.trim() } : { name: name.value, device: pick.value } })) }, "Add"),
    el("p", { class: "muted small" }, "Point cameras only at your own home. In many countries they may not film the street or neighbours, and visitors have to know about them."));
}
function watchPeople(box, d) {
  const name = el("input", { type: "text", maxlength: 40 }), about = el("input", { type: "text", maxlength: 200, placeholder: "my sister, often has a hat" }), shown = el("img", { class: "w-face hidden", alt: "" }), file = el("input", { type: "file", accept: "image/*" }); let picture = "";
  const set = p => { picture = p; shown.src = p; shown.classList.toggle("hidden", !p); };
  file.onchange = async () => { if (file.files[0]) try { set(await pictureOf(file.files[0])); } catch { toast("This picture can't be read", true); } };
  box.append(note("RioFlow compares who it sees with these pictures. One clear picture of the face and upper body is best. They stay on this PC, except that an online model gets them."),
    ...d.people.map(p => el("div", { class: "card" }, el("div", { class: "top" }, el("img", { class: "w-face", src: watchPic("people", p.id), alt: "" }), el("div", {}, el("div", { class: "nm" }, p.name), el("div", { class: "muted small" }, p.about)), el("span", { class: "grow" }), el("button", { class: "btn sm", onclick: watchDo("people", () => api(`/watch/people/${p.id}`, { method: "DELETE" })) }, "Remove")))),
    smallHead("Add someone"), field("Name", name), field("What helps to recognise them (optional)", about),
    field("Picture", el("div", { class: "w-out top" }, shown, file, navigator.mediaDevices?.getUserMedia && !window.RioPhone ? el("button", { class: "btn sm", onclick: async () => { const p = await takePicture(); if (p) set(p); } }, "Take one now") : null)),
    el("button", { class: "btn primary", onclick: watchDo("people", () => api("/watch/people", { method: "POST", body: { name: name.value, about: about.value, picture } })) }, "Add"));
}
function watchRules(box, d) {
  const tell = el("textarea", { placeholder: "Tell me when a parcel is delivered, or when the cat is on the table." }, d.tell_me), always = el("input", { type: "checkbox" }), model = modelPick(d.model.provider, d.model.model); always.checked = d.always;
  const level = el("select", {}, [["low", "Low: only big movements"], ["medium", "Medium"], ["high", "High: small movements too"]].map(([v, t]) => el("option", { value: v, selected: v === d.level }, t))), days = el("select", {}, [1, 3, 7, 14, 30].map(n => el("option", { value: n, selected: n === d.days }, count(n, "day", "days"))));
  box.append(note("While you are out, RioFlow always tells you about strangers and about people it can't recognise. The message comes on the PC, on your phone and in the messengers you connected."),
    field("What else do you want to hear about?", tell), field("Strangers", el("label", { class: "check" }, always, "Tell me about strangers also when I'm at home")), field("Sensitivity", level), field("Keep pictures for", days),
    field("Model", model, "It must be able to see pictures. An online model gets the pictures sent to it, and may cost money for each movement."),
    el("button", { class: "btn primary", onclick: watchDo("rules", async () => { const [provider, m] = model.value.split("\n"); await api("/watch", { method: "PUT", body: { tell_me: tell.value, always: always.checked, level: level.value, days: +days.value, model: { provider, model: m } } }); toast("Saved"); }) }, "Save"),
    el("p", { class: "muted small" }, "RioFlow can mistake people, and it only works while this PC is awake and RioFlow runs. It is a help, not an alarm system."));
}
