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
  // vroege ankers na 0,25 s en 1 s (getOutputTimestamp/outputLatency nog niet stabiel), dan elke 5 s
  assert.ok(ankers.some((a) => !a.breuk && a.nr >= 4000 && a.nr < 4000 + 43), "anker na 0,25 s");
  assert.ok(ankers.some((a) => !a.breuk && a.nr >= 16000 && a.nr < 16000 + 86), "anker na 1 s");
  assert.ok(!ankers.some((a) => !a.breuk && a.nr > 16000 + 86 && a.nr < pauzeNaInvoer / 3), "daarna pas 5 s later weer een anker");
  const naBreuk = ankers.filter((a) => a.nr > breukNr0());
  function breukNr0() { return ankers.find((a) => a.breuk).nr; }
  assert.ok(naBreuk.some((a) => a.nr >= breukNr0() + 4000 && a.nr < breukNr0() + 4000 + 43), "na de pauze opnieuw vroeg anker");
  const breuk = ankers.filter((a) => a.breuk);
  assert.strictEqual(breuk.length, 1, "precies één breuk");
  assert.strictEqual(breuk[0].nr, pauzeNaInvoer / 3, "breuk op invoerpositie * 16000/48000");
  console.log("OK   recorder: aaneengesloten nummers, ankers bij start/0,25 s/1 s/elke 5 s/pauze");
}

