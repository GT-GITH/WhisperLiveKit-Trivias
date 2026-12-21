let sampleRate = 48000;
let targetSampleRate = 16000;
let resampler = null;

self.onmessage = function (e) {
  switch (e.data.command) {
    case 'init':
      init(e.data.config);
      break;
    case 'record':
      record(e.data.buffer, e.data.gateOpen, e.data.frame);
      break;
  }
};

// Opnamenummer (tijdlijn, docs/reviews/2026-12-21-voorstel-tijdlijn-v2.md): index van een
// 16 kHz-uitvoersample binnen deze opnamereeks, toegekend bij de OPNAME. Buffering en
// nasturen veranderen het niet; de server ziet aan een sprong exact hoeveel audio ontbreekt.
// Uitvoersample n hoort bij invoerpositie n * from / to (zie de resampler), dus het
// opnamenummer van invoersample i is i * to / from.
const ANKER_ELKE = 5 * 16000;   // elke 5 s een tijdanker
// Vlak na een start of pauze is getOutputTimestamp() nog 0 en stabiliseert outputLatency nog
// (gemeten in Chrome en Edge: 0 -> 32 -> 42 ms in de eerste seconde). Daarom extra ankers na
// 0,25 s en 1 s, zodat ook een kort deel (pauze binnen 5 s, korte reeks) een geldig anker heeft.
const ANKER_VROEG = [0.25 * 16000, 0.75 * 16000];
let inCount = 0;                // aantal invoersamples in deze reeks
let outCount = 0;               // volgende opnamenummer
let verwachtFrame = null;       // contextpositie waar het volgende blok hoort te beginnen
let volgendAnker = 0;
let vroegNog = 0;               // aantal vroege ankers dat in dit deel nog komt

function init(config) {
  sampleRate = config.sampleRate;
  targetSampleRate = config.targetSampleRate || 16000;
  resampler = sampleRate === targetSampleRate ? null : createResampler(sampleRate, targetSampleRate);
}

function record(inputBuffer, gateOpen, frame) {
  const buffer = new Float32Array(inputBuffer);
  // Tijdanker: bij het eerste blok, na een sprong in de contextpositie (pauze of weggevallen
  // blokken = breuk) en daarna elke 5 s. Het anker koppelt opnamenummer `nr` aan contextpositie
  // `ctx_frame`; de pagina zet die om naar haar klok (app.js stuurAnker).
  let anker = null;
  if (frame !== undefined && frame !== null) {
    const breuk = verwachtFrame !== null && frame !== verwachtFrame;
    const nr = inCount * targetSampleRate / sampleRate;
    if (verwachtFrame === null || breuk || nr >= volgendAnker) {
      anker = { nr: nr, ctx_frame: frame, breuk: breuk };
      if (verwachtFrame === null || breuk) vroegNog = ANKER_VROEG.length;
      volgendAnker = nr + (vroegNog > 0 ? ANKER_VROEG[ANKER_VROEG.length - vroegNog--] : ANKER_ELKE);
    }
    verwachtFrame = frame + buffer.length;
  }
  inCount += buffer.length;
  const resampledBuffer = resampler ? resampler(buffer) : buffer;
  // De eerste blokken vullen alleen het filter. Nooit een leeg frame versturen.
  if (!resampledBuffer.length) {
    if (anker) self.postMessage({ buffer: null, anker: anker });
    return;
  }
  const pcmBuffer = toPCM(resampledBuffer);
  const nr = outCount;
  outCount += resampledBuffer.length;
  self.postMessage({ buffer: pcmBuffer, gateOpen, nr: nr, anker: anker }, [pcmBuffer]);
}

// Doorlopende resampler: houdt positie en filtergeschiedenis vast over de blokken heen.
// Voorheen werd elk AudioWorklet-blok (128 samples) los omgerekend en afgerond (48 kHz:
// 42,67 -> 43 samples), waardoor de WAV 0,78% te lang (48 kHz) of 0,95% te kort (44,1 kHz)
// werd t.o.v. de echte tijd. Outputsample n hoort nu exact bij inputpositie n * from / to
// (gehele getallen, dus geen drift). Het filter is symmetrisch rond die positie: geen
// tijdverschuiving in de WAV, alleen ~2 ms extra wachttijd.
// Anti-aliasing: Kaiser-sinc, ~70 dB demping vanaf de helft van de laagste samplefrequentie.
function createResampler(from, to) {
  const g = gcd(from, to);
  const up = to / g;
  const down = from / g;
  const low = Math.min(from, to);
  const cutoff = (low * 15 / 32) / from;         // 7,5 kHz bij 16 kHz-uitvoer
  const half = Math.ceil(2.2 * from / low * 16); // filterbreedte aan elke kant (inputsamples)
  const taps = 2 * half;
  const beta = 6.76;

  // Per fractionele positie (phase / up) een eigen, op 1 genormeerde set coefficienten.
  const kernels = [];
  for (let phase = 0; phase < up; phase++) {
    const k = new Float64Array(taps);
    let sum = 0;
    for (let i = 0; i < taps; i++) {
      const d = i - half + 1 - phase / up;
      const r = d / half;
      const x = 2 * Math.PI * cutoff * d;
      const sinc = x === 0 ? 1 : Math.sin(x) / x;
      k[i] = sinc * besselI0(beta * Math.sqrt(Math.max(0, 1 - r * r)));
      sum += k[i];
    }
    for (let i = 0; i < taps; i++) k[i] /= sum;
    kernels.push(k);
  }

  let history = new Float32Array(half - 1); // stilte voor het begin van de opname
  let start = 0;                            // eerste filtersample van de volgende output
  let phase = 0;

  return function (block) {
    const input = new Float32Array(history.length + block.length);
    input.set(history, 0);
    input.set(block, history.length);

    const out = [];
    while (start + taps <= input.length) {
      const k = kernels[phase];
      let acc = 0;
      for (let i = 0; i < taps; i++) acc += k[i] * input[start + i];
      out.push(acc);
      phase += down;
      start += Math.floor(phase / up);
      phase %= up;
    }
    const used = Math.min(start, input.length);
    history = input.slice(used);
    start -= used;
    return Float32Array.from(out);
  };
}

function gcd(a, b) {
  return b ? gcd(b, a % b) : a;
}

function besselI0(x) {
  let sum = 1, term = 1;
  for (let n = 1; n < 40; n++) {
    term *= (x / (2 * n)) * (x / (2 * n));
    sum += term;
  }
  return sum;
}

function toPCM(input) {
  const buffer = new ArrayBuffer(input.length * 2);
  const view = new DataView(buffer);
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]));
    view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
  }
  return buffer;
}
