"use strict";
/* Settings > Messengers: RioFlow in Telegram, WhatsApp, Discord and Slack. */

function sMessengers(c) {
  const box = el("div", {}); let was = "", all;
  c.append(note("Write to RioFlow from an app you already have. You make a bot of your own there, and only your account is listened to. Chats, pictures, alerts and approvals work there; the side panel, plans, drawings and voice are only in RioFlow."), box);
  const act = f => async e => { const b = e.currentTarget; b.disabled = true; try { await f(); was = ""; await draw(); } catch (er) { toast(er.message, true); b.disabled = false; } };
  const connected = (k, s, m) => [el("div", { class: "top" }, el("span", { class: "nm" }, s.label), el("span", { class: "tag " + (m.problem ? "warn" : m.paired ? "ok" : "") }, m.problem ? "problem" : m.paired ? "connected" : m.ready ? "one step left" : "connecting"), el("span", { class: "grow" }),
    m.paired ? el("button", { class: "btn sm", onclick: act(() => api(`/messengers/${k}/pair`, { method: "POST" })) }, "Another account") : null,
    el("button", { class: "btn sm", onclick: act(async () => { if (await ask({ title: `Disconnect ${s.label}?`, text: "RioFlow deletes its keys and stops listening there. The bot itself stays until you delete it there.", ok: "Disconnect", danger: true })) await api(`/messengers/${k}`, { method: "DELETE" }); }) }, "Disconnect")),
    el("div", { class: "muted" }, [m.bot, m.paired && `listens to ${m.name || "you"}`, m.problem].filter(Boolean).join(" · ")),
    m.code ? el("div", { class: "pair" }, el("span", {}, `Now write this code to ${m.bot || "the bot"} in ${s.label}:`), el("b", {}, m.code), el("span", { class: "muted small" }, "It is valid for 15 minutes. Whoever sends it first is connected, so don't show it to anyone.")) : !m.paired ? el("button", { class: "btn sm", onclick: act(() => api(`/messengers/${k}/pair`, { method: "POST" })) }, "New code") : null,
    m.verify ? el("div", { class: "muted small", style: "overflow-wrap:anywhere" }, `Verify token for Meta's page: ${m.verify}`) : null];
  const setup = (k, s) => {
    const inputs = Object.entries(s.keys).map(([id, label]) => [id, label, el("input", { type: id === "phone" ? "text" : "password", autocomplete: "off", spellcheck: "false" })]);
    return el("details", { "data-setup": k }, el("summary", {}, el("span", { class: "nm" }, s.label), k === "telegram" ? el("span", { class: "tag ok" }, "easiest") : null), el("ol", { class: "steps-l" }, s.steps.map(t => el("li", {}, t))),
      s.note ? el("p", { class: "warn-t" }, s.note) : null, el("a", { href: s.page, target: "_blank", rel: "noreferrer" }, "Open that page"), ...inputs.map(([, label, i]) => field(label, i)),
      el("button", { class: "btn primary", onclick: act(() => api(`/messengers/${k}`, { method: "POST", body: Object.fromEntries(inputs.map(([id, , i]) => [id, i.value])) })) }, "Connect"));
  };
  const draw = async () => {
    try { all = await api("/messengers"); } catch (e) { if (!all) box.textContent = e.message; return; }
    const now = JSON.stringify(all.connected); if (now === was) return; was = now;
    box.textContent = "";
    box.append(...Object.entries(all.services).map(([k, s]) => el("div", { class: "card msgr" }, all.connected[k] ? connected(k, s, all.connected[k]) : setup(k, s))));
  };
  draw(); const timer = setInterval(() => (box.isConnected ? draw() : clearInterval(timer)), 2000);
}
