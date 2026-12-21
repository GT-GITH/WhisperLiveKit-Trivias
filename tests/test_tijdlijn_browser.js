// Browserkant van de tijdlijn met de echte code: node tests/test_tijdlijn_browser.js
// 1. recorder_worker.js: opnamenummers aaneengesloten, ankers bij start / elke 5 s / na een
//    sprong in de contextpositie (pauze), nr = invoerpositie * 16000 / 48000.
// 2. app.js: frame-opbouw, bufferen tijdens een storing, buffer vol (nr loopt door),
//    nasturen vanaf het opnamenummer van de server (ook midden in een frame), ankers opnieuw.
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");
const WEB = path.join(__dirname, "../whisperlivekit/web_trivias");

// ---------------------------------------------------------------- 1. recorder
function recorder(rate) {
  const uit = [];
  const ctx = { self: { postMessage: (m) => uit.push(m) }, Float32Array, Math, ArrayBuffer, DataView };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(WEB, "recorder_worker.js"), "utf8"), ctx);
  ctx.self.onmessage({ data: { command: "init", config: { sampleRate: rate } } });
  return { uit, blok: (frame, n = 128) => ctx.self.onmessage({ data: { command: "record", buffer: new Float32Array(n).buffer, gateOpen: true, frame } }) };
}

{
  const r = recorder(48000);
  let frame = 5000;
  for (let i = 0; i < 2000; i++) { r.blok(frame); frame += 128; }      // ~5,3 s
  const pauzeNaInvoer = 2000 * 128;
  frame += 48000 * 7;                                                  // 7 s pauze: sprong
  for (let i = 0; i < 400; i++) { r.blok(frame); frame += 128; }
  const audio = r.uit.filter((m) => m.buffer);
  for (let i = 1; i < audio.length; i++) {
    assert.strictEqual(audio[i].nr, audio[i - 1].nr + audio[i - 1].buffer.byteLength / 2, "opnamenummers aaneengesloten");
  }
  const ankers = r.uit.filter((m) => m.anker).map((m) => m.anker);
  assert.strictEqual(ankers[0].nr, 0); assert.strictEqual(ankers[0].ctx_frame, 5000); assert.strictEqual(ankers[0].breuk, false);
  assert.ok(ankers.some((a) => !a.breuk && a.nr >= 80000 && a.nr < 80000 + 43), "anker na 5 s");
  const breuk = ankers.filter((a) => a.breuk);
  assert.strictEqual(breuk.length, 1, "precies één breuk");
  assert.strictEqual(breuk[0].nr, pauzeNaInvoer / 3, "breuk op invoerpositie * 16000/48000");
  console.log("OK   recorder: aaneengesloten nummers, ankers bij start/5 s/pauze");
}

// ---------------------------------------------------------------- 2. app.js (buffer + nasturen)
const app = fs.readFileSync(path.join(WEB, "app.js"), "utf8");
const begin = app.indexOf("const SAMPLES_PER_SEC = 16000;");
const eind = app.indexOf("// --- Kloksynchronisatie");
assert.ok(begin > 0 && eind > begin, "stuk van app.js niet gevonden");
class NepWS { constructor() { this.readyState = 1; this.verzonden = []; } send(d) { this.verzonden.push(d); } }
const ctx = { console, Map, Uint8Array, DataView, JSON, WebSocket: { OPEN: 1 }, PAGINA_ID: "p1",
              buildWebSocketUrl: () => "ws://x/asr?", performance: { now: () => 1 } };
vm.createContext(ctx);
vm.runInContext(app.slice(begin, eind) + "\nthis.api = { createLink, sendAudioFrame, sendText, resendFrom };", ctx);
const A = ctx.api;

function frame(reeks, nr, n) {
  const f = new Uint8Array(7 + n * 2);
  const dv = new DataView(f.buffer);
  dv.setUint8(0, 1); dv.setUint16(1, reeks, true); dv.setUint32(3, nr, true);
  for (let i = 0; i < n; i++) dv.setInt16(7 + i * 2, (nr + i) % 30000, true);
  return f;
}
function kop(d) { const dv = new DataView(d.buffer, d.byteOffset); return [dv.getUint16(1, true), dv.getUint32(3, true), (d.length - 7) / 2]; }

{
  const ws = new NepWS();
  const link = A.createLink(ws, { uid: 1 }, "employee", "s", "r1");
  link.reeksNr = 1;
  let nr = 0;
  const neem = (n) => { A.sendAudioFrame(link, frame(1, nr, n), nr, n); nr += n; };
  for (let i = 0; i < 10; i++) neem(1600);                     // 1 s, verzonden
  A.sendText(link, { type: "anker", nr: 16000, reeks_nr: 1 });
  // storing: bufferen
  ws.readyState = 3; link.reconnecting = true;
  for (let i = 0; i < 10; i++) neem(1600);
  A.sendText(link, { type: "pauze", fase: "start", perf_ms: 5 });
  assert.strictEqual(link.onverstuurd, 16000);
  // buffer vol: kleine limiet via de wachtrij -- vul tot boven de grens
  const grens = 30 * 60 * 16000;
  link.onverstuurd = grens - 800;                              // bijna vol
  const voor = link.wachtrij.length;
  neem(1600);                                                  // past niet: vervalt, nr loopt door
  assert.strictEqual(link.wachtrij.length, voor);
  assert.strictEqual(link.verlorenSamples, 1600);
  link.onverstuurd = 16000;
  neem(1600);                                                  // na het gat weer gebufferd
  // herverbinden: server had tot 14400 (laatste 1600 van vóór de storing onderweg kwijt)
  const ws2 = new NepWS(); link.ws = ws2; link.reconnecting = false;
  A.resendFrom(link, 14400);
  const fr = ws2.verzonden.filter((d) => typeof d !== "string").map(kop);
  const tekst = ws2.verzonden.filter((d) => typeof d === "string").map((d) => JSON.parse(d).type);
  assert.deepStrictEqual(fr[0], [1, 14400, 1600], "nasturen begint bij wat de server mist");
  assert.strictEqual(fr.length, 1 + 10 + 1, "1 frame van voor de storing, 10 gebufferd, 1 na het gat");
  assert.deepStrictEqual(fr[fr.length - 1], [1, 33600, 1600], "frame na verlies houdt zijn eigen nummer");
  assert.ok(!fr.some((f) => f[1] === 32000), "verloren frame wordt niet verstuurd");
  assert.deepStrictEqual(tekst, ["anker", "pauze"], "anker opnieuw (server negeert dubbel), pauze één keer");
  // midden in een frame verder
  const ws3 = new NepWS(); link.ws = ws3;
  A.resendFrom(link, 15000);
  const eerste = ws3.verzonden.find((d) => typeof d !== "string");
  assert.deepStrictEqual(kop(eerste), [1, 15000, 1000]);
  const dv = new DataView(eerste.buffer);
  assert.strictEqual(dv.getInt16(7, true), 15000 % 30000, "payload begint bij sample 15000");
  console.log("OK   app.js: bufferen, buffer vol, nasturen vanaf opnamenummer (ook midden in een frame)");
}
