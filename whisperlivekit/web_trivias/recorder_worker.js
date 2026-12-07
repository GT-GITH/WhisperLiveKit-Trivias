let sampleRate = 48000;
let targetSampleRate = 16000;
let resampler = null;

self.onmessage = function (e) {
  switch (e.data.command) {
    case 'init':
      init(e.data.config);
      break;
    case 'record':
      record(e.data.buffer, e.data.gateOpen);
      break;
  }
};

function init(config) {
  sampleRate = config.sampleRate;
  targetSampleRate = config.targetSampleRate || 16000;
  resampler = sampleRate === targetSampleRate ? null : createResampler(sampleRate, targetSampleRate);
}

function record(inputBuffer, gateOpen) {
  const buffer = new Float32Array(inputBuffer);
  const resampledBuffer = resampler ? resampler(buffer) : buffer;
  // De eerste blokken vullen alleen het filter. Nooit een leeg frame versturen.
  if (!resampledBuffer.length) return;
  const pcmBuffer = toPCM(resampledBuffer);
  self.postMessage({ buffer: pcmBuffer, gateOpen }, [pcmBuffer]);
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
