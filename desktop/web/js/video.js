"use strict";
/* A video that teaches an automation is taken apart here, in the page: into a picture of every moment where something
   changed, and its sound. Only those go to RioFlow; the video file stays where it is. */

const VIDEO = { longest: 2 * 3600, most: 300, minute: 20, wide: 1280, rate: 16000, step: 0.5, piece: 3200000, big: 1e9, fast: 3 };

/** file: the video. tell(text): how far it is. Returns {pictures, moments}: how many were kept, and how many looked different. */
async function sendVideo(aid, file, tell) {
  const video = el("video", { muted: true, playsinline: true, preload: "auto" }), url = URL.createObjectURL(file);
  video.muted = true;
  try {
    await new Promise((ok, no) => { video.onloadeddata = ok; video.onerror = () => no(new Error("This video can't be opened here. Save it as MP4 (H.264) and try again.")); video.src = url; });
    if (!video.videoWidth) throw new Error("There is no picture in this file, or it can't be opened here.");
    if (!Number.isFinite(video.duration)) await videoAt(video, 1e9);              // some recordings only know their length once they were played to the end
    const length = Number.isFinite(video.duration) ? video.duration : video.currentTime;
    if (length > VIDEO.longest) throw new Error("This video is longer than 2 hours. Cut it into parts, one automation for each.");
    tell("Reading the sound…");
    const sound = await videoSound(file) || await videoPlayed(video, length, tell);
    if (!sound && !await ask({ title: "Go on without sound?", text: "RioFlow found no sound that it can read in this video. It can still learn from the pictures.", ok: "Go on" })) return null;
    await api(`/automations/${aid}/video`, { method: "POST" });
    const { keep, moments } = await videoMoments(video, length, tell);
    const scale = Math.min(1, VIDEO.wide / video.videoWidth), canvas = el("canvas", { width: Math.round(video.videoWidth * scale), height: Math.round(video.videoHeight * scale) }), pen = canvas.getContext("2d");
    for (const [i, at] of keep.entries()) {
      tell(`Sending picture ${i + 1} of ${keep.length}…`);
      await videoAt(video, at);
      pen.drawImage(video, 0, 0, canvas.width, canvas.height);
      await sendPiece(`/automations/${aid}/picture?at=${at.toFixed(2)}`, await new Promise(done => canvas.toBlob(done, "image/jpeg", 0.85)));
    }
    for (let i = 0; sound && i < sound.byteLength; i += VIDEO.piece) {
      tell(`Sending the sound, ${Math.floor(100 * i / sound.byteLength)}%…`);
      await sendPiece(`/automations/${aid}/sound?start=${i}`, new Blob([sound.slice(i, i + VIDEO.piece)]));
    }
    return { pictures: keep.length, moments, sound: !!sound };
  } finally { video.removeAttribute("src"); video.load(); URL.revokeObjectURL(url); }
}
async function videoAt(video, at) {
  if (Math.abs(video.currentTime - at) < 0.001 && video.readyState >= 2) return;
  await new Promise((ok, no) => {
    const late = setTimeout(() => no(new Error("The video got stuck while it was read. Try it again, or save it as MP4.")), 20000);
    video.onseeked = () => { clearTimeout(late); ok(); };
    video.currentTime = at;
  });
}
/** Every moment that looks different from the last one that was kept. More than fit: half of them spread over the whole video,
    the most changed one of each stretch, so that no part is missed; then those where the most changed. */
