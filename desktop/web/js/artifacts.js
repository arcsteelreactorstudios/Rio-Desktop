"use strict";
/* Artifacts: what RioFlow shows in the chat. Pages run in a sealed frame with an origin of its own: no access to RioFlow's
   page, key or API, and no connections of their own except to load well-known libraries. */

const LIBS = "https://cdnjs.cloudflare.com https://cdn.jsdelivr.net https://unpkg.com";
const FRAME_RULES = `default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob: ${LIBS}; style-src 'unsafe-inline' ${LIBS} https://fonts.googleapis.com; font-src data: ${LIBS} https://fonts.gstatic.com; img-src data: blob:; media-src data: blob:; worker-src blob:; form-action 'none'; base-uri 'none'`;
const noEnd = s => s.replace(/<\/script/gi, "<\\/script");
const FRAME_BODY = {
  "3d": s => scene3d(s),
  html: s => s,
  svg: s => `<style>body{display:grid;place-items:center;padding:12px;box-sizing:border-box}svg{max-width:100%;height:auto}</style>${s}`,
  mermaid: s => `<style>body{padding:12px}</style><pre class="mermaid">${esc(s)}</pre><script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"><\/script><script>window.mermaid ? (mermaid.initialize({ startOnLoad: false }), mermaid.run().catch(e => rioSays({ error: e.message || String(e) }))) : rioSays({ error: "The diagram tool couldn't be loaded. It needs the internet." })<\/script>`,
  react: s => {
    const name = s.match(/export\s+default\s+(?:function|class)\s+(\w+)/)?.[1] || s.match(/export\s+default\s+(\w+)\s*;?\s*$/m)?.[1] || "App";
    const code = s.replace(/^\s*import\s[^;]*?from\s*["'][^"']+["'];?/gm, "").replace(/export\s+default\s+(?=function|class)/, "").replace(/export\s+default\s+\w+\s*;?\s*$/m, "");
    return `<div id="root"></div><script src="https://cdnjs.cloudflare.com/ajax/libs/react/18.3.1/umd/react.production.min.js"><\/script><script src="https://cdnjs.cloudflare.com/ajax/libs/react-dom/18.3.1/umd/react-dom.production.min.js"><\/script><script src="https://unpkg.com/@babel/standalone@7/babel.min.js"><\/script><script type="text/babel">const { useState, useEffect, useRef, useMemo, useCallback, useReducer, useContext, createContext, Fragment } = React;\n${noEnd(code)}\nReactDOM.createRoot(document.getElementById("root")).render(<${name} />);<\/script>`;
  },
};
const FRAME_HEAD = `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${FRAME_RULES}"><meta name="viewport" content="width=device-width"><style>body{margin:0;background:#fff;color:#1b1c1e;font:15px/1.5 system-ui,sans-serif}</style><script>window.RioPhone=undefined;const rioSays=m=>parent.postMessage({rio:m},"*");addEventListener("error",e=>rioSays({error:e.message||"A part of this page couldn't be loaded."}),true);addEventListener("unhandledrejection",e=>rioSays({error:String(e.reason?.message||e.reason)}));addEventListener("load",()=>{const f=()=>rioSays({height:Math.ceil(Math.max(document.body.scrollHeight,document.body.getBoundingClientRect().height))});f();new ResizeObserver(f).observe(document.body);setTimeout(f,800)})<\/script>`;

const frames = new Map();                                    // frame -> what to do with its messages
addEventListener("message", e => { if (e.data?.rio) for (const [f, on] of frames) if (f.contentWindow === e.source) on(e.data.rio); });
const whenSeen = new IntersectionObserver(all => { for (const e of all) if (e.isIntersecting) { whenSeen.unobserve(e.target); e.target._draw?.(); } }, { rootMargin: "300px" });

function artifactFrame(kind, source, title, says) {
  for (const f of frames.keys()) if (!f.isConnected && f._seen) frames.delete(f);
  const f = el("iframe", { class: "art-frame", sandbox: "allow-scripts", title, referrerpolicy: "no-referrer" });
  f.srcdoc = FRAME_HEAD + FRAME_BODY[kind](source); f.onload = () => { f._seen = true; };
  frames.set(f, says);
  return f;
}
/** The card in the chat: drawn when it comes into view, with its code one press away. */
function artifactCard(a) {
  const url = `/artifacts/${a.artifact}`, view = el("div", { class: "art-view" }), bad = el("div", { class: "art-bad hidden", role: "alert" });
  let source = "", code = false;
  const says = big => m => {
    if (m.height && !big) { const f = $("iframe", view); if (f) f.style.height = Math.min(560, Math.max(80, +m.height || 0)) + "px"; scrollEnd(); }
    if (m.error && bad.classList.contains("hidden")) {
      const text = String(m.error).slice(0, 300); bad.classList.remove("hidden");
      bad.append(el("span", { class: "grow" }, text), el("button", { class: "btn sm", onclick: () => { const i = $("#input"); i.value = `“${a.title}” shows this error: ${text}\nPlease fix it.`; i.dispatchEvent(new Event("input")); i.focus(); } }, "Ask RioFlow to fix it"));
    }
  };
  const drawn = big => a.kind === "picture" ? el("img", { src: imageUrl(a.artifact), alt: a.title })
    : a.kind === "markdown" ? el("div", { class: "md art-md", html: md(source) })
    : code || a.kind === "code" ? el("div", { class: "md art-md", html: md("```" + (a.language || a.kind) + "\n" + source.replace(/```/g, "``\u200b`") + "\n```") })
    : artifactFrame(a.kind, source, a.title, says(big));
  const draw = () => view.replaceChildren(drawn(false));
  const toggle = ["html", "svg", "mermaid", "react", "markdown", "3d"].includes(a.kind) ? el("button", { class: "btn sm", onclick: () => { code = !code; toggle.textContent = code ? "View" : "Code"; code ? view.replaceChildren(el("div", { class: "md art-md", html: md("```" + a.kind + "\n" + source.replace(/```/g, "``\u200b`") + "\n```") })) : draw(); } }, "Code") : null;
  const card = el("div", { class: "art" }, el("div", { class: "art-head" }, el("span", { class: "nm grow" }, a.title), toggle,
    !isMember() && el("button", { class: "btn sm", title: "Save a copy in the PC's Downloads folder", onclick: () => api(url + "/save", { method: "POST", body: { title: a.title, language: a.language || "" } }).then(r => toast(`Saved to Downloads: ${r.name}`)).catch(e => toast(e.message, true)) }, "Save"),
    el("button", { class: "btn sm", onclick: () => { code = false; if (toggle) toggle.textContent = "Code";
      modal([el("div", { class: "m-head" }, a.title, el("span", { class: "grow" }), el("button", { class: "icon-btn", onclick: closeModal }, icon("i-close"))), el("div", { class: "art-big" }, drawn(true))]); $("#modalCard").classList.add("art-modal"); } }, "Enlarge")), view, bad);
  card._draw = async () => {
    try {
      if (a.kind !== "picture") source = (await api(url)).text;
      draw();
    } catch { view.textContent = "This is no longer there."; }
  };
  whenSeen.observe(card);
  return card;
}
