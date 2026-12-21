class PCMForwarder extends AudioWorkletProcessor {
  constructor() {
    super();
    // App-level pauze: expliciet gezet door de gebruiker (Pauze-knop), niet te
    // verwarren met het lekfilter (leak_gate.js). AudioContext.suspend()/
    // resume() bleek onbetrouwbaar bij een AudioWorkletNode (audio kwam na hervatten
    // niet altijd weer op gang) -- dit is de robuustere weg: de context blijft
    // gewoon draaien, we gooien de audio hier gewoon weg zolang er gepauzeerd is.
    this._appPaused = false;

    this.port.onmessage = (e) => {
      if (e.data.appPaused !== undefined) {
        this._appPaused = e.data.appPaused;
      }
    };
  }

  process(inputs) {
    if (this._appPaused) return true;

    const input = inputs[0];
    if (!input || !input[0] || !input[0].length) return true;

    const channelData = input[0];

    // Niveau voor het lekfilter en de meters
    let sum = 0;
    for (let i = 0; i < channelData.length; i++) {
      sum += channelData[i] * channelData[i];
    }
    const rms = Math.sqrt(sum / channelData.length);

    // Altijd versturen: audio is leidend (WAV-opname).
    const copy = new Float32Array(channelData.length);
    copy.set(channelData);
    // currentFrame: positie van dit blok op de klok van de AudioContext. De recorder maakt
    // daarmee tijdankers en ziet een onderbreking van de opname (pauze) aan een sprong.
    this.port.postMessage({ buffer: copy, rms, frame: currentFrame }, [copy.buffer]);
    return true;
  }
}

registerProcessor('pcm-worklet-processor', PCMForwarder);
