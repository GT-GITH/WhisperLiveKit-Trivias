// Draaien: node tests/test_recorder_worker.js
// Test de echte recorder_worker.js met blokken van 128 samples, zoals de AudioWorklet ze stuurt.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "../whisperlivekit/web_trivias/recorder_worker.js"), "utf8");
const BLOCK = 128;

function run(rate, seconds, signal) {
  const frames = [];
  const self = { postMessage: m => frames.push(new Int16Array(m.buffer)) };
  vm.runInContext(src, vm.createContext({ self }));
  self.onmessage({ data: { command: "init", config: { sampleRate: rate } } });
  const blocks = Math.round((rate * seconds) / BLOCK);
  for (let b = 0; b < blocks; b++) {
    const x = Float32Array.from({ length: BLOCK }, (_, i) => signal(b * BLOCK + i, rate));
    self.onmessage({ data: { command: "record", buffer: x.buffer, gateOpen: true } });
  }
  assert(frames.every(f => f.length > 0), "leeg frame verstuurd");
  return { out: frames.flatMap(f => Array.from(f, v => v / 32768)), real: (blocks * BLOCK) / rate };
}

const tone = f => (n, rate) => 0.5 * Math.sin((2 * Math.PI * f * n) / rate);
const rmsDb = y => 10 * Math.log10(y.reduce((a, v) => a + v * v, 0) / y.length / 0.125);

for (const rate of [48000, 44100, 96000, 32000, 24000, 16000, 8000]) {
  // Lengte: ook na 5 minuten hooguit de filterwachttijd (< 6 ms) verschil, dus geen drift.
  const { out, real } = run(rate, 300, tone(440));
  const diffMs = (out.length / 16000 - real) * 1000;
  assert(Math.abs(diffMs) < 6, `${rate}: ${diffMs} ms verschil`);

  // Golfvorm: gelijk aan de ideale 16 kHz-toon, ook aan het eind (geen drift, geen verschuiving).
  let err = 0;
  for (let n = out.length - 16000; n < out.length; n++) {
    err = Math.max(err, Math.abs(out[n] - 0.5 * Math.sin((2 * Math.PI * 440 * n) / 16000)));
  }
  assert(err < 0.002, `${rate}: golfvormfout ${err}`);

  let alias = "n.v.t.", pass = "n.v.t.";
  if (rate > 16000) {
    pass = rmsDb(run(rate, 2, tone(6500)).out.slice(1600));
    assert(Math.abs(pass) < 0.5, `${rate}: 6,5 kHz ${pass} dB`);
    alias = rmsDb(run(rate, 2, tone(10000)).out.slice(1600));
    assert(alias < -60, `${rate}: 10 kHz vouwt terug op ${alias} dB`);
  }
  console.log(`OK ${rate} Hz: ${diffMs.toFixed(2)} ms na 5 min, golfvormfout ${err.toFixed(5)}, 6,5 kHz ${pass} dB, 10 kHz ${alias} dB`);
}
