"use strict";
/* The optional KaliBridge add-on. */

// ------------------------------------------------------------------ KaliBridge
function kaliState(k) {
  return k.busy === "stop" ? ["Stopping", "warn"] : k.busy ? ["Starting", "warn"] : k.connected ? ["Running", "ok"] : k.error ? ["Problem", "bad"] : k.setup ? ["Not running", ""] : ["Not set up", ""];
}
function kaliModal() {
  const body = el("div", { class: "m-content" }), foot = el("div", { class: "m-foot" });
  let size = "small", agreed = false, shown = "";
  const act = async (action, data) => {
    try { S.state.kalibridge = await api(`/kalibridge/${action}`, { method: "POST", body: data || {} }); } catch (e) { toast(e.message, true); }
    draw(); renderDetails();
  };
  const button = (label, action, cls = "", data) => el("button", { class: "btn " + cls, onclick: () => act(action, data && data()) }, label);
  const draw = () => {
    const k = S.state.kalibridge, now = JSON.stringify(k);
    if (now === shown) return;
    shown = now; body.textContent = foot.textContent = "";
    const [text, cls] = kaliState(k);
    body.append(el("p", { class: "muted", style: "margin-top:0" }, "A Kali Linux computer for RioFlow, running in Docker on this PC. RioFlow is its administrator: it can use the terminal, run Python, install tools and reach your network and the internet."));
    if (!k.docker) {
      body.append(el("p", {}, "KaliBridge needs Docker Desktop, which is not on this PC. Install it from docker.com, open it once to accept its terms, then come back here."),
        el("p", { class: "mono" }, "https://www.docker.com/products/docker-desktop/"));
      foot.append(el("button", { class: "btn", onclick: closeModal }, "Close"));
      return;
    }
    if (k.setup || k.busy) body.append(el("div", { class: "card" }, el("div", { class: "top" }, el("span", { class: "nm" }, "KaliBridge"), el("span", { class: "tag " + cls }, text)),
      k.folder ? el("div", { class: "mono muted", style: "margin-top:6px" }, k.folder) : null));
    if (k.busy) {
      body.append(el("p", {}, (k.step || "Working") + "…"), el("pre", { class: "kali-log" }, k.log.join("\n")),
        el("p", { class: "muted small" }, "The first setup can take from a few minutes to over half an hour. You can close this and keep using RioFlow, but leave RioFlow open."));
      foot.append(el("button", { class: "btn", onclick: closeModal }, "Hide"), k.busy === "start" ? button("Cancel", "cancel") : "");
      return;
    }
    if (k.error) body.append(el("div", { class: "mcp-err", style: "margin:0 0 12px" }, k.error));
    body.append(el("p", { class: "muted small" }, S.state.settings.permission_mode === "auto"
      ? "Auto-approve is on, so RioFlow runs commands in Kali without asking you. KaliBridge itself never asks and has no list of allowed targets."
      : "RioFlow asks before each command in Kali, because Permissions is set to Ask first. KaliBridge itself never asks and has no list of allowed targets."));
    if (k.setup) {
      foot.append(k.connected ? button("Stop", "stop") : "", k.connected ? button("Open dashboard on this PC", "dashboard") : "",
        k.connected ? el("button", { class: "btn primary", onclick: closeModal }, "Done") : button(k.error ? "Try again" : "Start", "start", "primary"));
      return;
    }
    const go = button("Set up and start", "start", "primary", () => ({ size })); go.disabled = !agreed;
    const pick = el("select", { onchange: e => { size = e.target.value; } }, el("option", { value: "small", selected: size === "small" }, "Small: about 2 GB, RioFlow adds tools when it needs them"),
      el("option", { value: "full", selected: size === "full" }, "Full: about 15 GB, with Kali's standard tools"));
    const ok = el("input", { type: "checkbox", onchange: e => { agreed = e.target.checked; go.disabled = !agreed; } }); ok.checked = agreed;
    body.append(field("Size", pick, "It is downloaded and built on this PC. If KaliBridge is already here, RioFlow uses that one instead."),
      el("label", { class: "check" }, ok, "I will only test systems that I own or have permission to test"));
    foot.append(el("button", { class: "btn", onclick: closeModal }, "Not now"), go);
  };
  modal([el("div", { class: "m-head" }, "KaliBridge", el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))), body, foot], true);
  draw();
  const timer = setInterval(async () => {
    if (!body.isConnected || $("#modal").classList.contains("hidden")) return clearInterval(timer);
    if (S.state.kalibridge.busy) await refreshState().catch(() => { });
    draw();
  }, 1500);
}
