"use strict";
/* Voice mode: listens until you stop talking, sends what you said, and reads the reply aloud while RioFlow still writes it. */

const V = {
  on: false, muted: false, mic: null, ears: null, mouth: null, clock: 0,
  floor: .004, loud: 0, quiet: 0, before: [], take: null, hearing: 0,       // the sound coming in
  pos: 0, fed: 0, text: "", code: false, first: true, tools: false, hush: false, told: new Set(),      // the reply being read
  turn: 0, line: Promise.resolve(), waiting: 0, until: 0, playing: [],      // the sound going out
};
const PIECE = 32, talking = () => V.waiting > 0 || (V.mouth && V.until > V.mouth.currentTime);
const voiceFetch = (path, body, type) => fetch("/api/voice/" + path, { method: "POST", headers: { "X-Rio-Token": TOKEN, "Content-Type": type }, body });

// ------------------------------------------------------------------ on and off
$("#voiceBtn").onclick = () => (V.on ? stopVoice() : startVoice());
$("#voiceEnd").onclick = () => stopVoice();
$("#voiceMute").onclick = () => { V.muted = !V.muted; dropTake(); drawVoice(); };
let voiceStarting = false;
async function startVoice() {
  if (V.on || voiceStarting) return;
  voiceStarting = true;
  try {
    V.mouth ||= new AudioContext(); V.mouth.resume();                       // here: a page may only make sound after a click
    if (!(await voiceFiles())) return;
    if (!navigator.mediaDevices?.getUserMedia) return toast("This browser doesn't let RioFlow use a microphone.", true);
    try { V.mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } }); }
    catch (e) {
      return toast(e.name === "NotFoundError" ? "There is no microphone on this device." : window.RioPhone ? "RioFlow can't use the microphone. Allow it in Android's settings for RioFlow. If it isn't listed there, update the phone app: connect the phone to the PC and press Connect phone." : "RioFlow can't use the microphone. Allow it for this app, also in Windows' privacy settings.", true);
    }
    V.ears = new AudioContext({ sampleRate: 16000 });
    await V.ears.audioWorklet.addModule("js/mic-worklet.js");
    const node = new AudioWorkletNode(V.ears, "rio-mic", { numberOfOutputs: 0 });
    node.port.onmessage = e => hearPiece(e.data);
    V.ears.createMediaStreamSource(V.mic).connect(node);
    V.mic.getTracks()[0].onended = () => { if (V.on) { stopVoice(); toast("The microphone was disconnected.", true); } };
    Object.assign(V, { on: true, muted: false, floor: .004, loud: 0, quiet: 0, before: [], take: null, text: "", code: false, first: true, hush: false });
    V.clock = setInterval(drawVoice, 200);
    window.RioPhone?.awake(true);
    $("#voiceBar").classList.remove("hidden"); $("#voiceBtn").classList.add("on"); drawVoice();
    voiceFetch("warm", "", "application/json").catch(() => { });
  } catch (e) { stopVoice(); toast(e.message || "Voice mode couldn't start", true); } finally { voiceStarting = false; }
}
function stopVoice() {
  V.on = false; clearInterval(V.clock); dropTake(); shutUp();
  if (V.mic) V.mic.getTracks()[0].onended = null;
  V.mic?.getTracks().forEach(t => t.stop()); V.ears?.close(); V.mic = V.ears = null;
  window.RioPhone?.awake(false);
  $("#voiceBar").classList.add("hidden"); $("#voiceBtn").classList.remove("on");
}
async function voiceFiles() {                                // the first time: download the voice
  let v = await api("/voice");
  if (v.ready) return true;
  if (v.done == null) {
    if (!(await ask({ title: "Download RioFlow's voice?", text: `Voice mode needs ${(v.size / 1e9).toFixed(1)} GB of files on the PC, one time only. After that it works without the internet, and what you say stays between your devices.`, ok: "Download" }))) return false;
    v = await api("/voice/download", { method: "POST" });
  }
  toast("Downloading the voice. The microphone button shows how far it is.");
  const note = $("#voiceBtn span");
  while (!v.ready && !v.error) {
    note.textContent = `${Math.floor(100 * (v.done || 0) / v.size)}%`;
    await new Promise(r => setTimeout(r, 1000));
    v = await api("/voice").catch(() => v);
  }
  note.textContent = "";
  toast(v.error || "RioFlow's voice is ready. Press the microphone to talk.", !!v.error);
  return false;
}
function drawVoice() {
  const state = V.muted ? "muted" : V.take ? "hearing" : V.hearing ? "reading" : talking() ? "talking" : S.chat && S.running ? "working" : "listening";
  $("#voiceBar").dataset.state = state;
  const label = { muted: "Microphone off", hearing: "Hearing you", reading: "Got it", talking: "Talking. Just speak to interrupt", working: "Working on it", listening: "Listening" }[state];
  if ($("#voiceState").textContent !== label) $("#voiceState").textContent = label;
  $("#voiceMute").textContent = V.muted ? "Unmute" : "Mute"; $("#voiceMute").setAttribute("aria-pressed", String(V.muted));
}

