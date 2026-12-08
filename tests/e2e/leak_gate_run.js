// Voert het echte browserfilter uit op RMS-waarden: node leak_gate_run.js in.f32 kanalen uit.u8 [jitter_ms]
// in: float32 [frame][kanaal], 128 samples bij 48 kHz per frame. Kanalen komen in blokjes van
// jitter_ms binnen, zoals berichten op de hoofdthread van een browser.
const fs = require("fs");
const path = require("path");
const { LeakGate, LEAK } = require(path.join(__dirname, "../../whisperlivekit/web_trivias/leak_gate.js"));
Object.assign(LEAK, JSON.parse(process.env.LEAK || "{}")); // om instellingen te vergelijken
const [, , inFile, nStr, outFile, jitter = "0"] = process.argv;
const n = Number(nStr), b = fs.readFileSync(inFile);
const x = new Float32Array(b.buffer, b.byteOffset, b.length / 4);
const frames = x.length / n, out = new Uint8Array(x.length), gate = new LeakGate(), dt = 43 / 16;
const burst = Math.max(1, Math.round(Number(jitter) / dt));
for (let t = 0; t < frames; t += burst)
  for (let i = 0; i < n; i++)
    for (let u = t; u < Math.min(frames, t + burst); u++)
      out[u * n + i] = gate.push(i, x[u * n + i], dt, (t + burst) * dt) ? 1 : 0;
fs.writeFileSync(outFile, out);
