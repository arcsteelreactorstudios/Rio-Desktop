/* Hands the microphone's sound to voice.js in pieces of 32 ms (512 samples at 16 kHz). */
registerProcessor("rio-mic", class extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(512); this.n = 0; }
  process([[sound]]) {
    for (const x of sound || []) {
      this.buf[this.n++] = x;
      if (this.n === 512) { this.port.postMessage(this.buf.slice()); this.n = 0; }
    }
    return true;
  }
});
