"""F4: referentieklikken via een luidspreker, met per klik de UTC-tijd waarop hij de geluidskaart verlaat.

    python scripts/tijdlijn_f4/klikgenerator.py --lijst                      # uitvoerapparaten
    python scripts/tijdlijn_f4/klikgenerator.py --kalibreer --apparaat 5     # loopbackkabel uit -> in
    python scripts/tijdlijn_f4/klikgenerator.py --apparaat 5 --duur 300 --uit klikken.jsonl

Klik: 5 ms toon van 2 kHz. De afstand tussen klikken wisselt volgens een vaste reeks (1,5-2,5 s), zodat
een klik ook bij een klokverschil van seconden eenduidig te herkennen is.

Tijd per klik: PortAudio geeft per audioblok `outputBufferDacTime`, het moment (streamklok) waarop het
eerste sample de DA-omzetter verlaat; de vertraging van de driver zit daar dus al in. Streamklok -> UTC
via paren (time.time(), stream.time), ook tijdens het afspelen opnieuw gemeten. Wat er dan nog
onbekend is: de vertraging ná de DA-omzetter (versterker, luidspreker) -- verwaarloosbaar (< 1 ms) bij
een analoge luidspreker, níet bij Bluetooth of een USB-luidspreker met eigen buffer: gebruik die niet.
Of de driver de waarheid zegt, toetst --kalibreer: met een kabel van de uitgang naar de ingang van
dezelfde geluidskaart wordt de rondreis gemeten en vergeleken met wat de driver opgeeft (WASAPI
aanbevolen; MME geeft onbetrouwbare tijden).

Logboek (JSON per regel): eerst {"t": "start", ...apparaat, hostapi, rate, latentie}, dan per klik
{"t": "klik", "i", "utc_ms", "stream_s"} en tussendoor {"t": "klok", "utc_ms", "stream_s"}.
Alleen synthetische geluiden; geen spraak.
"""

import argparse
import json
import queue
import sys
import time

import numpy as np

RATE = 48000
KLIK_MS = 5
KLIK_HZ = 2000


def intervallen(n, seed=20261221):
    """Afstand tot de volgende klik in seconden: 1,5-2,5 s in stappen van 0,1 s, vaste reeks."""
    x, uit = seed, []
    for _ in range(n):
        x = (x * 1103515245 + 12345) & 0xFFFFFFFF
        uit.append(1.5 + ((x >> 16) % 11) / 10)
    return uit


def klik(rate=RATE):
    n = int(rate * KLIK_MS / 1000)
    t = np.arange(n) / rate
    venster = np.hanning(n)
    return (0.8 * np.sin(2 * np.pi * KLIK_HZ * t) * venster).astype(np.float32)


def speel(apparaat, duur, uit, rate=RATE):
    import sounddevice as sd
    k = klik(rate)
    starts, t = [], 1.0
    for d in intervallen(int(duur / 1.5) + 2):
        if t > duur:
            break
        starts.append(int(t * rate))
        t += d
    q = queue.Queue()
    pos = [0]

    def cb(outdata, frames, tijd, status):
        outdata.fill(0)
        a, b = pos[0], pos[0] + frames
        for i, s in enumerate(starts):
            if s + len(k) <= a or s >= b:
                continue
            lo, hi = max(s, a), min(s + len(k), b)
            outdata[lo - a:hi - a, 0] = k[lo - s:hi - s]
            if a <= s < b:
                q.put({"t": "klik", "i": i, "stream_s": tijd.outputBufferDacTime + (s - a) / rate})
        pos[0] = b

    info = sd.query_devices(apparaat)
    with sd.OutputStream(device=apparaat, samplerate=rate, channels=1, dtype="float32", callback=cb,
                         latency="low") as st, open(uit, "w", encoding="utf-8") as f:
        def klokpaar():
            a = time.time(); s = st.time; b = time.time()  # noqa: E702
            return {"t": "klok", "utc_ms": (a + b) / 2 * 1000, "stream_s": s, "spreiding_ms": (b - a) * 1000}
        f.write(json.dumps({"t": "start", "apparaat": info["name"], "hostapi": sd.query_hostapis(info["hostapi"])["name"],
                            "rate": rate, "latentie_s": st.latency, "klik_ms": KLIK_MS, "klik_hz": KLIK_HZ}) + "\n")
        ref = klokpaar()
        f.write(json.dumps(ref) + "\n")
        eind = time.time() + duur + 1.5
        laatste_klok = time.time()
        while time.time() < eind:
            try:
                m = q.get(timeout=0.2)
                m["utc_ms"] = ref["utc_ms"] + (m["stream_s"] - ref["stream_s"]) * 1000
                f.write(json.dumps(m) + "\n")
                f.flush()
            except queue.Empty:
                pass
            if time.time() - laatste_klok > 10:   # streamklok kan driften t.o.v. de systeemklok
                ref = klokpaar()
                f.write(json.dumps(ref) + "\n")
                laatste_klok = time.time()
    print(f"{len(starts)} klikken; logboek: {uit}")