// ------------------------------------------------------------------ hearing
function dropTake() { V.take = null; V.before = []; V.loud = V.quiet = 0; }
function hearPiece(piece) {
  if (!V.on || V.muted) return;
  let sum = 0; for (const x of piece) sum += x * x;
  const level = Math.sqrt(sum / piece.length), over = talking();
  $("#voiceDot").style.setProperty("--level", Math.min(1, level * 12).toFixed(2));
  const voiceNow = level > Math.max(over ? .02 : .01, V.floor * (over ? 5 : 3));
  V.floor = level < V.floor ? V.floor * .8 + level * .2 : V.floor * 1.004;                      // follows how noisy the room is
  if (!V.take) {
    V.before.push(piece); if (V.before.length > 14) V.before.shift();
    V.loud = voiceNow ? V.loud + 1 : Math.max(0, V.loud - 1);
    if (V.loud < (over ? 7 : 4)) return;                     // a click or a cough isn't speech
    V.take = V.before; V.before = []; V.quiet = 0;
    if (over) interrupt();
    return;
  }
  V.take.push(piece);
  V.quiet = voiceNow ? 0 : V.quiet + 1;
  if (V.quiet * PIECE < 850 && V.take.length * PIECE < 60000) return;
  const take = V.take; dropTake(); understand(take);
}
async function understand(take) {
  const pcm = new Int16Array(take.length * 512);
  take.forEach((p, i) => p.forEach((x, k) => { pcm[i * 512 + k] = Math.max(-1, Math.min(1, x)) * 32767; }));
  V.hearing++;
  try {
    const r = await voiceFetch("hear", pcm.buffer, "application/octet-stream"), j = await r.json();
    if (!r.ok) throw new Error(j.error);
    if (!V.on || !j.text) return;
    if (S.running && !V.tools && S.aiText?.el) {             // you cut into an answer: the rest of it isn't needed. Work with tools goes on
      await stopRun();
      for (let i = 0; i < 50 && S.running; i++) await new Promise(ok => setTimeout(ok, 100));
    }
    shutUp(); V.hush = S.running;                            // what it still writes is about before you spoke
    await send(j.text);
  } catch (e) { toast(e.message || "RioFlow couldn't hear that. Try again.", true); } finally { V.hearing--; }
}
function interrupt() { V.hush = true; shutUp(); }

