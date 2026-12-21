// Alleen voor de browserproef (tests/browser_tijdlijn_server.py): vervangt de microfoon door
// een toongenerator, zodat de hele opname- en transportketen van de echte pagina zonder
// microfoon te testen is. Elke aanroep krijgt een eigen toonhoogte (kanaal herkenbaar) die
// elke seconde aan/uit gaat. In de pagina plakken (console of javascript_tool) vóór Start
// (ook na verversen opnieuw).
(() => {
  if (window.__tijdlijnStub) return "al actief";
  const ctx = new AudioContext();
  let n = 0;
  const echt = navigator.mediaDevices.getUserMedia?.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async (c) => {
    if (!c || !c.audio) return echt(c);
    await ctx.resume();
    const osc = ctx.createOscillator();
    osc.frequency.value = 300 + 150 * (n++);
    const gain = ctx.createGain();
    gain.gain.value = 0;
    const t0 = ctx.currentTime + 0.05;
    for (let i = 0; i < 3600; i++) gain.gain.setValueAtTime(i % 2 ? 0 : 0.2, t0 + i);
    const dest = ctx.createMediaStreamDestination();
    osc.connect(gain).connect(dest);
    osc.start();
    return dest.stream;
  };
  navigator.mediaDevices.enumerateDevices = async () => [
    { deviceId: "stub-1", kind: "audioinput", label: "Toongenerator 1", groupId: "s" },
    { deviceId: "stub-2", kind: "audioinput", label: "Toongenerator 2", groupId: "s" },
  ];
  // WebSockets bijhouden: window.__tijdlijnWs[i].close() bootst een weggevallen verbinding na
  const EchteWS = window.WebSocket;
  window.__tijdlijnWs = [];
  window.WebSocket = function (url, p) {
    const ws = p === undefined ? new EchteWS(url) : new EchteWS(url, p);
    window.__tijdlijnWs.push(ws);
    return ws;
  };
  window.WebSocket.prototype = EchteWS.prototype;
  Object.assign(window.WebSocket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
  window.__tijdlijnStub = true;
  return "stub actief";
})();