def kalibreer(apparaat, rate=RATE):
    """Loopbackkabel van de uitgang naar de ingang van dezelfde geluidskaart: gemeten rondreis tegen
    wat de driver opgeeft (adc-tijd van het ingangsblok min dac-tijd van het uitgangsblok)."""
    import sounddevice as sd
    k = klik(rate)
    opgenomen, dac, adc = [], [], []
    pos = [0]
    klik_op = int(0.5 * rate)

    def cb(indata, outdata, frames, tijd, status):
        outdata.fill(0)
        a = pos[0]
        if a <= klik_op < a + frames:
            n = min(len(k), a + frames - klik_op)
            outdata[klik_op - a:klik_op - a + n, 0] = k[:n]
            dac.append(tijd.outputBufferDacTime + (klik_op - a) / rate)
        adc.append((a, tijd.inputBufferAdcTime))
        opgenomen.append(indata[:, 0].copy())
        pos[0] += frames

    with sd.Stream(device=apparaat, samplerate=rate, channels=1, dtype="float32", callback=cb, latency="low"):
        time.sleep(1.5)
    x = np.concatenate(opgenomen)
    drempel = 0.5 * np.abs(x).max()
    if drempel < 0.01:
        print("Geen klik ontvangen: zit de kabel van uitgang naar ingang, staat het ingangsniveau open?")
        return 1
    j = int(np.argmax(np.abs(x) > drempel))
    blok = max(i for i, (a, _t) in enumerate(adc) if a <= j)
    adc_klik = adc[blok][1] + (j - adc[blok][0]) / rate
    # piek van de hanning-klik ligt op de helft; de drempel valt iets eerder: corrigeer met de vorm
    vorm = np.argmax(np.abs(k) > 0.5 * np.abs(k).max())
    adc_klik -= vorm / rate
    gemeten_ms = (adc_klik - dac[0]) * 1000
    print(f"Rondreis volgens de driver-tijden: {gemeten_ms:.1f} ms (0 = de driver geeft exact de juiste tijden).")
    print("Ligt dit verder dan ±5 ms van 0, gebruik dan een andere hostapi (WASAPI) of geef de helft mee als")
    print("--uitvoer-correctie-ms aan analyse.py (de verdeling over uit/in is niet te meten; de helft is de schatting).")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lijst", action="store_true")
    p.add_argument("--kalibreer", action="store_true")
    p.add_argument("--apparaat", type=int)
    p.add_argument("--duur", type=float, default=300)
    p.add_argument("--uit", default="klikken.jsonl")
    a = p.parse_args()
    if a.lijst:
        import sounddevice as sd
        print(sd.query_devices())
        return 0
    if a.apparaat is None:
        p.error("--apparaat is nodig (zie --lijst)")
    if a.kalibreer:
        return kalibreer(a.apparaat)
    speel(a.apparaat, a.duur, a.uit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
