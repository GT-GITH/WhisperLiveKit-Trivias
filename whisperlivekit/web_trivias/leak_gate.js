// Live lekfilter: klinkt hier de eigen spreker, of alleen een ander die doorklinkt?
// Lichte, meelopende versie van whisperlivekit/leak_model.py (die telt, via Ververs).
// Bepaalt alleen of audio naar de live herkenning gaat; de opname krijgt altijd alles.
//
// Per paar microfoons wordt tijdens het gehoor geleerd hoe hard spreker j op microfoon i
// doorklinkt. Geluid dat daar niet bovenuit komt, is lek. Bij twijfel (nog niets geleerd,
// ander klinkt bijna even hard door) blijft het kanaal open. Geen vaste volumedrempel: die
// hield op echte vergaderingen 22% van de woorden tegen (tests/e2e/live_gate_test.py).

const LEAK = {
  FRAME_MS: 20,
  TOLERANCE_DB: 4,        // zoveel boven het verwachte lek = eigen spraak
  MAX_GAIN_DB: -6,        // lekt er meer, dan zijn de microfoons niet te onderscheiden
  SPEECH_DB: 10,          // zoveel boven de kamerruis = spraak
  DOMINANT_DB: 3,         // j moet zoveel harder zijn dan de rest om van te leren
  MIN_EVIDENCE: 75,       // 1,5 s
  DECAY_DB: 1.6,          // per frame: uitsterven van galm (80 dB/s)
  CONFIRM: 2,             // 40 ms aanhoudend eigen geluid
  HOLD: 35,               // 700 ms open na eigen spraak
  FLOOR_BLOCK: 100,       // ruisvloer = laagste niveau in de laatste 5 x 2 s
  STALE_MS: 300,
};

class LeakGate {
  constructor() { this.channels = new Map(); }

  remove(uid) {
    this.channels.delete(uid);
    for (const c of this.channels.values()) c.gains.delete(uid);
  }

  _channel(uid) {
    let c = this.channels.get(uid);
    if (!c) {
      c = { sum: 0, ms: 0, recent: [], level: -100, peak: -100, env: -100, floor: -100, blockMin: 0,
            blockN: 0, mins: [], gains: new Map(), run: 0, hold: 0, open: true, at: 0 };
      this.channels.set(uid, c);
    }
    return c;
  }

  // Eén audioblokje van één microfoon; geeft terug of het naar de herkenning mag.
  push(uid, rms, durationMs, nowMs) {
    const c = this._channel(uid);
    c.at = nowMs;
    c.sum += rms * rms * durationMs;
    c.ms += durationMs;
    if (c.ms >= LEAK.FRAME_MS) {
      this._frame(uid, c, c.sum / c.ms, nowMs);
      c.sum = c.ms = 0;
    }
    return c.open;
  }

  _frame(uid, c, power, nowMs) {
    c.recent.push(power);
    if (c.recent.length > 3) c.recent.shift();
    c.level = 10 * Math.log10(c.recent.reduce((a, b) => a + b, 0) / c.recent.length + 1e-10);
    const now = 10 * Math.log10(power + 1e-10);
    c.env = Math.max(now, c.level, c.env - LEAK.DECAY_DB);
    this._trackFloor(c);

    const peers = [...this.channels].filter(([id, p]) => id !== uid && nowMs - p.at < LEAK.STALE_MS);
    this._learn(uid, c, peers);

    let expected = 0;
    for (const [id, p] of peers) {
      const g = c.gains.get(id);
      if (g && g.n >= LEAK.MIN_EVIDENCE && g.db <= LEAK.MAX_GAIN_DB) expected += 10 ** ((p.env + g.db) / 10);
    }
    const own = expected === 0 || c.level > 10 * Math.log10(expected) + LEAK.TOLERANCE_DB;
    c.run = own ? c.run + 1 : 0;
    if (c.run >= LEAK.CONFIRM && c.level > c.floor + LEAK.SPEECH_DB) c.hold = LEAK.HOLD;
    else if (c.hold > 0) c.hold--;
    c.open = c.hold > 0 || (own && (c.open || c.run >= LEAK.CONFIRM));
  }

  _trackFloor(c) {
    c.blockMin = c.blockN ? Math.min(c.blockMin, c.level) : c.level;
    if (++c.blockN >= LEAK.FLOOR_BLOCK) {
      c.mins.push(c.blockMin);
      if (c.mins.length > 5) c.mins.shift();
      c.blockN = 0;
    }
    c.floor = Math.min(c.blockN ? c.blockMin : Infinity, ...c.mins);
  }

  // Leer van dit frame hoe hard elke ander doorklinkt: alleen als die ander duidelijk de
  // luidste is. Lopende mediaan, zodat af en toe door elkaar praten weinig uitmaakt.
  _learn(uid, c, peers) {
    if (!peers.length) return;
    const [id, p] = peers.reduce((a, b) => (b[1].level > a[1].level ? b : a));
    if (p.level < p.floor + LEAK.SPEECH_DB + 5) return;
    const others = Math.max(c.level, ...peers.filter(([x]) => x !== id).map(([, q]) => q.level));
    if (p.level < others + LEAK.DOMINANT_DB) return;
    const g = c.gains.get(id) || { db: c.level - p.level, n: 0 };
    const step = g.n < LEAK.MIN_EVIDENCE ? 1 : g.n < 500 ? 0.3 : 0.08;
    g.db += Math.sign(c.level - p.level - g.db) * step;
    g.n++;
    c.gains.set(id, g);
  }
}

if (typeof module !== "undefined") module.exports = { LeakGate, LEAK };
