"use strict";
/* Settings > Tools: the tools RioFlow made for itself. Look at them, change, try, add or delete them. */

const TOOL_LANGS = { python: "Python", powershell: "PowerShell", bash: "Bash", javascript: "JavaScript (Node.js)" };
function ownToolCards() {
  const all = S.state.own_tools, here = !S.state.on_phone;
  return [el("h3", { style: "margin:20px 0 8px;font-size:14px" }, "Tools RioFlow made"),
    all.length ? "" : el("p", { class: "muted", style: "font-size:12.5px;margin:0" }, "None yet. Ask RioFlow in Code mode, for example: “Make yourself a tool that opens ChatGPT with a question. Try it, then save it.”"),
    ...all.map(t => el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, t.name), el("span", { class: "tag" }, TOOL_LANGS[t.language]),
      t.missing.length ? el("span", { class: "tag warn" }, "needs a key") : null, el("span", { class: "grow" }),
      here ? el("button", { class: "btn sm", onclick: () => ownToolForm(t.name) }, "Edit") : null,
      el("button", { class: "btn sm", onclick: async () => {
        if (!await ask({ title: `Delete the tool “${t.name}”?`, text: "RioFlow can't use it any more. This can't be undone.", ok: "Delete", danger: true })) return;
        try { await api(`/tools/${t.name}`, { method: "DELETE" }); } catch (e) { toast(e.message, true); }
        await refreshState(); openSettings("mcp");
      } }, "Delete")), el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" }, t.about))),
    here ? el("button", { class: "btn", style: "margin-top:8px", onclick: () => ownToolForm() }, "Add tool") : el("p", { class: "muted small" }, "Tools can be added and changed on the PC.")];
}
async function ownToolForm(name) {
  let t = { name: "", about: "", language: "python", arguments: {}, keys: [], code: "" };
  if (name) try { t = await api(`/tools/${name}`); } catch (e) { return toast(e.message, true); }
  const nm = el("input", { type: "text", value: t.name, placeholder: "ask-chatgpt" }), about = el("input", { type: "text", value: t.about, placeholder: "Opens ChatGPT in the browser with a question" });
  const lang = el("select", {}, Object.entries(TOOL_LANGS).map(([k, v]) => el("option", { value: k, selected: t.language === k }, v)));
  const args = el("textarea", { class: "mono", style: "min-height:60px", placeholder: "question: what to ask" }, Object.entries(t.arguments).map(([k, v]) => `${k}: ${v}`).join("\n"));
  const code = el("textarea", { class: "mono", spellcheck: "false", style: "min-height:240px;white-space:pre;overflow:auto", placeholder: "import json, sys\nargs = json.load(sys.stdin)\nprint(args[\"question\"])" }, t.code);
  const keys = el("input", { type: "text", value: t.keys.join(", "), placeholder: "optional: OPENAI_API_KEY" });
  const tryWith = el("textarea", { class: "mono", style: "min-height:44px" }, JSON.stringify(Object.fromEntries(Object.keys(t.arguments).map(k => [k, ""]))));
  const out = el("pre", { class: "tool-out hidden", "aria-live": "polite" });
  const draft = () => ({ name: nm.value, about: about.value, language: lang.value, code: code.value, keys: keys.value.split(",").map(k => k.trim()).filter(Boolean),
    arguments: Object.fromEntries(args.value.split("\n").filter(l => l.trim()).map(l => { const i = l.indexOf(":"); return i < 0 ? [l.trim(), ""] : [l.slice(0, i).trim(), l.slice(i + 1).trim()]; })) });
  const test = el("button", { class: "btn" }, "Try it"), save = el("button", { class: "btn primary" }, "Save");
  test.onclick = async () => {
    let given; try { given = JSON.parse(tryWith.value || "{}"); } catch { return toast("“Try it with” isn't valid JSON", true); }
    test.disabled = true; out.classList.remove("hidden"); out.textContent = "Running…";
    try { const r = await api("/tools/try", { method: "POST", body: { ...draft(), try_with: given } }); out.textContent = r.error || (r.exit_code ? `Failed (code ${r.exit_code})\n` : "") + r.output; }
    catch (e) { out.textContent = e.message; }
    test.disabled = false; out.scrollIntoView({ block: "nearest" });
  };
  save.onclick = async () => {
    save.disabled = true;
    try { const r = await api("/tools", { method: "POST", body: { ...draft(), was: name || "" } }); toast(`Saved ${r.name}`); await refreshState(); openSettings("mcp"); }
    catch (e) { toast(e.message, true); save.disabled = false; }
  };
  const missing = S.state.own_tools.find(x => x.name === name)?.missing || [];
  modal([el("div", { class: "m-head" }, name ? "Edit tool" : "New tool", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))),
    el("div", { class: "m-content" }, el("div", { class: "row2" }, field("Name", nm), field("Language", lang)), field("What it does", about, "RioFlow reads this to know when to use it."),
      field("What it takes", args, "One per line: name, colon, what it is for."), field("Code", code, "It gets these as JSON on standard input, and what it prints is the answer."),
      field("Keys it needs", keys, "Only the names. The keys themselves are kept in Windows Credential Manager and reach the tool as environment variables."),
      ...t.keys.map(k => { const v = el("input", { type: "password", autocomplete: "off", placeholder: missing.includes(k) ? "not entered yet" : "saved. Type here to replace it" });
        return field(k, el("div", { style: "display:flex;gap:8px" }, v, el("button", { class: "btn", style: "flex:none", onclick: async () => { if (!v.value.trim()) return; try { await api("/tools/key", { method: "POST", body: { key: k, value: v.value.trim() } }); v.value = ""; v.placeholder = "saved. Type here to replace it"; toast("Key saved"); await refreshState(); } catch (e) { toast(e.message, true); } } }, "Save key"))); }),
      field("Try it with", tryWith), out),
    el("div", { class: "m-foot" }, el("button", { class: "btn", onclick: () => openSettings("mcp") }, "Back"), test, save)]);
}