async function videoMoments(video, length, tell) {
  const w = 160, h = 90, small = el("canvas", { width: w, height: h }).getContext("2d", { willReadFrequently: true });
  const step = Math.max(VIDEO.step, length / 3600), found = [], end = Math.max(0, length - 0.05);
  let last = null;
  for (let at = 0; ; at = Math.min(at + step, end)) {
    await videoAt(video, at);
    small.drawImage(video, 0, 0, w, h);
    const px = small.getImageData(0, 0, w, h).data, now = new Uint8Array(w * h);
    let other = 0;
    for (let i = 0; i < now.length; i++) {
      now[i] = (px[i * 4] * 3 + px[i * 4 + 1] * 6 + px[i * 4 + 2]) / 10;
      if (last && Math.abs(now[i] - last[i]) > 20) other++;
    }
    if (!last || other >= 16) { found.push({ at, other: last ? other : 1e9 }); last = now; }        // 16 of 14400 points: about one typed word
    else if (at >= end && other) found.push({ at, other: 1e9 });                                    // how it ends always counts
    tell(`Looking through the video, ${Math.floor(100 * at / (end || 1))}%…`);
    if (at >= end) break;
  }
  const most = Math.max(VIDEO.most, Math.round(length / 60 * VIDEO.minute)), ranked = [...found].sort((a, b) => b.other - a.other);
  let keep = found;
  if (found.length > most) {
    const stretch = new Map();
    for (const f of ranked) { const n = Math.floor(f.at / (length / (most / 2))); if (!stretch.has(n)) stretch.set(n, f); }
    keep = [...new Set([...stretch.values(), ...ranked])].slice(0, most);
  }
  return { keep: keep.map(f => f.at).sort((a, b) => a - b), moments: found.length };
}
/** 16 kHz, 16-bit, one channel; null when there is none. */
async function videoSound(file) {
  if (file.size > VIDEO.big) return null;                     // it doesn't fit into memory: videoPlayed
  let sound;
  try { sound = await new OfflineAudioContext(1, 1, VIDEO.rate).decodeAudioData(await file.arrayBuffer()); } catch { return null; }
  if (!sound.length) return null;
  const all = Array.from({ length: sound.numberOfChannels }, (_, c) => sound.getChannelData(c)), out = new Int16Array(sound.length);
  for (let i = 0; i < out.length; i++) {
    let v = 0;
    for (const c of all) v += c[i];
    out[i] = Math.max(-1, Math.min(1, v / all.length)) * 32767;
  }
  return out.buffer;
}
/** The sound of a file that is too big to open at once: it is played, silently and three times as fast. 48000 samples a second
    at that speed are exactly 16000 of the video. null when it has no sound. */
async function videoPlayed(video, length, tell) {
  const ctx = new AudioContext({ sampleRate: VIDEO.rate * VIDEO.fast }), out = new Int16Array(Math.ceil((length + 1) * VIDEO.rate));
  try {
    await ctx.resume();
    await ctx.audioWorklet.addModule("js/mic-worklet.js");
    const from = ctx.createMediaElementSource(video), node = new AudioWorkletNode(ctx, "rio-mic", { numberOfOutputs: 0 });
    let at = 0, loud = false;
    node.port.onmessage = e => {
      if (video.paused || video.seeking) return;
      const got = e.data, now = Math.round(video.currentTime * VIDEO.rate) - got.length;
      if (Math.abs(now - at) > VIDEO.rate * .4) at = Math.max(0, now);        // it had to wait for the disk: go by the video's own clock
      for (let i = 0; i < got.length && at < out.length; i++) { const v = Math.max(-1, Math.min(1, got[i])); if (v) loud = true; out[at++] = v * 32767; }
    };
    from.connect(node);
    video.muted = false; video.preservesPitch = false; video.playbackRate = VIDEO.fast;
    await videoAt(video, 0);
    await video.play();
    for (let last = -1, still = 0; !video.ended && video.currentTime < length - .05;) {
      await new Promise(done => setTimeout(done, 500));
      if (video.error) throw new Error("The video got stuck while its sound was read. Try it again, or save it as MP4.");
      if (video.currentTime > 6 && video.webkitAudioDecodedByteCount === 0) return null;
      still = video.currentTime === last ? still + 1 : 0; last = video.currentTime;
      if (still === 20 || video.paused && !video.ended) video.play().catch(() => { });
      if (still > 120) throw new Error("The video got stuck while its sound was read. Try it again, or save it as MP4.");
      tell(`Listening to the video, ${Math.floor(100 * video.currentTime / length)}% (about ${Math.max(1, Math.ceil((length - video.currentTime) / VIDEO.fast / 60))} min left)…`);
    }
    return loud ? out.buffer : null;
  } finally { video.pause(); video.playbackRate = 1; ctx.close(); }
}
async function sendPiece(path, blob) {
  for (let tries = 0; ; tries++) {                            // a phone or laptop can lose the network for a moment
    const r = await fetch("/api" + path, { method: "POST", headers: { "X-Rio-Token": TOKEN }, body: blob }).catch(() => null);
    if (r?.ok) return;
    if (r && r.status < 500 || tries >= 4) throw new Error((await r?.json().catch(() => ({})))?.error || "RioFlow on the PC didn't answer");
    await new Promise(done => setTimeout(done, 1500));
  }
}