// ------------------------------------------------------------------ reading the reply aloud
function voiceChat(id, run) {                                // a chat is drawn: a new one starts at what is written from now on
  if (S.chat?.id !== id) { shutUp(); V.fed = run?.active ? run.said : 0; V.tools = V.hush = false; }
  else if (!run?.active) V.fed = 0;
}
function voiceEvent(ev) {
  if (ev.type === "token") {
    V.pos += ev.text.length;
    if (V.pos <= V.fed) return;                              // read before: the page was drawn again
    const fresh = ev.text.slice(-(V.pos - V.fed)); V.fed = V.pos;
    if (V.on && !V.hush) { V.text += fresh; readOn(); }
    return;
  }
  if (ev.type === "tool_call") V.tools = true;
  if (V.pos < V.fed) return;                                 // the page was drawn again and is still catching up
  if (ev.type === "user") V.hush = false;
  if (["tool_call", "drafting", "user", "done", "error"].includes(ev.type)) readOn(true);
  if (ev.type === "done") { V.fed = V.pos = 0; V.tools = V.hush = false; return; }
  if (!V.on || !["approval", "question", "error"].includes(ev.type)) return;
  const id = ev.approval_id || `${S.chat?.id} ${ev.seq}`;
  if (V.told.has(id)) return;
  V.told.add(id);
  if (ev.type === "question") ev.questions.forEach(q => speakPiece(q.question));
  else speakPiece(ev.type === "approval" ? "I need your okay for the next step. Please look at the screen." : "Something went wrong. Please look at the screen.");
}
const STOP = /(?:[.!?…]+["'”’)*_]*(?=\s)|\n)/g, SHORTS = /(?:\b(?:Mr|Mrs|Ms|Dr|St|vs|etc|e\.g|i\.e)|^\s*\d+)\.$/;
/** The end of the next piece to read, or 0 when it isn't finished. The first piece is short, so that the voice starts soon. */
function pieceEnd(text, first) {
  STOP.lastIndex = 0;
  for (let m; (m = STOP.exec(text));) { const end = m.index + m[0].length; if (/\w/.test(text.slice(0, end)) && !SHORTS.test(text.slice(0, end))) return end; }
  if (first) { const m = /^[\s\S]{18,}?[,;:](?=\s)/.exec(text); if (m) return m[0].length; }
  return text.length > (first ? 70 : 220) ? text.lastIndexOf(" ", first ? 60 : 200) : 0;
}
function readOn(all = false) {
  for (;;) {
    const fence = V.text.indexOf("```");
    if (V.code) {                                            // code isn't read aloud
      if (fence < 0) { V.text = all ? "" : V.text.slice(-2); if (all) V.code = false; break; }
      V.text = V.text.slice(fence + 3); V.code = false; continue;
    }
    const plain = fence < 0 ? V.text : V.text.slice(0, fence), end = pieceEnd(plain, V.first);
    if (end > 0) { speakPiece(plain.slice(0, end)); V.text = V.text.slice(end); continue; }
    if (fence >= 0) { speakPiece(plain); V.text = V.text.slice(fence + 3); V.code = true; continue; }
    if (all) { speakPiece(V.text); V.text = ""; V.first = true; }
    break;
  }
}
/** A piece of a reply the way a person would say it. */
const speakable = t => t.split("\n").filter(l => !/^\s*(\||[-*_=]{3,}\s*$)/.test(l)).join(" ")
  .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/https?:\/\/\S+/g, "the link").replace(/\*\*|__|`/g, "")
  .replace(/[\u{1F602}\u{1F923}\u{1F606}\u{1F639}]+|<laugh>|[*[(](?:laugh|chuckle|giggle)(?:s|ing)?[*\])]|\blo+l\b|\blmao\b|\b(?:ha|he){2,}h?\b[!.]*/giu, " Hahaha! ")
  .replace(/(Hahaha!\s*)+/g, "Hahaha! ").replace(/^\s*(?:#+|[-*+•>]|\d+[.)])\s+/, "").replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
function speakPiece(raw) {
  const text = speakable(raw);
  if (!(V.on || V.aloud) || !/[\p{L}\p{N}]/u.test(text)) return;
  V.first = false; V.waiting++;
  const turn = V.turn;
  V.line = V.line.then(async () => {                         // one after the other; each is made while the one before it plays
    if (turn !== V.turn) return;
    const r = await voiceFetch("say", JSON.stringify({ text: text.slice(0, 600) }), "application/json");
    if (!r.ok) throw new Error((await r.json()).error);
    const wav = await r.arrayBuffer();
    if (!wav.byteLength) return;
    const sound = await V.mouth.decodeAudioData(wav);
    if (turn !== V.turn) return;
    const src = V.mouth.createBufferSource(); src.buffer = sound; src.connect(V.mouth.destination);
    const at = Math.max(V.mouth.currentTime + .02, V.until); src.start(at); V.until = at + sound.duration;
    V.playing.push(src); src.onended = () => { V.playing = V.playing.filter(s => s !== src); };
  }).catch(e => { if (turn === V.turn) toast(`RioFlow couldn't say that: ${e.message}`, true); }).finally(() => { if (turn === V.turn) V.waiting--; });
}
function shutUp() {
  V.turn++; V.aloud = false; V.waiting = 0; V.until = 0; V.text = ""; V.code = false; V.first = true;
  V.playing.forEach(s => { s.onended = null; try { s.stop(); } catch { /* it had ended */ } }); V.playing = [];
}

// ------------------------------------------------------------------ in Settings
function voiceField() {
  const pick = el("select", { "aria-label": "Voice", style: "background:var(--bg-input);border:1px solid var(--line);border-radius:9px;padding:6px 9px" });
  const play = el("button", { class: "btn sm", disabled: true, onclick: async () => {
    play.disabled = true;
    try {
      V.mouth ||= new AudioContext(); V.mouth.resume();
      const r = await voiceFetch("say", JSON.stringify({ text: "Hi, I'm RioFlow. This is how I sound. Hahaha! Not bad, right?", voice: pick.value }), "application/json");
      if (!r.ok) throw new Error((await r.json()).error);
      const src = V.mouth.createBufferSource(); src.buffer = await V.mouth.decodeAudioData(await r.arrayBuffer()); src.connect(V.mouth.destination); src.start();
    } catch (e) { toast(e.message, true); } finally { play.disabled = false; }
  } }, "Listen");
  api("/voice").then(v => { for (const [k, n] of Object.entries(v.voices)) pick.append(el("option", { value: k }, n)); pick.value = S.state.settings.voice; play.disabled = !v.ready; }).catch(e => toast(e.message, true));
  pick.onchange = () => saveSettings({ voice: pick.value }, "Voice changed");
  return field("Voice", el("div", { class: "top" }, pick, play), "Press the microphone next to the send button to talk with RioFlow. It understands English.");
}