{
  // Eerste blok zonder contextpositie (worklet: currentFrame van de eerste aanroep is
  // onbetrouwbaar): geen anker, geen breuk; het eerste anker hoort bij blok 2.
  const r = recorder(48000);
  r.blok(null);
  let frame = 37120;
  for (let i = 0; i < 50; i++) { r.blok(frame); frame += 128; }
  const ankers = r.uit.filter((m) => m.anker).map((m) => m.anker);
  assert.strictEqual(ankers.length, 1, "één anker");
  assert.strictEqual(ankers[0].breuk, false, "geen breuk na het eerste blok");
  assert.strictEqual(ankers[0].nr, 128 / 3, "anker bij het tweede blok");
  assert.strictEqual(ankers[0].ctx_frame, 37120);
  const audio = r.uit.filter((m) => m.buffer);
  assert.strictEqual(audio[0].nr, 0, "eerste blok wel opgenomen");
  const w = fs.readFileSync(path.join(WEB, "pcm_worklet.js"), "utf8");
  assert.ok(/frame: eerste \? null : currentFrame/.test(w), "worklet geeft de eerste currentFrame niet door");
  console.log("OK   recorder: eerste blok zonder contextpositie -> anker bij blok 2, geen valse onderbreking");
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

// ---------------------------------------------------------------- 3. app.js (afspelen: sprongen)
{
  const b = app.indexOf("// --- Afspeelhulp");
  const e = app.indexOf("// --- einde afspeelhulp");
  assert.ok(b > 0 && e > b, "afspeelhulp niet gevonden");
  const c = { Set, Number, Math, Infinity };
  vm.createContext(c);
  vm.runInContext(app.slice(b, e) + "\nthis.api = { overgeslagenTussen, sprongMelding, stukkenZonderTekst };", c);
  const fmt = (ms) => `${String(Math.floor(ms / 60000)).padStart(2, "0")}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;
  const rol = (ch) => ({ employee: "Medewerker", interpreter: "Tolk" })[ch];
  // tolk: 20 s audio weg op 30-50 s; medewerker niets; pauze 60-100 s
  const tl = {
    pauzes: [{ sessie_van_ms: 60000, sessie_tot_ms: 100000 }],
    kanalen: {
      employee: { vakken: [{ soort: "opgenomen", sessie_van_ms: 0, sessie_tot_ms: 60000 },
                           { soort: "pauze", sessie_van_ms: 60000, sessie_tot_ms: 100000 },
                           { soort: "opgenomen", sessie_van_ms: 100000, sessie_tot_ms: 120000 }] },
      interpreter: { vakken: [{ soort: "opgenomen", sessie_van_ms: 0, sessie_tot_ms: 30000 },
                              { soort: "ontbreekt", sessie_van_ms: 30000, sessie_tot_ms: 50000, duur_ms: 20000, nauwkeurigheid: "berekend" },
                              { soort: "opgenomen", sessie_van_ms: 50000, sessie_tot_ms: 60000 },
                              { soort: "pauze", sessie_van_ms: 60000, sessie_tot_ms: 100000 },
                              { soort: "opgenomen", sessie_van_ms: 100000, sessie_tot_ms: 120000 }] },
    },
  };
  const m1 = c.api.sprongMelding(tl, ["interpreter"], 28000, 52000, rol, fmt);
  assert.ok(m1.includes("Tolk") && m1.includes("Audio ontbreekt") && m1.includes("20 s") && m1.includes("00:30"), m1);
  // alleen de medewerker gekozen: de tolk-onderbreking hoort niet in diens sprong
  assert.strictEqual(c.api.sprongMelding(tl, ["employee"], 28000, 52000, rol, fmt), "");
  // sprong over de pauze, ook als hij lang vóór de pauze begint
  const m2 = c.api.sprongMelding(tl, ["employee"], 40000, 101000, rol, fmt);
  assert.ok(m2.includes("Pauze 40 s bij 01:00"), m2);
  // sprong naar het einde (geen volgend stuk)
  assert.ok(c.api.sprongMelding(tl, ["interpreter"], 29000, Infinity, rol, fmt).includes("Audio ontbreekt"));
  // Lang stuk zonder tekst: alleen als niemand een regel heeft en er geen pauze/onderbreking in valt.
  const r = (a, b) => ({ start_ms: a, end_ms: b });
  const zt = (t, x) => JSON.stringify(c.api.stukkenZonderTekst(t, x));
  const leeg = { pauzes: [], kanalen: {} };
  assert.strictEqual(zt(leeg, [r(0, 5000), r(15000, 16000), r(25999, 27000)]), '[{"van":5000,"tot":15000}]');
  assert.strictEqual(zt(leeg, [r(0, 30000), r(5000, 6000), r(31000, 32000)]), "[]", "lange beurt loopt door onder een kort antwoord");
  const p0 = tl.pauzes[0];
  assert.strictEqual(zt({ pauzes: [p0], kanalen: {} }, [r(0, p0.sessie_van_ms - 1000), r(p0.sessie_tot_ms + 1000, p0.sessie_tot_ms + 2000)]), "[]", "de pauze heeft al een regel");
  // opgenomen stilte (gewoon 'opgenomen') wordt nooit genoemd
  assert.strictEqual(c.api.overgeslagenTussen(tl, ["employee"], 1000, 59000).length, 0);
  console.log("OK   afspelen: elke sprong noemt overgeslagen pauzes en technische onderbrekingen van de gekozen kanalen");
}

// ---------------------------------------------------------------- app.js (voortgang contextcontrole)
{
  const a = app.indexOf("function nogOngeveerTekst"), b = app.indexOf("function renderContextVoortgang");
  const c = {};
  vm.createContext(c);
  vm.runInContext('const contextLoopt = st => !!st && (st.status === "bezig" || st.status === "wachtrij");\n' +
    app.slice(a, b) + "\nthis.f = contextVoortgangTekst;", c);
  const t = (st, open = 0, auto = 0) => { const x = c.f({ aan: true, ...st }, open, auto); return x && `${x.bezig ? "*" : ""}${x.kop} | ${x.rest}`; };
  assert.strictEqual(t({ status: "bezig", beoordeeld: 2, totaal: 6, nog_ongeveer_s: 95 }, 3),
    "*Contextcontrole bezig | 2 van 6 stukken klaar · 3 voorstellen te bekijken · nog ongeveer 2 minuten");
  assert.strictEqual(t({ status: "bezig", beoordeeld: 5, totaal: 6, nog_ongeveer_s: 17 }), "*Contextcontrole bezig | 5 van 6 stukken klaar · nog ongeveer 1 minuut");
  assert.strictEqual(t({ status: "bezig", beoordeeld: 0, totaal: 6, nog_ongeveer_s: null }), "*Contextcontrole bezig | 0 van 6 stukken klaar");
  assert.strictEqual(t({ status: "bezig", beoordeeld: 1, totaal: 9, gepauzeerd: true }),
    "Contextcontrole gepauzeerd | gaat verder na de opname of Ververs · 1 van 9 stukken klaar");
  assert.strictEqual(t({ status: "bezig", trigger: "na_correctie", beoordeeld: 1, totaal: 6 }), "*Contextcontrole kijkt opnieuw na een correctie | 1 van 6 stukken klaar");
  assert.strictEqual(t({ status: "klaar" }, 1), "Contextcontrole klaar | 1 voorstel te bekijken");
  assert.strictEqual(t({ status: "klaar", mislukt_beurten: 2 }), "Contextcontrole klaar | geen open voorstellen · 2 stukken niet gelukt");
  assert.strictEqual(t({ status: "mislukt", fout: "geen antwoord", opnieuw_gepland: true }),
    "Contextcontrole niet gelukt | geen antwoord · wordt later vanzelf opnieuw geprobeerd");
  assert.strictEqual(c.f({ aan: false, status: "uit" }, 0, 0), null);
  console.log("OK   app.js: voortgang van de contextcontrole in gewone taal");
}
