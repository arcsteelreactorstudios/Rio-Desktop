"use strict";
/* Going back to one of your messages: the conversation, the files RioFlow changed since, or both. */

function rewindButton(ts) {
  return el("button", { class: "icon-btn copy-msg rewind-msg", title: "Rewind to this message", onclick: () => rewindTo(ts) }, icon("i-undo", "ic sm"));
}
async function rewindTo(ts) {
  const id = S.chat?.id; if (!id) return;
  if (S.running) return toast("RioFlow is working. Stop it first, then rewind.", true);
  let r;
  try { r = await api(`/chats/${id}/rewind?ts=${ts}`); } catch (e) { return toast(e.message, true); }
  const code = r.files.length > 0;
  const pick = el("select", { class: "ask-in", "aria-label": "Restore", disabled: !code },
    (code ? [["both", "Code and conversation"], ["chat", "Conversation only"], ["code", "Code only"]] : [["chat", "Conversation only"]]).map(([v, t]) => el("option", { value: v }, t)));
  const about = el("div", { class: "ask-x small" }), list = el("div", { class: "rewind-files" }, r.files.map(f => el("div", { title: f.path }, el("span", { class: "grow" }, f.path.split(/[\\/]/).pop()),
    el("span", { class: "muted" }, f.partly ? "only partly: too many changes" : f.deletes ? "is deleted: RioFlow made it" : "goes back"), f.changed && el("span", { class: "warn" }, "changed since, maybe by you"))));
  const draw = () => {
    list.classList.toggle("hidden", !code || pick.value === "chat");
    about.textContent = pick.value === "chat" ? (code ? "This message and everything after it leave the chat. Files stay as they are now." : "This message and everything after it leave the chat. RioFlow changed no files since then that it can put back.")
      : (pick.value === "both" ? "This message and everything after it leave the chat. " : "The chat stays as it is. ") + "These files go back to how they were. Later changes to them are lost, including yours. Changes made by commands stay.";
  };
  pick.onchange = draw; draw();
  const form = el("form", { onsubmit: e => { e.preventDefault(); box.close("ok"); } }, el("div", { class: "ask-t" }, "Rewind to this message?"),
    el("div", { class: "rewind-said" }, shownText(r.text).trim() || "Picture"), el("div", { class: "ask-x" }, "Restore"), pick, list, about,
    el("div", { class: "ask-b" }, el("button", { class: "btn", type: "button", onclick: () => box.close() }, "Cancel"), el("button", { class: "btn primary", type: "submit" }, "Rewind")));
  const box = el("dialog", { class: "ask", "aria-label": "Rewind to this message?" }, form);
  box.addEventListener("keydown", e => e.stopPropagation());
  box.addEventListener("mousedown", e => { if (e.target === box) box.close(); });
  box.addEventListener("close", async () => {
    box.remove();
    if (box.returnValue !== "ok") return;
    const what = pick.value;
    try {
      const done = await api(`/chats/${id}/rewind`, { method: "POST", body: { ts, what } });
      if (what !== "code") await giveBack(id, r);
      if (S.chat?.id === id) await openChat(id, true);
      refreshState();
      toast(done.failed.length ? `Couldn't put back: ${done.failed.join(", ")}` : what === "chat" ? "Went back in the chat" : `${done.files} ${done.files === 1 ? "file" : "files"} put back`, !!done.failed.length);
    } catch (e) { toast(e.message, true); }
  });
  document.body.append(box); box.showModal();
}
/** The message goes back into the box, to change it and send it again. */
async function giveBack(id, r) {
  const files = [], text = r.text.replace(/\n\n<(voice_mode|deep_research|files_changed)>[\s\S]*?<\/\1>/g, "").replace(/\n\n<attached_file name="([^"]*)">\n([\s\S]*?)\n<\/attached_file>/g, (_, name, t) => { files.push({ name, text: t }); return ""; });
  for (const n of r.images) {
    try { files.push({ name: "Picture", image: await pictureOf(await (await fetch(imageUrl(n))).blob()) }); } catch { toast("A picture of that message is gone", true); }
  }
  if (S.chat?.id !== id || input.value.trim() || S.attachments.length) return;      // what you are typing stays
  input.value = text; S.attachments = files; renderAttachments(); autosize(); updateSend();
  if (r.research && !S.research) setResearch(true);
}
