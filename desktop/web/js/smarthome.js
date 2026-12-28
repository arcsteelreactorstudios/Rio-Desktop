"use strict";
/* Settings > Tools: the key for making pictures, and the smart devices RioFlow may use. */

function pictureCard() {
  const key = el("input", { type: "password", autocomplete: "off", "aria-label": "Pollinations key", placeholder: S.state.pictures ? "saved. Type here to replace it" : "sk_…" });
  const save = async value => { try { await api("/pictures/key", { method: "POST", body: { key: value } }); await refreshState(); toast(value ? "Key saved" : "Key removed"); openSettings("mcp"); } catch (e) { toast(e.message, true); } };
  return [el("h3", { style: "margin:20px 0 8px;font-size:14px" }, "Making pictures"),
    el("div", { class: "field line", style: "margin:0" }, key, el("button", { class: "btn", style: "flex:none", onclick: () => key.value.trim() && save(key.value.trim()) }, "Save key"),
      S.state.pictures ? el("button", { class: "btn", style: "flex:none", onclick: () => save("") }, "Remove") : null),
    el("div", { class: "muted", style: "font-size:12.5px;margin-top:6px" }, "With your own key from enter.pollinations.ai, RioFlow can make pictures in a chat. Only the description of the picture is sent there.")];
}
function smartHomeCards() {
  const box = el("div", {}), address = el("input", { type: "text", placeholder: "or its address: 192.168.0.147", "aria-label": "Address of a device" });
  const draw = d => box.replaceChildren(...[...d.connected.map(x => [x, true]), ...d.found.map(x => [x, false])].map(([x, mine]) => el("div", { class: "card" }, el("div", { class: "top" },
    el("span", { class: "nm" }, x.name), el("span", { class: "tag" + (mine ? " ok" : "") }, mine ? "connected" : "found"), el("span", { class: "grow" }),
    el("button", { class: "btn sm" + (mine ? "" : " primary"), onclick: () => mine ? forget(x) : join(x) }, mine ? "Forget" : "Connect")), el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" }, `${x.label}, ${x.host}`))));
  const run = async (path, method, body) => { try { const d = await api(path, { method, body }); draw(d); return d; } catch (e) { toast(e.message, true); return null; } };
  const join = async x => {
    const token = x.kind === "homeassistant" ? await ask({ title: "Home Assistant token", text: "Make a long-lived access token in Home Assistant: your profile, Security. It is saved in Windows Credential Manager.", value: "", secret: true, ok: "Connect" }) : "";
    if (token !== null && await run(`/smart/${x.id}`, "POST", { token })) toast(`RioFlow can now use ${x.name}`);
  };
  const forget = async x => { if (await ask({ title: `Forget “${x.name}”?`, text: "RioFlow can't use it any more.", ok: "Forget", danger: true })) run(`/smart/${x.id}`, "DELETE"); };
  const find = el("button", { class: "btn", style: "flex:none", onclick: async () => {
    find.disabled = true; find.textContent = "Looking…";
    const d = await run("/smart/scan", "POST", address.value.trim() ? { address: address.value.trim() } : {});
    if (d && !d.found.length && !d.connected.length) toast("Nothing found that RioFlow can use");
    find.disabled = false; find.textContent = "Find devices";
  } }, "Find devices");
  run("/smart", "GET");
  return [el("h3", { style: "margin:20px 0 8px;font-size:14px" }, "Smart home"), box, el("div", { class: "field line", style: "margin:8px 0 0" }, address, find),
    el("div", { class: "muted", style: "font-size:12.5px;margin-top:6px" }, "WLED, Shelly, Tasmota, Philips Hue, Roku and Home Assistant in your own network. RioFlow can only use the ones you connect.")];
}
