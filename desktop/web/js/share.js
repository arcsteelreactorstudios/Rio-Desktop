"use strict";
/* Settings > API: the models of this PC for other programs on the network (desktop/share.py). */

function sShare(c) {
  const box = el("div", {}); c.append(box);
  const copy = (text, what) => el("button", { class: "btn sm", onclick: async () => { try { await navigator.clipboard.writeText(text); toast(`${what} copied`); } catch { toast("It couldn't be copied. Select it and press Ctrl+C.", true); } } }, "Copy");
  const line = (text, what, ...more) => el("div", { class: "mem" }, el("code", { class: "grow", style: "overflow-wrap:anywhere;user-select:text" }, text), ...more, copy(text, what));
  const change = async body => {
    let r; try { r = await api("/share", { method: "POST", body, wait: 30000 }); } catch (e) { toast(e.message, true); return load(); }
    if (box.isConnected) draw(r);
    return r;
  };
  const load = async () => { try { const r = await api("/share"); if (box.isConnected) draw(r); } catch (e) { toast(e.message, true); } };
  const draw = r => {
    box.textContent = "";
    const at = ip => `http://${ip}:${r.port}/v1`, shared = r.models.filter(m => m.on), secret = el("code", { class: "grow", style: "overflow-wrap:anywhere" }, "•".repeat(24));
    let shown = false;
    const show = el("button", { class: "btn sm", onclick: () => { shown = !shown; secret.textContent = shown ? r.key : "•".repeat(24); show.textContent = shown ? "Hide" : "Show"; } }, "Show");
    box.append(field("Use your models in other programs", el("button", { class: "switch-row", role: "switch", "aria-checked": String(r.on), onclick: () => change({ on: !r.on }) },
      el("span", { class: "grow" }, "Share models on this network"), el("span", { class: "switch" + (r.on ? " on" : "") }, el("i"))),
      "Any program that works with OpenAI's API can then use the models of this PC, with the names and system prompts you gave them. It can't reach your chats, memories, files or tools. RioFlow has to be running, also with its window closed."));
    if (r.on && !r.running) box.append(el("p", { class: "muted" }, `It is on, but RioFlow couldn't open port ${r.port}. Switch it off and on to try again.`));
    const tick = m => { const b = el("input", { type: "checkbox" }); b.checked = m.on; b.onchange = () => change({ models: r.models.filter(x => x === m ? b.checked : x.on).map(x => x.slot) }); return el("label", { class: "check" }, b, m.id); };
    box.append(field("Shared models", el("div", {}, r.models.length ? r.models.map(tick) : el("span", { class: "muted" }, "There is no model on this PC yet.")),
      "Only models that run on this PC. To rename one or give it a system prompt, press “Name and prompt” in Models & keys."));
    if (!r.on) return;
    box.append(field("Address (base URL)", el("div", {}, r.home ? line(at(r.home), "Address") : null, r.away ? [el("div", { class: "muted small", style: "margin:6px 0" }, "Away from home, through Tailscale"), line(at(r.away), "Address")] : null,
      el("div", { class: "muted small", style: "margin:6px 0" }, "On this PC itself"), line(at("127.0.0.1"), "Address")), "The connection isn't encrypted, so use it on networks you trust."),
    field("API key", el("div", { class: "mem" }, secret, show, copy(r.key, "Key"), el("button", { class: "btn sm", onclick: async () => {
      if (await ask({ title: "Make a new key?", text: "The old key stops working at once. Programs that use it need the new one.", ok: "New key", danger: true }) && await change({ new_key: true })) toast("The new key is ready");
    } }, "New key")), "Whoever has it can use the shared models. Requests take turns with your chats, one at a time."),
    field("Model name", el("div", {}, shared.length ? shared.map(m => line(m.id, "Name")) : el("span", { class: "muted" }, "Tick a model above.")), "What the other program asks for. If you rename the model, use the new name there too."));
  };
  load();
}
