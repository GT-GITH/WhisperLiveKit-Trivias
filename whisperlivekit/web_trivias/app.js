// Trivias STT Multi-channel UI

// === Inloggen ===
// Alles achter inloggen (whisperlivekit/auth.py). Verlopen of uitgelogd in een
// ander tabblad: elke API-aanroep krijgt dan 401 -> terug naar de inlogpagina.
const _origFetch = window.fetch.bind(window);
window.fetch = async (...args) => {
  const res = await _origFetch(...args);
  if (res.status === 401) window.location.href = "/login";
  return res;
};

// Rechten komen van de server (/me, auth.ROLE_PERMISSIONS); de UI verbergt alleen wat
// niet mag -- de server dwingt het af. Elke recht wordt ook een class op <body>
// (perm-session-delete e.d.), zodat CSS knoppen kan verbergen zonder te herrenderen.
let currentUser = null; // {username, roles, role_labels, permissions, full_name}
function hasPerm(p) { return !!currentUser?.permissions?.includes(p); }
(async () => {
  try {
    const res = await fetch("/me");
    if (!res.ok) return;
    const me = await res.json();
    if (!me) return;
    currentUser = me;
    for (const p of (me.permissions || [])) document.body.classList.add("perm-" + p.replace(/\./g, "-"));
    if (isPlaybackMode && currentSessionId) laadTolkStand();
    if (isPlaybackMode) { renderPlaybackFiltered(); renderVaststellingBar(); }
    document.getElementById("appUserName").textContent = me.full_name || me.username;
    document.getElementById("appUserRole").textContent = (me.role_labels || []).join(" · ");
    document.getElementById("appUser").classList.remove("hidden");
  } catch (err) {
    console.warn("[auth] /me ophalen mislukt:", err);
  }
})();

// === Rol- en taaldefinities ===

// Kleuren wijzen naar de --role-*-variabelen in style.css (:root) i.p.v. hier
// eigen hexwaarden te hardcoden -- vroeger stonden hier fellere, ongerelateerde
// tinten los van die CSS-variabelen (die zelf nergens gebruikt werden). Nu is
// style.css:root de enige plek om het rolpalet ooit nog bij te stellen; elke
// plek die getRoleColor()/role.color gebruikt (rollabels, kanaalbadges,
// live-meter, playback-tijdlijn, filterchips) volgt automatisch mee.
const ROLES = [
  { id: "employee",    label: "Medewerker",  color: "var(--role-employee)" },
  { id: "interpreter", label: "Tolk",        color: "var(--role-interpreter)", hasLanguage2: true },
  { id: "lawyer",      label: "Advocaat",    color: "var(--role-lawyer)" },
  { id: "foreign",     label: "Vreemdeling", color: "var(--role-foreign)" },
  { id: "default",     label: "Spreker",     color: "var(--role-default)" },
];

// Alleen officieel ondersteunde talen: pas na eigen modelkeuze + test (besluit 2026-12-09).
// Moet gelijk lopen met whisperlivekit/supported_languages.py; de server weigert de rest.
const LANGUAGES = [
  { code: "nl", label: "Nederlands" },
  { code: "en", label: "Engels" },
  { code: "ar", label: "Arabisch" },
  { code: "ar_ma", label: "Arabisch (Marokkaans)" },
  { code: "ar_dz", label: "Arabisch (Algerijns)" },
  { code: "fa", label: "Farsi / Perzisch" },
  { code: "tr", label: "Turks" },
];

function isSupportedLanguage(code) {
  return LANGUAGES.some(l => l.code === code);
}

function getRoleById(id) {
  return ROLES.find(r => r.id === id) || ROLES[ROLES.length - 1];
}

function getRoleLabel(roleId) {
  return getRoleById(roleId).label;
}

function getRoleColor(roleId) {
  return getRoleById(roleId).color;
}

// Genummerde, gekleurde kanaalbadge -- gedeeld tussen de Configuratie-kaarten
// en de live meter-chips, zodat "kanaal N" overal hetzelfde nummer+kleur
// draagt (i.p.v. alleen een losse kleurbalk zonder nummer).
function channelBadgeHTML(index, role) {
  return `<span class="channel-badge" style="background:${role.color}">${index}</span>`;
}

// "foreign_ar" → "foreign", "interpreter" → "interpreter"
function channelIdToRoleId(channelId) {
  if (!channelId) return "default";
  if (channelId.startsWith("foreign")) return "foreign";
  return channelId;
}

// channel_id op de server: "foreign" + taal → "foreign_ar", rest ongewijzigd
function getChannelId(cfg) {
  if (cfg.roleId === "foreign") return `foreign_${cfg.language || "nl"}`;
  return cfg.roleId;
}

// === Live lekfilter (zie leak_gate.js) ===
// Houdt andermans stem weg bij de live herkenning van dit kanaal.
// Raakt nooit de WAV-opname -- die krijgt altijd de volledige, ongewijzigde audio.

const CROSS_GATE_STORAGE_KEY = "trivias_cross_gate_enabled";
const leakGate = new LeakGate();

let crossGateEnabled = true;

// uid → { rms, combinedGateOpen } (voor de meters)
const channelAudioState = new Map();

function loadCrossGateEnabled() {
  try {
    const saved = localStorage.getItem(CROSS_GATE_STORAGE_KEY);
    if (saved !== null) { crossGateEnabled = saved === "1"; return; }
  } catch (e) { /* ignore */ }
  crossGateEnabled = true;
}

function saveCrossGateEnabled() {
  localStorage.setItem(CROSS_GATE_STORAGE_KEY, crossGateEnabled ? "1" : "0");
}

// === Channel config management ===

const STORAGE_KEY = "trivias_channel_config";

let channelConfigs = [];
let availableMics = [];

// === Sessie-brede referenties (zaaknummer, cliëntreferentie) ===
// Bewust GEEN localStorage (i.t.t. channelConfigs hierboven, dat legitieme
// apparaatinstellingen bevat): op een gedeeld werkstation mag een zaaknummer
// nooit blijven staan voor de volgende gebruiker. Kale in-memory state,
// expliciet leeggemaakt via resetSessionRefs() bij Stop en bij het starten
// van een nieuwe opname vanaf de startpagina.
let sessionCaseRef = "";
let sessionPersonRef = "";

const sessionCaseRefInput   = document.getElementById("sessionCaseRefInput");
const sessionPersonRefInput = document.getElementById("sessionPersonRefInput");

if (sessionCaseRefInput) {
  sessionCaseRefInput.addEventListener("input", () => {
    sessionCaseRef = sessionCaseRefInput.value.trim();
  });
}
if (sessionPersonRefInput) {
  sessionPersonRefInput.addEventListener("input", () => {
    sessionPersonRef = sessionPersonRefInput.value.trim();
  });
}

function resetSessionRefs() {
  sessionCaseRef = "";
  sessionPersonRef = "";
  if (sessionCaseRefInput) sessionCaseRefInput.value = "";
  if (sessionPersonRefInput) sessionPersonRefInput.value = "";
}

function loadChannelConfigs() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved) {
      channelConfigs = JSON.parse(saved);
      // Een eerder bewaarde taal die niet (meer) ondersteund wordt: terug naar de standaard,
      // anders toont de lijst "Nederlands" terwijl de oude taal wordt meegestuurd en weigert
      // de server het kanaal.
      let changed = false;
      for (const c of channelConfigs) {
        if (!isSupportedLanguage(c.language)) { c.language = "nl"; changed = true; }
        if (c.language2 && !isSupportedLanguage(c.language2)) { c.language2 = null; changed = true; }
      }
      if (changed) saveChannelConfigs();
      return;
    }
  } catch (e) { /* ignore */ }
  channelConfigs = [
    { uid: "ch_default", roleId: "employee", deviceId: "", language: "nl", language2: null },
  ];
}

function saveChannelConfigs() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(channelConfigs));
}

function addChannelConfig() {
  channelConfigs.push({
    uid: "ch_" + Date.now() + "_" + Math.random().toString(36).slice(2, 7),
    roleId: "default",
    deviceId: "",
    language: "nl",
    language2: null,
  });
  saveChannelConfigs();
  renderChannelConfigs();
}

function removeChannelConfig(uid) {
  channelConfigs = channelConfigs.filter(c => c.uid !== uid);
  saveChannelConfigs();
  renderChannelConfigs();
}

// === Tab management ===

function initTabs() {
  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      document.querySelectorAll(".tab-pane").forEach(p => p.classList.add("hidden"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`)?.classList.remove("hidden");
      if (btn.dataset.tab === "config") vraagMicrofoonToestemming();
    });
  });
}

// === Config tab rendering ===

function buildLangOptions(selectedCode) {
  return LANGUAGES.map(l =>
    `<option value="${l.code}"${l.code === selectedCode ? " selected" : ""}>${l.label}</option>`
  ).join("");
}

function buildMicOptions(selectedDeviceId) {
  let html = `<option value=""${!selectedDeviceId ? " selected" : ""}>Systeemstandaard</option>`;
  let idx = 1;
  for (const mic of availableMics) {
    const label = mic.label || `Microfoon ${idx++}`;
    const sel = mic.deviceId === selectedDeviceId ? " selected" : "";
    html += `<option value="${escapeHtml(mic.deviceId)}"${sel}>${escapeHtml(label)}</option>`;
  }
  return html;
}

function renderChannelConfigs() {
  const list = document.getElementById("channelConfigList");
  if (!list) return;
  list.innerHTML = "";

  channelConfigs.forEach((cfg, idx) => {
    const role = getRoleById(cfg.roleId);
    const isInterpreter = cfg.roleId === "interpreter";

    const div = document.createElement("div");
    div.className = "channel-row";
    div.dataset.uid = cfg.uid;
    div.innerHTML = `
      ${channelBadgeHTML(idx + 1, role)}
      <div class="channel-row-fields">
        <div class="channel-field">
          <label>Rol</label>
          <select class="channel-select ch-role">
            ${ROLES.map(r => `<option value="${r.id}"${r.id === cfg.roleId ? " selected" : ""}>${r.label}</option>`).join("")}
          </select>
        </div>
        <div class="channel-field">
          <label>Microfoon</label>
          <select class="channel-select ch-mic">
            ${buildMicOptions(cfg.deviceId)}
          </select>
        </div>
        <div class="channel-field">
          <label class="ch-lang-label">${isInterpreter ? "Taal 1" : "Taal"}</label>
          <select class="channel-select ch-lang">
            ${buildLangOptions(cfg.language || "nl")}
          </select>
        </div>
        <div class="channel-field ch-lang2-field${isInterpreter ? "" : " hidden"}">
          <label>Taal 2</label>
          <select class="channel-select ch-lang2">
            ${buildLangOptions(cfg.language2 || "ar")}
          </select>
        </div>
      </div>
      <button class="ch-remove" title="Kanaal verwijderen"><svg class="icon"><use href="#icon-close"></use></svg></button>
    `;

    const badge      = div.querySelector(".channel-badge");
    const roleSelect = div.querySelector(".ch-role");
    const lang2Field = div.querySelector(".ch-lang2-field");
    const langLabel  = div.querySelector(".ch-lang-label");

    roleSelect.addEventListener("change", () => {
      const c = channelConfigs.find(x => x.uid === cfg.uid);
      if (!c) return;
      c.roleId = roleSelect.value;
      const newRole = getRoleById(c.roleId);
      badge.style.background = newRole.color;
      const isInterp = c.roleId === "interpreter";
      lang2Field.classList.toggle("hidden", !isInterp);
      langLabel.textContent = isInterp ? "Taal 1" : "Taal";
      saveChannelConfigs();
    });

    div.querySelector(".ch-mic").addEventListener("change", e => {
      const c = channelConfigs.find(x => x.uid === cfg.uid);
      if (c) { c.deviceId = e.target.value; saveChannelConfigs(); }
    });

    div.querySelector(".ch-lang").addEventListener("change", e => {
      const c = channelConfigs.find(x => x.uid === cfg.uid);
      if (c) { c.language = e.target.value; saveChannelConfigs(); }
    });

    div.querySelector(".ch-lang2").addEventListener("change", e => {
      const c = channelConfigs.find(x => x.uid === cfg.uid);
      if (c) { c.language2 = e.target.value; saveChannelConfigs(); }
    });

    div.querySelector(".ch-remove").addEventListener("click", () => removeChannelConfig(cfg.uid));

    list.appendChild(div);
  });
}

// === Live meter per kanaal (tijdens opname) ===
// Visualiseert channelAudioState (app.js:75-140, al gevuld door de
// AudioWorklet t.b.v. de cross-kanaal anti-lek-arbitrage, maar tot nu toe
// nergens getoond) -- geen decoratieve golfvorm, maar zichtbaar maken welk
// kanaal geluid oppikt en welk kanaal de anti-lek-gate live onderdrukt.

let channelMeterRafId = null;

// rms is sqrt(mean(sample^2)) op genormaliseerde PCM (-1..1, zie
// pcm_worklet.js); normale spraak zit ruwweg in de orde 0.02-0.1, dus x140
// laat dat prettig uitslaan binnen de 14px-balkhoogte. Eerste-orde kalibratie,
// desgewenst bijstellen na testen met echte microfoons.
const METER_RMS_SCALE = 140;

function renderChannelMeters() {
  const el = document.getElementById("channelMeters");
  if (!el) return;
  el.innerHTML = "";
  channelConfigs.forEach((cfg, idx) => {
    const role = getRoleById(cfg.roleId);
    const chip = document.createElement("div");
    chip.className = "channel-meter-chip";
    chip.dataset.uid = cfg.uid;
    chip.innerHTML = `
      ${channelBadgeHTML(idx + 1, role)}
      <span class="channel-meter-bars" style="color:${role.color}">
        <span></span><span></span><span></span><span></span>
      </span>
    `;
    el.appendChild(chip);
  });
}

function updateChannelMeterLevels() {
  const el = document.getElementById("channelMeters");
  if (!el) return;
  for (const cfg of channelConfigs) {
    const chip = el.querySelector(`.channel-meter-chip[data-uid="${cfg.uid}"]`);
    if (!chip) continue;
    const state = channelAudioState.get(cfg.uid);
    const rms = state?.rms || 0;
    const gateOpen = state ? state.combinedGateOpen !== false : true;
    chip.classList.toggle("gate-closed", !gateOpen);
    const bars = chip.querySelectorAll(".channel-meter-bars span");
    bars.forEach((bar, i) => {
      const jitter = 1 - i * 0.12; // balkjes iets aflopend, oogt als eq i.p.v. vlakke blokjes
      const h = Math.min(14, Math.max(2, rms * METER_RMS_SCALE * jitter));
      bar.style.height = h + "px";
    });
  }
}

function startChannelMeterLoop() {
  renderChannelMeters();
  const el = document.getElementById("channelMeters");
  if (el) el.classList.remove("hidden");
  const tick = () => {
    updateChannelMeterLevels();
    channelMeterRafId = requestAnimationFrame(tick);
  };
  if (channelMeterRafId == null) channelMeterRafId = requestAnimationFrame(tick);
}

function stopChannelMeterLoop() {
  if (channelMeterRafId != null) {
    cancelAnimationFrame(channelMeterRafId);
    channelMeterRafId = null;
  }
  const el = document.getElementById("channelMeters");
  if (el) { el.classList.add("hidden"); el.innerHTML = ""; }
}

// === Multi-channel transcript state ===

// Per kanaal: lines array, id→line map, parentId→sentences map, pending updates
const channelLines        = new Map(); // channelId → line[]
const channelLineById     = new Map(); // channelId → Map(id → line)
const channelSentenceMap  = new Map(); // channelId → Map(parentId → sentence[])
const channelPendingUpd   = new Map(); // channelId → Map(id → update)

// Voor sessie-terugluister (gemergd, alle kanalen -- met per-kanaal filter)
let playbackLines = [];
let playbackLineById = new Map();
let playbackSentenceMap = new Map();
let playbackChannelId = "default";
let isPlaybackMode = false;
let playbackChannels = [];        // alle channel_id's aanwezig in deze sessie
let playbackActiveChannels = new Set(); // welke channel_id's momenteel getoond worden

// Voor de playback-tijdlijn: totale sessieduur (van de server, of anders
// afgeleid uit het laatste segment) + of er een mix geladen is en vanaf welk
// tijdstip (nodig om currentTime terug te rekenen naar sessie-absolute tijd,
// zie highlightSegmentAt()). De speler speelt altijd de mix van de getoonde
// kanalen (/audio-mix), niet één kanaal: elke rol heeft een eigen WAV, en één
// kanaal afspelen gaf stilte zodra die spreker zweeg.
let playbackDurationMs = 0;
// Tijdlijn van de geladen sessie (server: transcript.tijdlijn). In het terugluisterscherm staan
// regels, banen, speler en meelezen op SESSIEtijd (pauzes en onderbrekingen tellen mee); een
// regel houdt zijn KANAALtijd (k_start_ms/k_end_ms) voor het fragment uit de eigen WAV en voor
// correcties. Zie docs/API.md "Tijdlijn".
let playbackTijdlijn = null;
let playbackVerversVerouderd = null; // definitief transcript gemaakt met andere naden dan de tijdlijn nu geeft
let playbackAudioLoaded = false;
let playbackAudioSliceStartMs = 0;

// Eén of enkele sprekers terugluisteren zonder hun stiltes: spraakstukken uit de
// AUDIO per kanaal (server: /sessions/{id}/speech_regions, Silero), niet uit het
// transcript -- een gemiste zin moet hoorbaar blijven. Alleen actief als niet alle
// kanalen getoond worden; met iedereen aan speelt alles door, pauzes incluis.
const SKIP_LEAD_MS  = 500;  // eerder beginnen: eerste woord niet afkappen
const SKIP_TAIL_MS  = 300;  // uitloop na het stuk
const SKIP_MERGE_MS = 800;  // kortere gaten niet overslaan (natuurlijke pauze in een zin)
let playbackSpeechRegions = new Map(); // channel_id -> [[startMs, endMs], ...]
let playbackRegionsSessionId = null;
let playbackSkipRegions = null;        // samengevoegd voor de gekozen kanalen, of null
let playbackSkipping = false;          // een sprong is onderweg
let playbackSessionDate = null; // leesbare datum uit de server, voor de "Sessie terugluisteren"-subtitel

// Voor de read-only sessiesamenvatting (Sessiegegevens/Sprekers/Documenten)
// die tijdens terugluisteren het Bediening/Configuratie-tabbladstelsel
// vervangt, zie updateLiveVsPlaybackUI(). Komen rechtstreeks uit de
// transcript?channel_id=all-respons, geen aparte fetch nodig.
let playbackCaseRef = null;
let playbackPersonRef = null;
let playbackLanguages = {}; // { channel_id: taalcode }
let playbackLanguages2 = {}; // { channel_id: taalcode|null } -- Taal 2, alleen bij taalpaar-kanalen (tolk)
let playbackGehoorverslagGeneratedAt = null;
let playbackGehoorverslagVerouderd = false; // na het laatste verslag nog gecorrigeerd/beoordeeld
let playbackCreatedAt = null; // ruwe %Y%m%dT%H%M%SZ-timestamp, voor formatDutchDateTime()
let playbackConnection = {};  // verbindingsstatus per kanaal (knop "Doorgaan met deze sessie")
let tolkStand = null;   // GET /sessions/{id}/tolkcontrole
let tolkNietInBeeld = 0; // signaleringen zonder zichtbare beurt in het transcript
let tolkBezig = false;  // deze browser wacht op een lopende controle
let playbackVaststelling = {};        // {status: vastgesteld|heropend, version, at, by, ...} of {}
let playbackUnmatchedCorrections = []; // correcties zonder segment meer (na Ververs) = conflict
let playbackRefreshStatus = null;      // "done" = definitief transcript aanwezig

// True terwijl de gebruiker de transportbalk-scrubber vasthoudt -- voorkomt dat
// de timeupdate-listener (renderPlaybackTimeline()) de balk tijdens het slepen
// zelf terugzet naar de actuele afspeelpositie.
let isScrubbingPlayback = false;

// === Opname state ===

// uid → { ws, channelId, audioContext, mediaStream, workletNode, recorderWorker, mediaRecorder, watchdog }
const activeConnections = new Map();

let currentSessionId  = null;
let isRecording       = false;
let isPaused          = false;
let klokTimer         = null;
let serverUseAudioWorklet = true;
let startTime         = null;
let timerInterval     = null;
let lastBufferTranscription = "";
let lastBufferTranslation   = "";
let lastStatus              = "active_transcription";

// Tijdlijn (docs/reviews/2026-12-21-voorstel-tijdlijn-v2.md): deze pagina heeft één klok
// (performance.now) voor alle kanalen; PAGINA_ID onderscheidt haar van een latere pagina
// (verversen begint die klok opnieuw). Elke 15 s meet elk kanaal het klokverschil met de
// server (ping-pong); dat houdt de verbinding ook levend tijdens een pauze, zonder
// kunstmatige stilte in de opname.
const PAGINA_ID = crypto.randomUUID();
const KLOK_INTERVAL_MS = 15000;

// === DOM refs ===

const recordButton       = document.getElementById("recordButton");
const pauseButton        = document.getElementById("pauseButton");
const stopButton         = document.getElementById("stopButton");
const refreshButton      = document.getElementById("refreshButton");
const refreshPlaybackButton = document.getElementById("refreshPlaybackButton");
const gehoorverslagButton = document.getElementById("gehoorverslagButton");
const liveTranscriptDiv  = document.getElementById("liveTranscript");
if (liveTranscriptDiv) liveTranscriptDiv.style.whiteSpace = "pre-wrap";
const connectionStatusSpan = document.getElementById("connectionStatus");
const modeStatusSpan       = document.getElementById("modeStatus");
const asrStatusSpan        = document.getElementById("asrStatus");
const asrStatusSpinner     = document.getElementById("asrStatusSpinner");
const connectionStatusDot  = document.getElementById("connectionStatusDot");
const modeStatusDot        = document.getElementById("modeStatusDot");
const asrStatusDot         = document.getElementById("asrStatusDot");
const timerSpan            = document.getElementById("recordingTimer");
const hintText             = document.getElementById("hintText");

const landingPage        = document.getElementById("landingPage");
const workspaceMain      = document.querySelector(".app-main");
const newSessionBtn      = document.getElementById("newSessionBtn");
const landingSearchInput = document.getElementById("landingSearchInput");

// === Status UI helpers ===

function setStatusDot(el, state) {
  if (!el) return;
  el.className = `status-dot dot-${state}`;
}

function setConnectionStatus(connectedCount, totalCount) {
  if (!connectionStatusSpan) return;
  if (connectedCount === 0) {
    connectionStatusSpan.textContent = "Niet verbonden";
    connectionStatusSpan.className = "status-value status-disconnected";
    setStatusDot(connectionStatusDot, "disconnected");
  } else if (connectedCount < totalCount) {
    connectionStatusSpan.textContent = `${connectedCount}/${totalCount} verbonden`;
    connectionStatusSpan.className = "status-value status-recording";
    setStatusDot(connectionStatusDot, "recording");
  } else {
    connectionStatusSpan.textContent = totalCount === 1 ? "Verbonden" : `${connectedCount} kanalen verbonden`;
    connectionStatusSpan.className = "status-value status-connected";
    setStatusDot(connectionStatusDot, "connected");
  }
}

function setModeStatus(text) {
  if (modeStatusSpan) modeStatusSpan.textContent = text;
  setStatusDot(modeStatusDot, text && text !== "–" ? "connected" : "neutral");
}

// Ruwe heuristiek op de tekst zelf i.p.v. elke bestaande aanroepplek van
// setAsrStatus (tientallen, verspreid door dit bestand) te moeten voorzien
// van een expliciete status-parameter -- goed genoeg voor een puur visuele stip.
function setAsrStatus(text) {
  if (asrStatusSpan) asrStatusSpan.textContent = text;
  const t = (text || "").toLowerCase();
  let dot = "neutral";
  if (t.includes("actief")) dot = "connected";
  else if (t.includes("gepauzeerd") || t.includes("ververst")) dot = "recording";
  else if (t.includes("gestopt") || t.includes("mislukt") || t.includes("geen audio") || t.includes("verbroken") || t.includes("fout")) dot = "disconnected";
  setStatusDot(asrStatusDot, dot);
}

// === Stop: wachten op de laatste batch-zin ===
// Server past de allerlaatste, batch-bevestigde zin na Stop asynchroon toe
// (_flush_final_batch_tail, kan een paar seconden duren -- zie audio_processor.py
// cleanup()). pendingFinalTailChannels houdt bij welke kanalen nog een
// is_final-segment_update moeten sturen; finalTailTimeoutId is een fallback zodat
// de spinner nooit blijft hangen als er (bv. omdat er niets te flushen was) nooit
// zo'n update binnenkomt.
let pendingFinalTailChannels = new Set();
let finalTailTimeoutId = null;

function showFinalizingSpinner() {
  if (asrStatusSpinner) {
    asrStatusSpinner.classList.remove("hidden");
    asrStatusSpinner.classList.add("spinning");
  }
}

function hideFinalizingSpinner() {
  if (asrStatusSpinner) {
    asrStatusSpinner.classList.add("hidden");
    asrStatusSpinner.classList.remove("spinning");
  }
}

function resolveFinalTailChannel(channelId) {
  if (!pendingFinalTailChannels.has(channelId)) return;
  pendingFinalTailChannels.delete(channelId);
  if (pendingFinalTailChannels.size === 0) {
    if (finalTailTimeoutId) { clearTimeout(finalTailTimeoutId); finalTailTimeoutId = null; }
    if (awaitingFinalTranscript) return; // spinner/status blijven tot het definitieve transcript er is
    hideFinalizingSpinner();
    setAsrStatus("Klaar");
  }
}

// === Definitief transcript na Stop (2026-11-18) ===
// De server draait na een bewuste Stop zelf "Ververs" (het complete pad, dat geen
// zinnen mist); hier wachten we daarop en tonen we daarna het definitieve transcript.
// Tot dan blijft de live/incrementele tekst zichtbaar.
let awaitingFinalTranscript = false;

async function waitForFinalTranscript(sessionId) {
  awaitingFinalTranscript = true;
  showFinalizingSpinner();
  setAsrStatus("Definitief transcript wordt gemaakt…");
  const t0 = Date.now();
  let seenRunning = false;
  try {
    while (true) {
      // Nieuwe opname gestart of andere sessie geopend: niet meer wachten.
      if (isRecording || currentSessionId !== sessionId) return;
      let st = {};
      try {
        const resp = await fetch(`/sessions/${encodeURIComponent(sessionId)}/refresh_status`);
        if (resp.ok) st = await resp.json();
      } catch (e) { /* netwerk even weg: opnieuw proberen */ }
      if (st.status === "running" || st.trigger === "auto_after_stop") seenRunning = true;
      if (seenRunning && st.status === "done") {
        await loadSessionTranscript(sessionId);
        setAsrStatus("Definitief transcript klaar.");
        return;
      }
      if (seenRunning && st.status === "failed") {
        setAsrStatus("Definitief transcript maken mislukt — gebruik 'Ververs Transcriptie'.");
        alert("Het definitieve transcript kon niet automatisch worden gemaakt: " +
              (st.error || "onbekende fout") + "\nGebruik 'Ververs Transcriptie' om het opnieuw te proberen.");
        return;
      }
      // Niet gestart (bv. automatisch Ververs uitgeschakeld op de server).
      // (Zolang er na een storing nog audio verstuurd moet worden, blijven wachten.)
      if (!seenRunning && drainingLinks.size === 0 && Date.now() - t0 > 30000) { setAsrStatus("Klaar"); return; }
      await new Promise(r => setTimeout(r, 2000));
    }
  } finally {
    awaitingFinalTranscript = false;
    hideFinalizingSpinner();
  }
}

function updateRecordButtonUI() {
  const startFromConfigBtn = document.getElementById("startFromConfigBtn");
  if (!recordButton) return;
  if (!isRecording) {
    recordButton.classList.remove("hidden");
    // Bij het bekijken van een opgeslagen sessie is "Start" misleidend (lijkt
    // deze sessie te hervatten) -- de knop doet functioneel nog steeds
    // hetzelfde (startRecording() reset playback-state al correct), alleen
    // het label maakt duidelijk dat dit een NIEUWE opname begint.
    recordButton.innerHTML = isViewingStoredSession()
      ? '<svg class="icon"><use href="#icon-mic"></use></svg> Nieuwe opname starten'
      : '<svg class="icon"><use href="#icon-mic"></use></svg> Start';
    recordButton.classList.remove("recording");
    // In de sessiesamenvatting is dit de secundaire "verlaat het overzicht"-
    // actie, niet de hoofdhandeling van dit scherm (zie .button-secondary,
    // eerder gebruikt voor "Ververs Transcriptie").
    recordButton.classList.toggle("button-secondary", isViewingStoredSession());
    if (pauseButton) pauseButton.classList.add("hidden");
    if (stopButton) stopButton.classList.add("hidden");
    if (refreshButton) refreshButton.classList.add("hidden");
    document.getElementById("tolkcontroleLiveButton")?.classList.add("hidden");
    if (startFromConfigBtn) {
      // Zelfde label-logica als recordButton hierboven, voor consistentie
      // tussen de twee knoppen die allebei startRecording() aanroepen.
      startFromConfigBtn.innerHTML = isViewingStoredSession()
        ? '<svg class="icon"><use href="#icon-mic"></use></svg> Nieuwe opname starten'
        : '<svg class="icon"><use href="#icon-mic"></use></svg> Start opname';
      startFromConfigBtn.classList.remove("hidden");
    }
  } else {
    recordButton.classList.add("hidden");
    if (startFromConfigBtn) startFromConfigBtn.classList.add("hidden");
    if (pauseButton) {
      pauseButton.classList.remove("hidden");
      pauseButton.innerHTML = isPaused
        ? '<svg class="icon"><use href="#icon-play"></use></svg> Hervatten'
        : '<svg class="icon"><use href="#icon-pause"></use></svg> Pauze';
      pauseButton.classList.toggle("paused", isPaused);
    }
    if (stopButton) {
      stopButton.classList.remove("hidden");
      stopButton.classList.add("recording");
    }
    // Alleen klikbaar tijdens Pauze -- tijdens actief opnemen zijn er nog geen
    // stabiele WAV-grenzen om vanaf te herbouwen (zie audio_processor.py flag=3).
    if (refreshButton) refreshButton.classList.toggle("hidden", !isPaused);
    document.getElementById("tolkcontroleLiveButton")?.classList.toggle("hidden", !isPaused || !tolkKanStarten());
  }
}

function updateHint() {
  if (!hintText) return;
  if (isViewingStoredSession()) {
    hintText.innerHTML = "Je bekijkt een opgeslagen sessie. Klik <strong>Nieuwe opname starten</strong> voor een nieuwe opname.";
  } else if (!isRecording) {
    hintText.innerHTML = "Stel kanalen in via <strong>Configuratie</strong>, dan klik <strong>Start</strong>.";
  } else if (isPaused) {
    hintText.textContent = "Gepauzeerd. Klik Hervatten om door te gaan, of Stop om te beëindigen.";
  } else {
    hintText.textContent = "Opname loopt. Spreek in de microfoon(s).";
  }
}

// Onderscheidt "écht een opgeslagen/afgeronde sessie bekijken" van "Ververs
// Transcriptie tijdens Pauze" -- dat laatste zet isPlaybackMode ook tijdelijk
// op true voor een statische snapshot van de HUIDIGE, nog actieve sessie, en
// moet dus gewoon Hervatten/Stop blijven tonen i.p.v. de sessie-infoweergave.
function isViewingStoredSession() {
  return !isRecording && isPlaybackMode && !!currentSessionId;
}

// Centrale schakelaar tussen de live- en playback-weergave: titel/subtitel,
// live-verbindingsstatus (betekenisloos zonder actieve sessie) en het
// sessie-infopaneel i.p.v. de losse Start-knop. Aangeroepen op elk van de 3
// plekken waar isRecording/isPlaybackMode al wijzigen -- geen nieuwe state.
function updateLiveVsPlaybackUI() {
  const viewing = isViewingStoredSession();

  const titleEl    = document.getElementById("mainPanelTitle");
  const subtitleEl = document.getElementById("mainPanelSubtitle");
  if (titleEl) titleEl.textContent = viewing ? "Sessie terugluisteren" : "Live transcriptie";
  if (subtitleEl) {
    const parts = [];
    if (viewing) {
      parts.push(playbackCreatedAt ? formatDutchDateTime(playbackCreatedAt) : (playbackSessionDate || "onbekende datum"));
      // Zaaknummer is de primaire identiteit van een sessie als het er is
      // (zelfde principe als de sessielijst op het Werkoverzicht) -- de
      // sessie-id is dan alleen nog secundaire/technische info, niet meer
      // in deze titelregel.
      if (playbackCaseRef) parts.push(`Zaak ${playbackCaseRef}`);
      else if (currentSessionId) parts.push(`sessie ${currentSessionId.substring(0, 12)}…`);
    }
    subtitleEl.textContent = parts.join(" · ");
    subtitleEl.classList.toggle("hidden", parts.length === 0);
  }

  // Tijdens terugluisteren vervangt de vaste, read-only sessiesamenvatting
  // (hieronder) het hele Bediening/Configuratie-tabbladstelsel -- niet omdat
  // bijconfigureren de bekeken sessie zou beschadigen (dat gebeurt niet),
  // maar omdat zichtbare tabbladen anders suggereren dat je iets van de
  // bekeken sessie aanpast, wat verwarrend is in een juridische context.
  // "Nieuwe opname starten" (in de samenvatting) brengt de normale
  // werkomgeving mét tabbladen weer terug.
  const tabBar = document.getElementById("tabBar");
  if (tabBar) tabBar.classList.toggle("hidden", viewing);
  if (viewing) {
    // Forceer terug naar het Bediening-paneel als Configuratie nog actief
    // stond -- dat paneel bevat de samenvatting hieronder, Configuratie zelf
    // is nu onbereikbaar (tab-bar is immers verborgen).
    document.querySelector('.tab-btn[data-tab="control"]')?.click();
  }

  const connectionRow = document.getElementById("connectionStatusRow");
  const modeRow        = document.getElementById("modeStatusRow");
  const asrRow         = document.getElementById("asrStatusRow");
  if (connectionRow) connectionRow.classList.toggle("hidden", viewing);
  if (modeRow) modeRow.classList.toggle("hidden", viewing);
  if (asrRow) asrRow.classList.toggle("hidden", viewing);

  const infoPanel = document.getElementById("sessionInfoPanel");
  const cardsEl   = document.getElementById("sessionInfoCards");
  if (infoPanel) infoPanel.classList.toggle("hidden", !viewing);
  if (cardsEl && viewing) {
    cardsEl.innerHTML = buildSessionInfoCardsHTML();
  }

  updateRecordButtonUI();
  updateHint();
}

// Bouwt de drie read-only samenvattingskaarten (Sessiegegevens/Sprekers/
// Documenten) die tijdens terugluisteren het tabbladstelsel vervangen, zie
// updateLiveVsPlaybackUI() hierboven. "Microfoon" per spreker is bewust
// weggelaten -- dat is pure client-side apparaatkeuze, nooit naar de server
// gestuurd of opgeslagen, en dus niet betrouwbaar bekend voor een sessie die
// (mogelijk na een herstart) van disk geladen is.
function buildSessionInfoCardsHTML() {
  const dateText = playbackCreatedAt ? formatDutchDateTime(playbackCreatedAt) : (playbackSessionDate || "onbekend");

  // Volgorde: zaaknummer (indien aanwezig, primaire identiteit) -> datum ->
  // duur -> status -> sessie-id als kleinere, secundaire technische regel
  // (zie .session-info-id hieronder in style.css), niet meer gelijkwaardig
  // aan de andere rijen.
  const sessieRows = [];
  if (playbackCaseRef) sessieRows.push(["Zaaknummer", playbackCaseRef]);
  sessieRows.push(["Datum", dateText]);
  sessieRows.push(["Duur", formatMs(getPlaybackDurationMs())]);
  // "Opgeslagen" is geen verzonnen gegeven -- deze kaart wordt uitsluitend
  // getoond wanneer isViewingStoredSession() al waar is, dus dit beschrijft
  // simpelweg de huidige, altijd-ware schermstaat.
  sessieRows.push(["Status", "Opgeslagen"]);

  const sessieCard = `<div class="session-info-card">
    <p class="session-info-title">Sessiegegevens</p>
    <dl class="session-info-list">${sessieRows.map(([label, value]) =>
      `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`
    ).join("")}</dl>
    <p class="session-info-id">Sessie-id: ${currentSessionId ? escapeHtml(`${currentSessionId.substring(0, 12)}…`) : "-"}</p>
  </div>`;

  const speakerCards = playbackChannels.map(ch => {
    const roleId = channelIdToRoleId(ch);
    const color = getRoleColor(roleId);
    const label = getRoleLabel(roleId);
    const lang2 = playbackLanguages2[ch];
    // Taal 2 is alleen bekend als dit kanaal ooit met een lang2-queryparam
    // verbonden heeft (typisch de tolk) -- zie get_channel_language2() op de
    // backend. Zonder die waarde tonen we gewoon de ene bekende taal, geen
    // verzonnen tweede regel.
    const langText = lang2
      ? `Taal 1: ${(playbackLanguages[ch] || "-").toUpperCase()} · Taal 2: ${lang2.toUpperCase()}`
      : (playbackLanguages[ch] || "-").toUpperCase();
    return `<div class="speaker-card">
      <span class="channel-filter-dot" style="background:${color}"></span>
      <span class="speaker-card-role">${escapeHtml(label)}</span>
      <span class="speaker-card-lang">${escapeHtml(langText)}</span>
    </div>`;
  }).join("") || `<p class="session-info-empty">Geen kanalen bekend</p>`;
  const sprekersCard = `<div class="session-info-card">
    <p class="session-info-title">Sprekers</p>
    ${speakerCards}
  </div>`;

  const hasReport = !!playbackGehoorverslagGeneratedAt;
  const gehoorverslagStatus = hasReport
    ? `Laatst gegenereerd op ${new Date(playbackGehoorverslagGeneratedAt).toLocaleString("nl-NL")}`
      + (playbackGehoorverslagVerouderd ? " · verouderd: daarna gecorrigeerd" : "")
    : "Nog niet gegenereerd";
  const documentenCard = `<div class="session-info-card">
    <p class="session-info-title">Documenten</p>
    <div class="doc-status-row">
      <svg class="icon"><use href="#icon-document"></use></svg>
      <span>Gehoorverslag</span>
      <span class="doc-status-value${hasReport ? "" : " doc-status-pending"}">${escapeHtml(gehoorverslagStatus)}</span>
    </div>
  </div>`;

  return sessieCard + sprekersCard + documentenCard;
}

// === Timer ===

function startTimer() {
  if (!timerSpan) return;
  startTime = Date.now();
  clearInterval(timerInterval);
  timerInterval = setInterval(() => {
    const s = Math.max(0, Math.floor((Date.now() - startTime) / 1000));
    const mm = String(Math.floor(s / 60)).padStart(2, "0");
    const ss = String(s % 60).padStart(2, "0");
    timerSpan.textContent = `${mm}:${ss}`;
  }, 1000);
}

function resetTimer() {
  clearInterval(timerInterval);
  timerInterval = null;
  if (timerSpan) timerSpan.textContent = "00:00";
}

// === Microfoonlijst ===

async function refreshMicrophoneList() {
  if (!navigator.mediaDevices?.enumerateDevices) return;
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    // Zonder toestemming geeft de browser geen id's. "default"/"communications" zijn
    // aliassen die met de Windows-instelling meeveranderen: een kanaal hoort aan een
    // vaste microfoon te hangen (ADR-002), dus alleen de echte apparaten tonen.
    availableMics = devices.filter(d => d.kind === "audioinput" && d.deviceId
      && d.deviceId !== "default" && d.deviceId !== "communications");
    renderChannelConfigs();
  } catch (e) {
    console.warn("Cannot enumerate audio devices:", e);
  }
}

// De browser noemt de microfoons pas na toestemming. Daarom bij het openen van Configuratie
// vragen, niet pas bij Start: anders is er bij het kiezen alleen "Systeemstandaard".
let micVraagLoopt = false;
async function vraagMicrofoonToestemming() {
  if (micVraagLoopt || !navigator.mediaDevices?.getUserMedia) return;
  micVraagLoopt = true;
  const melding = document.getElementById("micToestemming");
  let tekst = "";
  try {
    await refreshMicrophoneList();
    if (!availableMics.length) {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      await refreshMicrophoneList();  // vóór het stoppen: sommige browsers noemen ze alleen zolang er een loopt
      stream.getTracks().forEach(t => t.stop());
    }
  } catch (e) {
    tekst = e.name === "NotFoundError"
      ? "Geen microfoon gevonden. Sluit er een aan; de lijst werkt zichzelf bij."
      : e.name === "NotAllowedError"
        ? "De browser heeft geen toegang tot de microfoon. Sta de microfoon toe via het icoon links van het adres."
        : `De microfoons konden niet worden opgehaald (${e.name}).`;
  } finally {
    micVraagLoopt = false;
  }
  if (melding) { melding.textContent = tekst; melding.classList.toggle("hidden", !tekst); }
}

// === Per-kanaal WebSocket + audio ===

function buildWebSocketUrl(sessionId, channelId, cfg) {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const params = new URLSearchParams({ session_id: sessionId, channel_id: channelId, lang: cfg.language || "nl", gate_framed: "1" });
  if (cfg.language2) params.set("lang2", cfg.language2);
  // Elk kanaal opent zijn eigen WS-verbinding maar deelt dezelfde session_id;
  // de backend merget case_ref/person_ref per sessie (SessionManager.create_or_update),
  // dus het is onschadelijk dat elk kanaal dezelfde waarde meestuurt.
  if (sessionCaseRef) params.set("case_ref", sessionCaseRef);
  if (sessionPersonRef) params.set("person_ref", sessionPersonRef);
  return `${proto}//${location.host}/ws?${params}`;
}

async function openAudioStream(link, cfg, useWorklet) {
  // AGC/echo-cancellation/noise-suppression expliciet uit: deze normaliseren volume
  // en vervormen het signaal, wat zowel de cross-kanaal RMS-arbitrage ondermijnt
  // (lek wordt opgepompt richting normaal niveau) als de ruwe audio-integriteit aantast.
  const audioConstraints = {
    autoGainControl: false,
    echoCancellation: false,
    noiseSuppression: false,
    ...(cfg.deviceId ? { deviceId: { exact: cfg.deviceId } } : {}),
  };

  const stream = await navigator.mediaDevices.getUserMedia({ audio: audioConstraints });

  const audioContext = new (window.AudioContext || window.webkitAudioContext)();

  let workletNode = null;
  let recorderWorker = null;
  let mediaRecorder = null;
  let watchdog = null;

  if (useWorklet) {
    await audioContext.audioWorklet.addModule("/web/pcm_worklet.js");
    const source = audioContext.createMediaStreamSource(stream);
    workletNode = new AudioWorkletNode(audioContext, "pcm-worklet-processor", {
      numberOfInputs: 1, numberOfOutputs: 0, channelCount: 1,
    });
    source.connect(workletNode);

    recorderWorker = new Worker("/web/recorder_worker.js");
    recorderWorker.postMessage({ command: "init", config: { sampleRate: audioContext.sampleRate } });
    console.log("[AUDIO]", link.channelId, "samplefrequentie browser:", audioContext.sampleRate);
    recorderWorker.onmessage = e => {
      const d = e.data;
      if (d.anker) stuurAnker(link, audioContext, stream, d.anker);
      if (!d.buffer) return;
      // Frame: [vlag][uint16 reeks_nr][uint32 opnamenummer][s16le PCM] (little-endian).
      // De vlag bepaalt alleen of de server dit fragment naar ASR doorlaat, nooit of het
      // wordt opgenomen (WAV blijft altijd compleet). Verbinding weg? Bufferen en na
      // herstel nasturen vanaf het opnamenummer dat de server nog mist (sendAudioFrame).
      const pcm = new Uint8Array(d.buffer);
      const framed = new Uint8Array(pcm.length + 7);
      const dv = new DataView(framed.buffer);
      dv.setUint8(0, d.gateOpen ? 1 : 0);
      dv.setUint16(1, link.reeksNr, true);
      dv.setUint32(3, d.nr, true);
      framed.set(pcm, 7);
      sendAudioFrame(link, framed, d.nr, pcm.length / 2);
    };

    channelAudioState.set(cfg.uid, { rms: 0, combinedGateOpen: true });

    let lastActivity = Date.now();
    workletNode.port.onmessage = e => {
      lastActivity = Date.now();
      const { buffer: pcmData, rms } = e.data; // pcmData: Float32Array

      const state = channelAudioState.get(cfg.uid);
      const durationMs = pcmData.length / audioContext.sampleRate * 1000;
      const gateOpen = leakGate.push(cfg.uid, rms, durationMs, performance.now()) || !crossGateEnabled;
      if (state) {
        state.rms = rms;
        state.combinedGateOpen = gateOpen;
      }

      const ab = pcmData.buffer;
      recorderWorker.postMessage({ command: "record", buffer: ab, gateOpen, frame: e.data.frame }, [ab.slice(0)]);
    };

    watchdog = setInterval(() => {
      if (isRecording && !isPaused && Date.now() - lastActivity > 5000) {
        setAsrStatus("Geen audio — controleer microfoon");
      }
    }, 3000);

  } else {
    mediaRecorder = new MediaRecorder(stream);
    mediaRecorder.ondataavailable = e => {
      // WebM-modus (alleen zonder --pcm-input): geen buffering/hervatten mogelijk, de
      // server decodeert één doorlopende WebM-stroom.
      if (e.data.size > 0 && link.ws && link.ws.readyState === WebSocket.OPEN) link.ws.send(e.data);
    };
    mediaRecorder.start(250);
  }

  return { audioContext, mediaStream: stream, workletNode, recorderWorker, mediaRecorder, watchdog };
}

function cleanupChannelConnection(uid) {
  const conn = activeConnections.get(uid);
  if (!conn) return;

  // Loopt er een herverbind-poging en hoeft deze link niet meer na te sturen: stoppen.
  if (!drainingLinks.has(uid)) clearTimeout(conn.timer);
  clearInterval(conn.watchdog);

  if (conn.recorderWorker) {
    try { conn.recorderWorker.terminate(); } catch (e) {}
  }
  if (conn.workletNode) {
    try { conn.workletNode.port.onmessage = null; conn.workletNode.disconnect(); } catch (e) {}
  }
  if (conn.mediaRecorder && conn.mediaRecorder.state !== "inactive") {
    try { conn.mediaRecorder.stop(); } catch (e) {}
  }
  if (conn.mediaStream) {
    try { conn.mediaStream.getTracks().forEach(t => t.stop()); } catch (e) {}
  }
  if (conn.audioContext) {
    try { conn.audioContext.close(); } catch (e) {}
  }

  activeConnections.delete(uid);
  channelAudioState.delete(uid);
  leakGate.remove(uid);
  updateConnectionStatus();
}

function updateConnectionStatus() {
  const total = channelConfigs.length;
  // Een link die opnieuw verbindt (of niet meer hervat kan worden) telt niet als verbonden.
  const connected = [...activeConnections.values()]
    .filter(l => !(l && (l.reconnecting || l.failed))).length;
  setConnectionStatus(connected, total);
}

// Wacht op het config-bericht van de server. Weigert met .code = close-code (bv. 4404:
// sessie niet te hervatten) als de verbinding vóór het config-bericht sluit.
function waitForConfig(ws, channelId, timeoutMs = 8000) {
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error(`WebSocket timeout (${channelId})`)), timeoutMs);
    ws.onerror = () => { clearTimeout(timeout); reject(new Error(`WebSocket fout (${channelId})`)); };
    ws.onclose = (ev) => {
      clearTimeout(timeout);
      const err = new Error(`WebSocket gesloten (${channelId})`);
      err.code = ev.code;
      reject(err);
    };
    ws.onmessage = e => {
      let data;
      try { data = JSON.parse(e.data); } catch { return; }
      if (data.type === "config") { clearTimeout(timeout); resolve(data); }
    };
  });
}

function attachLinkHandlers(link) {
  const ws = link.ws;
  // Transcript-messagehandler instellen
  ws.onmessage = e => {
    let data;
    try { data = JSON.parse(e.data); } catch { return; }
    if (data && data.type === "klok_pong") { klokPong(link, data); return; }
    handleChannelMessage(data, link.channelId);
  };
  ws.onclose = (event) => {
    // [DIAG] "verdwenen helft opname"-onderzoek (2026-07-19): code/reason/wasClean van
    // de onderliggende WS-close loggen, om vast te stellen OF en WAAROM de verbinding brak.
    console.log(
      "[DIAG][WS_CLOSE]", link.channelId,
      "code=" + event.code, "reason=" + JSON.stringify(event.reason),
      "wasClean=" + event.wasClean, "isRecording=" + isRecording, "isPaused=" + isPaused
    );
    if (link.ws !== ws) return; // oude verbinding die al vervangen is
    onLinkClosed(link, event);
  };
  ws.onerror = () => {
    console.log("[DIAG][WS_ERROR]", link.channelId, "isRecording=" + isRecording, "isPaused=" + isPaused);
  };
}

async function startChannelConnection(cfg, sessionId, opts = {}) {
  const channelId = getChannelId(cfg);
  // Nieuwe opnamereeks (microfoon start): eigen UUID. "Doorgaan met deze sessie" (resume)
  // gaat verder in de bestaande WAV; hoeveel tijd er tussen zat, volgt uit de tijdlijn.
  const reeksId = crypto.randomUUID();
  let wsUrl = linkUrl({ sessionId, channelId, cfg, reeksId });
  if (opts.resume) wsUrl += "&resume=1";
  const ws = new WebSocket(wsUrl);

  // Wacht op config-bericht van server
  const configData = await waitForConfig(ws, channelId);

  // Sla audio-modus op (van eerste kanaal)
  if (activeConnections.size === 0) {
    serverUseAudioWorklet = !!configData.useAudioWorklet;
    setModeStatus(serverUseAudioWorklet ? "AudioWorklet (PCM)" : "MediaRecorder (WebM)");
  }

  // "link": de verbinding van dit kanaal, met vervangbare ws (opnieuw verbinden) en de
  // audiobuffer voor nasturen. Staat zelf in activeConnections, zodat bestaande code die
  // conn.ws gebruikt (Stop, Pauze, keep-alive, Ververs) altijd de actuele ws pakt.
  const link = createLink(ws, cfg, channelId, sessionId, reeksId);
  link.reeksNr = Number(configData.reeks_nr || 0);
  attachLinkHandlers(link);
  klokSync(link);

  // Audio openen
  const audioResources = await openAudioStream(link, cfg, serverUseAudioWorklet);
  Object.assign(link, audioResources);

  activeConnections.set(cfg.uid, link);
  updateConnectionStatus();
}

// ======================================================================
// Verbindingsverlies (plan fase 2, 2026-11-18; tijdlijn 2026-12-21): melding, audio
// bufferen in het geheugen en automatisch opnieuw verbinden op dezelfde sessie (resume=1).
// Doel: geen audio kwijt bij een wifi-hapering -- de audio is het bewijs.
//   - Elk audioframe draagt zijn opnamenummer (16 kHz-samples sinds de start van de reeks).
//   - Verbinding weg: frames en tekstberichten gaan in de buffer (max BACKLOG_MAX_SAMPLES).
//     Buffer vol: het frame vervalt, het opnamenummer loopt door -> de server ziet zelf
//     exact hoeveel audio ontbreekt.
//   - Na herverbinding meldt de server tot welk opnamenummer hij heeft (volgend_nr); de
//     browser stuurt vanaf daar opnieuw. Daarom blijven ook de laatste RESEND_RETAIN_SAMPLES
//     aan verstuurde audio bewaard: wat vlak voor de storing verstuurd was, kan onderweg
//     verloren zijn. Ankers gaan altijd opnieuw mee (de server negeert dubbele).
// Alleen in PCM-modus (AudioWorklet); in WebM-modus kan een stroom niet hervat worden.
// ======================================================================
const SAMPLES_PER_SEC = 16000;
const RESEND_RETAIN_SAMPLES = 120 * SAMPLES_PER_SEC;     // 2 min verstuurde audio bewaren
const BACKLOG_MAX_SAMPLES = 30 * 60 * SAMPLES_PER_SEC;   // max 30 min onverstuurde audio
const drainingLinks = new Map(); // gestopt tijdens een storing: nog audio na te sturen

function linkUrl({ sessionId, channelId, cfg, reeksId }) {
  return buildWebSocketUrl(sessionId, channelId, cfg) +
    `&reeks=${encodeURIComponent(reeksId)}&pagina=${encodeURIComponent(PAGINA_ID)}`;
}

function createLink(ws, cfg, channelId, sessionId, reeksId) {
  return {
    ws, cfg, channelId, sessionId, reeksId, uid: cfg.uid,
    reeksNr: 0,
    wachtrij: [],      // [{soort: "frame"|"tekst", nr, len, data, verstuurd, anker}]
    laatsteNr: 0,      // opnamenummer na het laatst opgenomen frame
    onverstuurd: 0,    // samples audio in de wachtrij die nog niet verstuurd zijn
    verlorenSamples: 0,// audio die niet bewaard kon worden (buffer vol)
    reconnecting: false, attempt: 0, closedAt: null, timer: null,
    failed: false,     // server kan de sessie niet meer hervatten
    stopRequested: false,
  };
}

function linkOpen(link) {
  return link.ws && link.ws.readyState === WebSocket.OPEN && !link.reconnecting;
}

function sendAudioFrame(link, framed, nr, samples) {
  link.laatsteNr = nr + samples;
  if (linkOpen(link)) {
    try { link.ws.send(framed); } catch (e) {}
    link.wachtrij.push({ soort: "frame", nr, len: samples, data: framed, verstuurd: true });
    trimSentFrames(link);
    return;
  }
  if (link.failed || link.onverstuurd + samples > BACKLOG_MAX_SAMPLES) {
    // Buffer vol (of niet meer te hervatten): dit stuk audio gaat verloren. Het
    // opnamenummer loopt door, dus de server legt het gat exact vast.
    link.verlorenSamples += samples;
    return;
  }
  link.wachtrij.push({ soort: "frame", nr, len: samples, data: framed, verstuurd: false });
  link.onverstuurd += samples;
}

// Tekstbericht voor de tijdlijn (anker, pauze, kanaal_stop): zelfde wachtrij als de
// audio, zodat de volgorde bewaard blijft.
function sendText(link, bericht) {
  const data = JSON.stringify(bericht);
  const anker = bericht.type === "anker";
  if (linkOpen(link)) {
    try { link.ws.send(data); } catch (e) {}
    if (anker) link.wachtrij.push({ soort: "tekst", nr: bericht.nr, len: 0, data, verstuurd: true, anker });
    return;
  }
  if (link.failed) return;
  link.wachtrij.push({ soort: "tekst", nr: bericht.nr ?? link.laatsteNr, len: 0, data, verstuurd: false, anker });
}

function stuurAnker(link, ctx, stream, a) {
  // Opnamemoment benaderen: contextpositie -> paginaklok via getOutputTimestamp() (koppelt de
  // contexttijd aan performance.now() aan de uitvoerkant), min outputLatency, min de
  // invoervertraging als de browser die geeft. Alle ruwe waarden gaan mee; de server
  // rekent (whisperlivekit/tijdlijn.py) en kent er een onzekerheid aan toe.
  let ts = null;
  try { ts = ctx.getOutputTimestamp(); } catch (e) {}
  let inLat = null, trk = null;
  try {
    const track = stream.getAudioTracks()[0];
    const lat = track && track.getSettings ? track.getSettings().latency : undefined;
    if (typeof lat === "number") inLat = lat * 1000;
    // Chrome/Edge: wat het spoor afleverde en wat er onderweg wegviel (vóór WebAudio). Alleen
    // ruwe meetwaarden in het logboek (F4); de tijdlijn rekent er (nog) niet mee.
    const st = track && track.stats;
    if (st && typeof st.totalFrames === "number") {
      trk = { totaal: st.totalFrames, geleverd: st.deliveredFrames, lat_ms: st.latency,
              gem_lat_ms: st.averageLatency, rate: track.getSettings().sampleRate ?? null };
    }
  } catch (e) {}
  sendText(link, {
    type: "anker", reeks_nr: link.reeksNr, nr: a.nr, pagina_id: PAGINA_ID,
    ctx_frame: a.ctx_frame, ctx_rate: ctx.sampleRate,
    ots_ctx: ts ? ts.contextTime : null, ots_perf: ts ? ts.performanceTime : null,
    out_lat_ms: (ctx.outputLatency || 0) * 1000, base_lat_ms: (ctx.baseLatency || 0) * 1000,
    in_lat_ms: inLat, perf_ontvangst: performance.now(), blok_ms: 128 / ctx.sampleRate * 1000,
    breuk: !!a.breuk, spoor: trk,
  });
}

function trimSentFrames(link) {
  const grens = link.laatsteNr - RESEND_RETAIN_SAMPLES;
  let i = 0;
  while (i < link.wachtrij.length && link.wachtrij[i].verstuurd && link.wachtrij[i].nr + link.wachtrij[i].len < grens) i++;
  if (i > 0) link.wachtrij.splice(0, i);
}

// Stuur alles wat de server nog mist: frames vanaf opnamenummer volgendNr (een frame dat
// daar doorheen loopt alleen vanaf volgendNr), alle bewaarde ankers en de nog niet
// verstuurde tekstberichten -- op volgorde.
function resendFrom(link, volgendNr) {
  let resent = 0;
  for (const m of link.wachtrij) {
    if (m.soort === "tekst") {
      if (!m.verstuurd || m.anker) { try { link.ws.send(m.data); } catch (e) {} }
      m.verstuurd = true;
      continue;
    }
    if (m.nr + m.len <= volgendNr) { m.verstuurd = true; continue; }
    let data = m.data;
    if (m.nr < volgendNr) {
      const skip = volgendNr - m.nr;
      data = new Uint8Array(m.data.length - skip * 2);
      data.set(m.data.subarray(0, 7), 0);
      new DataView(data.buffer).setUint32(3, volgendNr, true);
      data.set(m.data.subarray(7 + skip * 2), 7);
    }
    try { link.ws.send(data); } catch (e) {}
    resent += (data.length - 7) / 2;
    m.verstuurd = true;
  }
  link.onverstuurd = 0;
  trimSentFrames(link);
  return resent;
}

// --- Kloksynchronisatie: drie ping-pongs per ronde; de server legt elke meting vast.
function klokSync(link) {
  for (let i = 0; i < 3; i++) {
    setTimeout(() => {
      if (!linkOpen(link)) return;
      try { link.ws.send(JSON.stringify({ type: "klok_ping", b: performance.now() })); } catch (e) {}
    }, i * 150);
  }
}

function klokPong(link, data) {
  const b1 = performance.now();
  if (!linkOpen(link) || typeof data.b !== "number") return;
  try {
    link.ws.send(JSON.stringify({
      type: "klok", pagina_id: PAGINA_ID, b_verzonden: data.b, b_ontvangen: b1,
      s_mono_ms_pong: data.s_mono_ms, server_id_pong: data.server_id,
    }));
  } catch (e) {}
}

function startKlok() {
  stopKlok();
  klokTimer = setInterval(() => {
    for (const link of activeConnections.values()) if (link && link.wachtrij) klokSync(link);
  }, KLOK_INTERVAL_MS);
}

function stopKlok() {
  if (klokTimer) { clearInterval(klokTimer); klokTimer = null; }
}

function onLinkClosed(link, event) {
  const live = activeConnections.get(link.uid) === link || drainingLinks.has(link.uid);
  // Normale afsluiting (na Stop sluit de server zelf, zie TriviasServer) of WebM-modus.
  if (!live || (!isRecording && !link.stopRequested) || !serverUseAudioWorklet || link.stopDelivered) {
    handleChannelClose(link.uid, link.channelId);
    return;
  }
  if (event && event.code === 4404) { markLinkFailed(link); return; }
  if (link.reconnecting) return;
  link.reconnecting = true;
  link.closedAt = Date.now();
  link.attempt = 0;
  updateConnectionBanner();
  scheduleReconnect(link);
}

function scheduleReconnect(link) {
  const delay = Math.min(10000, 1000 * 2 ** link.attempt);
  link.attempt++;
  clearTimeout(link.timer);
  link.timer = setTimeout(() => tryReconnect(link), delay);
}

async function tryReconnect(link) {
  const live = activeConnections.get(link.uid) === link || drainingLinks.has(link.uid);
  if (!live || link.failed) return;
  const url = linkUrl({ sessionId: link.sessionId, channelId: link.channelId, cfg: link.cfg,
                        reeksId: link.reeksId }) + "&resume=1";
  let ws, cfgMsg;
  try {
    ws = new WebSocket(url);
    cfgMsg = await waitForConfig(ws, link.channelId);
  } catch (e) {
    if (e.code === 4404) { markLinkFailed(link); return; }
    try { ws && ws.close(); } catch (_) {}
    updateConnectionBanner();
    scheduleReconnect(link);
    return;
  }
  link.ws = ws;
  link.reconnecting = false;
  attachLinkHandlers(link);
  const volgend = Number(cfgMsg.volgend_nr || 0);
  const resent = resendFrom(link, volgend);
  klokSync(link);
  const outageS = Math.round((Date.now() - link.closedAt) / 1000);
  link.attempt = 0;
  console.log("[RECONNECT]", link.channelId, "storing", outageS, "s, nagestuurd",
              (resent / SAMPLES_PER_SEC).toFixed(1), "s, server had tot opnamenummer", volgend);
  if (link.stopRequested) {
    // Tijdens de storing op Stop gedrukt: nu alsnog afronden.
    try { ws.send(new Blob([], { type: "audio/webm" })); } catch (_) {}
    link.stopDelivered = true;
    drainingLinks.delete(link.uid);
  }
  updateConnectionBanner({ restoredS: resent / SAMPLES_PER_SEC, outageS });
}

function markLinkFailed(link) {
  link.failed = true;
  link.reconnecting = false;
  clearTimeout(link.timer);
  drainingLinks.delete(link.uid);
  updateConnectionBanner();
}

function anyLinkBuffering() {
  const all = [...activeConnections.values(), ...drainingLinks.values()];
  return all.some(l => l && l.wachtrij && l.onverstuurd > 0);
}

// --- Melding bovenaan het scherm ---
let connectionBannerTimer = null;
let connectionBannerHideTimer = null;

function ensureConnectionBanner() {
  let el = document.getElementById("connectionBanner");
  if (!el) {
    el = document.createElement("div");
    el.id = "connectionBanner";
    el.setAttribute("role", "alert");
    el.style.cssText = "position:fixed;top:0;left:0;right:0;z-index:9999;padding:12px 16px;" +
      "font-weight:600;font-size:15px;text-align:center;display:none;box-shadow:0 2px 6px rgba(0,0,0,.25)";
    document.body.appendChild(el);
  }
  return el;
}

function updateConnectionBanner(restored) {
  const el = ensureConnectionBanner();
  updateConnectionStatus();
  const links = [...activeConnections.values(), ...drainingLinks.values()].filter(l => l && l.wachtrij);
  const failed = links.filter(l => l.failed);
  const down = links.filter(l => l.reconnecting);
  const droppedS = links.reduce((s, l) => s + (l.verlorenSamples || 0), 0) / SAMPLES_PER_SEC;
  const lossNote = droppedS >= 0.5
    ? ` LET OP: ${droppedS.toFixed(0)} s audio kon niet worden bewaard en ontbreekt in de opname.` : "";
  clearTimeout(connectionBannerHideTimer);

  if (failed.length) {
    el.style.background = "#b00020"; el.style.color = "#fff";
    el.textContent = "De verbinding is hersteld, maar de server kon deze sessie niet meer hervatten " +
      "(langer dan 5 minuten onderbroken). Stop de opname; de audio tot de onderbreking is bewaard." + lossNote;
    el.style.display = "block";
  } else if (down.length) {
    const since = Math.min(...down.map(l => l.closedAt));
    const secs = Math.round((Date.now() - since) / 1000);
    const bufS = Math.max(...down.map(l => l.onverstuurd / SAMPLES_PER_SEC));
    el.style.background = "#b00020"; el.style.color = "#fff";
    el.textContent = `Verbinding met de server verbroken (${secs} s). De audio wordt lokaal bewaard ` +
      `(${bufS.toFixed(0)} s) en de verbinding wordt hersteld… Duurt dit langer, pauzeer dan het gehoor. ` +
      `Sluit of ververs deze pagina niet.` + lossNote;
    el.style.display = "block";
    if (!connectionBannerTimer) connectionBannerTimer = setInterval(() => updateConnectionBanner(), 1000);
    return;
  } else if (restored) {
    el.style.background = "#1b5e20"; el.style.color = "#fff";
    el.textContent = `Verbinding hersteld na ${restored.outageS} s — ${restored.restoredS.toFixed(0)} s audio nagestuurd, ` +
      `er ontbreekt niets.` + lossNote;
    el.style.display = "block";
    connectionBannerHideTimer = setTimeout(() => { el.style.display = "none"; }, lossNote ? 30000 : 8000);
  } else {
    el.style.display = "none";
  }
  if (connectionBannerTimer) { clearInterval(connectionBannerTimer); connectionBannerTimer = null; }
}

window.addEventListener("beforeunload", (e) => {
  if (isRecording || anyLinkBuffering() || drainingLinks.size > 0) {
    e.preventDefault();
    e.returnValue = "";
  }
});

function handleChannelClose(uid, channelId) {
  cleanupChannelConnection(uid);
  if (isRecording) {
    setAsrStatus(`Kanaal ${channelId} verbroken`);
  }
}

// === Opname start / stop ===

async function startRecording(opts = {}) {
  if (isRecording) return;
  if (channelConfigs.length === 0) {
    alert("Configureer eerst minstens één kanaal via het tabblad Configuratie.");
    return;
  }

  // Restant van een vorige Stop (spinner/pending-set) mag een nieuwe opname niet
  // beïnvloeden.
  if (finalTailTimeoutId) { clearTimeout(finalTailTimeoutId); finalTailTimeoutId = null; }
  pendingFinalTailChannels.clear();
  hideFinalizingSpinner();

  // [DIAG] "verdwenen helft opname"-onderzoek (2026-07-19): als hier nog
  // achtergebleven verbindingen van een vorige sessie openstaan, betekent dat een
  // nieuwe sessie start bovenop een oude i.p.v. schoon te beginnen -- precies het
  // patroon dat het serverlog liet zien (twee sessie-ids, oude nooit netjes
  // afgesloten). Dit legt vast OF dat hier ook gebeurt, en met welke oude sessionId.
  if (activeConnections.size > 0) {
    console.log(
      "[DIAG][START_RECORDING] nieuwe sessie start met nog", activeConnections.size,
      "openstaande verbinding(en) van vorige sessie", currentSessionId
    );
  }

  isPlaybackMode = false;
  hidePlaybackChannelFilter();
  hidePlaybackTimeline();
  hideLiveClipPlayer();
  updateRefreshPlaybackButtonUI();
  const resumeChannels = new Set(opts.resumeChannels || []);
  currentSessionId = opts.resumeSessionId || crypto.randomUUID();
  console.log("[DIAG][START_RECORDING]", opts.resumeSessionId ? "hervat sessie" : "nieuwe sessie", currentSessionId);

  // Reset transcript state voor alle kanalen
  channelLines.clear();
  channelLineById.clear();
  channelSentenceMap.clear();
  channelPendingUpd.clear();

  if (liveTranscriptDiv) liveTranscriptDiv.innerHTML = "Verbinding maken…";

  const errors = [];
  await Promise.all(channelConfigs.map(async cfg => {
    try {
      // Bij "Doorgaan met deze sessie": kanalen die al in de sessie zitten hervatten
      // (verder in hun bestaande WAV); een eventueel nieuw kanaal begint gewoon.
      await startChannelConnection(cfg, currentSessionId,
                                   { resume: resumeChannels.has(getChannelId(cfg)) });
    } catch (e) {
      errors.push(e.message);
      console.error("Kanaal mislukt:", cfg.roleId, e);
    }
  }));

  if (activeConnections.size === 0) {
    alert("Geen enkel kanaal kon verbinden:\n" + errors.join("\n"));
    setConnectionStatus(0, channelConfigs.length);
    return;
  }

  if (errors.length > 0) {
    setAsrStatus(`${errors.length} kanaal/kanalen niet verbonden`);
  }

  isRecording = true;
  startKlok();
  updateLiveVsPlaybackUI();
  startTimer();
  startChannelMeterLoop();
  setAsrStatus("Live transcriptie actief");
}

async function stopRecording() {
  if (!isRecording) return;
  isRecording = false;
  isPaused = false;
  stopKlok();

  resetTimer();
  updateLiveVsPlaybackUI();
  stopChannelMeterLoop();
  setAsrStatus("Opname gestopt. Server rondt af…");

  pendingFinalTailChannels = new Set(
    Array.from(activeConnections.values()).map(conn => conn.channelId)
  );
  if (pendingFinalTailChannels.size > 0) {
    showFinalizingSpinner();
    if (finalTailTimeoutId) clearTimeout(finalTailTimeoutId);
    // Fallback: als er (bv. omdat er niets meer te flushen viel) nooit een
    // is_final-segment_update binnenkomt, moet de spinner niet blijven hangen.
    finalTailTimeoutId = setTimeout(() => {
      finalTailTimeoutId = null;
      pendingFinalTailChannels.clear();
      if (awaitingFinalTranscript) return;
      hideFinalizingSpinner();
      setAsrStatus("Klaar");
    }, 12000);
  }

  for (const [uid, conn] of activeConnections.entries()) {
    conn.stopRequested = true;
    if (conn.wachtrij) sendText(conn, { type: "kanaal_stop", reden: "stop", perf_ms: performance.now(), pagina_id: PAGINA_ID });
    if (conn.reconnecting && conn.wachtrij) {
      // Stop tijdens een storing: microfoon stoppen, maar de link houden zodat de
      // gebufferde audio na herstel alsnog verstuurd wordt, gevolgd door het einde-signaal
      // (zie tryReconnect). Zonder herstel binnen 5 min sluit de server de sessie zelf af.
      drainingLinks.set(uid, conn);
      cleanupChannelConnection(uid);
      continue;
    }
    if (conn.ws?.readyState === WebSocket.OPEN) {
      try {
        const emptyBlob = new Blob([], { type: "audio/webm" });
        conn.ws.send(emptyBlob);
        conn.stopDelivered = true;
      } catch (e) {}
    }
    cleanupChannelConnection(uid);
  }
  if (drainingLinks.size > 0) {
    setAsrStatus("Opname gestopt — nog niet verstuurde audio wordt verzonden zodra de verbinding terug is.");
    updateConnectionBanner();
  }

  setConnectionStatus(0, channelConfigs.length);
  resetSessionRefs();

  // Server maakt nu het definitieve transcript (automatisch Ververs); wacht en toon het.
  if (currentSessionId) waitForFinalTranscript(currentSessionId);
}

async function confirmAndStop() {
  if (!isRecording) return;
  const ok = confirm(
    "Weet je zeker dat je de opname wilt beëindigen?\n\n" +
    "Dit sluit de sessie definitief af en kan niet ongedaan worden gemaakt. " +
    "Gebruik Pauze als je later wilt doorgaan."
  );
  if (!ok) return;
  await stopRecording();
}

// === Pauze / hervatten ===
// Pauze stopt de daadwerkelijke microfooncapture (audioContext.suspend()) -- er wordt
// dan helemaal niets meer opgenomen, niet alleen "niet naar ASR gestuurd". De WebSocket-
// verbinding en de sessie op de server blijven gewoon leven; bij hervatten gaat dezelfde
// sessie/WAV/transcript gewoon door, er wordt geen nieuwe sessie gestart.

async function pauseAllConnections() {
  for (const [, conn] of activeConnections.entries()) {
    try {
      // Audio weggooien op de bron (worklet), AudioContext blijft gewoon draaien --
      // suspend()/resume() bleek onbetrouwbaar bij hervatten, zie pcm_worklet.js.
      if (conn.workletNode) {
        conn.workletNode.port.postMessage({ appPaused: true });
      }
      if (conn.mediaRecorder && conn.mediaRecorder.state === "recording") {
        conn.mediaRecorder.pause();
      }
      // Pauze als gebeurtenis in de tijdlijn (in de WAV komt niets: ook geen stilte).
      if (conn.wachtrij) sendText(conn, { type: "pauze", fase: "start", perf_ms: performance.now(), pagina_id: PAGINA_ID });
      // Vraag de server om het huidige live-segment/batch-venster netjes af te
      // sluiten (zoals Stop dat doet), zonder de sessie/WAV te beëindigen.
      if (conn.ws?.readyState === WebSocket.OPEN && serverUseAudioWorklet) {
        conn.ws.send(new Uint8Array([2]).buffer); // vlag=2: pauze-flush, geen payload
      }
    } catch (e) { console.warn("Pauzeren mislukt voor kanaal:", conn.channelId, e); }
  }
}

async function resumeAllConnections() {
  for (const [, conn] of activeConnections.entries()) {
    try {
      if (conn.wachtrij) sendText(conn, { type: "pauze", fase: "eind", perf_ms: performance.now(), pagina_id: PAGINA_ID });
      if (conn.workletNode) {
        conn.workletNode.port.postMessage({ appPaused: false });
      }
      if (conn.mediaRecorder && conn.mediaRecorder.state === "paused") {
        conn.mediaRecorder.resume();
      }
    } catch (e) { console.warn("Hervatten mislukt voor kanaal:", conn.channelId, e); }
  }
}

async function pauseRecording() {
  if (!isRecording || isPaused) return;
  isPaused = true;
  await pauseAllConnections();
  updateRecordButtonUI();
  updateHint();
  setAsrStatus("Gepauzeerd");
}

async function resumeRecording() {
  if (!isRecording || !isPaused) return;
  isPaused = false;
  // Als "Ververs Transcriptie" tijdens deze pauze de weergave in playback-mode
  // zette (een statische snapshot, zie loadSessionTranscript()), moet Hervatten
  // altijd terug naar de live-weergave -- anders blijft renderAllChannels() nieuwe
  // front_data stilzwijgend overslaan (isPlaybackMode-check) en lijkt de opname
  // "vast" te zitten na hervatten.
  isPlaybackMode = false;
  hidePlaybackChannelFilter();
  hidePlaybackTimeline();
  hideLiveClipPlayer();
  updateRefreshPlaybackButtonUI();
  await resumeAllConnections();
  updateLiveVsPlaybackUI();
  setAsrStatus("Live transcriptie actief");
}

function togglePause() {
  if (!isRecording) return;
  if (isPaused) resumeRecording(); else pauseRecording();
}

// === Ververs Transcriptie ===
// Vervangt het transcript van de huidige sessie volledig door een verse batch-
// herbouw vanaf de tot-nu-toe opgenomen WAV, los van de incrementele live-decoder-
// boekhouding (zie POST /sessions/{id}/refresh_transcript). Klikbaar vanuit twee
// plekken -- de Bediening-knop (tijdens Pauze) en de knop boven het transcript
// (bij het bekijken van een gestopte/eerdere sessie) -- met identiek gedrag: is de
// sessie nog live (activeConnections niet leeg), stuur eerst een flush-signaal
// zodat de WAV op schijf actueel is; is de sessie al gestopt, dan is dat een no-op
// (activeConnections is dan al leeg) en is de WAV toch al gesloten/compleet.
// Flush (alleen als de sessie nog live is) + Ververs + het nieuwe transcript laden.
// -> true als het gelukt is; bij een fout heeft de gebruiker al een melding gezien.
async function verversNu() {
  if (activeConnections.size > 0) {
    for (const [, conn] of activeConnections.entries()) {
      if (conn.ws?.readyState === WebSocket.OPEN && serverUseAudioWorklet) {
        try { conn.ws.send(new Uint8Array([3]).buffer); } catch (e) {}
      }
    }
    // Geen echte ack-ronde (zie audio_processor.py flag=3) -- een korte vaste
    // wachttijd is voldoende, want _flush_wav() zelf is vrijwel instant.
    await new Promise(r => setTimeout(r, 500));
  }

  const resp = await fetch(`/sessions/${encodeURIComponent(currentSessionId)}/refresh_transcript`, {
    method: "POST",
  });
  if (resp.status === 409) {
    // Er loopt al een Ververs (bv. de automatische na Stop): daarop wachten.
    await waitForFinalTranscript(currentSessionId);
    return false;
  }
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}));
    alert("Verversen mislukt: " + (err.error || resp.statusText));
    setAsrStatus(isPaused ? "Gepauzeerd" : "Live transcriptie actief");
    return false;
  }
  await loadSessionTranscript(currentSessionId);
  return true;
}

async function refreshTranscript() {
  if (!currentSessionId) return;
  const ok = confirm(
    "Dit vervangt het huidige transcript door een verse batchtranscriptie van de " +
    "opname tot nu toe. Dit kan enkele minuten duren bij een lange opname.\n\n" +
    "Doorgaan?"
  );
  if (!ok) return;

  const wasBusy = refreshButton?.disabled || refreshPlaybackButton?.disabled;
  if (wasBusy) return;
  if (refreshButton) refreshButton.disabled = true;
  if (refreshPlaybackButton) refreshPlaybackButton.disabled = true;
  setAsrStatus("Transcript wordt ververst… dit kan even duren.");

  try {
    if (await verversNu()) setAsrStatus("Transcript ververst.");
  } catch (e) {
    alert("Verversen mislukt: " + e.message);
    setAsrStatus(isPaused ? "Gepauzeerd" : "Live transcriptie actief");
  } finally {
    if (refreshButton) refreshButton.disabled = false;
    if (refreshPlaybackButton) refreshPlaybackButton.disabled = false;
  }
}

// === Per-kanaal berichtverwerking ===

function handleChannelMessage(data, channelId) {
  if (data.type === "segment_update") {
    handleSegmentUpdate(data, channelId);
  } else if (data.type === "front_data" || data.lines) {
    handleFrontData(data, channelId);
  }
}

function ensureChannelMaps(channelId) {
  if (!channelLines.has(channelId))       channelLines.set(channelId, []);
  if (!channelLineById.has(channelId))    channelLineById.set(channelId, new Map());
  if (!channelSentenceMap.has(channelId)) channelSentenceMap.set(channelId, new Map());
  if (!channelPendingUpd.has(channelId))  channelPendingUpd.set(channelId, new Map());
}

function handleFrontData(data, channelId) {
  const { lines = [], buffer_transcription = "", buffer_translation = "", status = "active_transcription" } = data;

  // [DIAG] client-side "spooklijn"-onderzoek (2026-07-19): server-log bewijst dat de
  // server herhaaldelijk een correcte, ingetrokken-hallucinatie-vrije snapshot stuurt --
  // dit logt wat de client daadwerkelijk ONTVANGT en toepast, om te zien of/waar het
  // daarna alsnog misgaat (bv. isPlaybackMode die renderAllChannels() overslaat, of een
  // segment_update die een regel terugzet nadat front_data hem al had laten vallen).
  console.log("[DIAG][FRONTDATA_RECV]", channelId, "n_lines=" + lines.length,
    "ids=" + JSON.stringify(lines.map(l => l && l.id)), "isPlaybackMode=" + isPlaybackMode);

  ensureChannelMaps(channelId);
  channelLines.set(channelId, lines);

  const lbid = new Map();
  for (const l of lines) { if (l?.id) lbid.set(l.id, l); }
  channelLineById.set(channelId, lbid);

  // Verwerk uitgestelde segment_updates
  const pending = channelPendingUpd.get(channelId);
  for (const [pid, upd] of pending.entries()) {
    const l = lbid.get(pid);
    if (!l) continue;
    applySegmentStatusFields(l, upd);
    if (upd.text_final  !== undefined) l.text = upd.text_final;
    if (upd.state       !== undefined) l.state = upd.state;
    pending.delete(pid);
  }

  lastBufferTranscription = buffer_transcription;
  lastBufferTranslation   = buffer_translation;
  lastStatus              = status;

  renderAllChannels();
}

// Verwerkingsstap en technische kwaliteit van een segment (zie whisperlivekit/segment_status.py).
// De ruwe batchtekst (text_batch) gebruikt het scherm nooit: alleen text_final.
function applySegmentStatusFields(line, data) {
  if (data.verwerking !== undefined) line.verwerking = data.verwerking;
  if (data.kwaliteit  !== undefined) line.kwaliteit  = data.kwaliteit;
  return line;
}

function handleSegmentUpdate(data, channelId) {
  if (data.is_final) resolveFinalTailChannel(channelId);

  const id = data.id;
  if (!id) return;

  // [DIAG] zie [DIAG][FRONTDATA_RECV] hierboven -- dit is het ANDERE pad dat een regel
  // kan toevoegen/bijwerken buiten een volledige front_data-snapshot om. Van belang: of
  // dit pad na een correctie alsnog een reeds-ingetrokken regel terugzet.
  console.log("[DIAG][SEGMENT_UPDATE]", channelId, "id=" + id,
    "text_final=" + JSON.stringify(data.text_final),
    "state=" + data.state, "isPlaybackMode=" + isPlaybackMode);

  ensureChannelMaps(channelId);
  const lbid    = channelLineById.get(channelId);
  const sentMap = channelSentenceMap.get(channelId);
  const lines   = channelLines.get(channelId);

  let line = lbid.get(id);

  if (!line) {
    if (data.text_final) {
      const sentMatch = id.match(/^(.+)_s(\d+)$/);
      if (sentMatch) {
        const parentId = sentMatch[1];
        if (!sentMap.has(parentId)) {
          sentMap.set(parentId, []);
          if (!lbid.has(parentId)) {
            const parent = { id: parentId, text: "", state: "FINAL", start_ms: data.start_ms || 0, end_ms: data.end_ms || 0, speaker: -1, channelId };
            lines.push(parent);
            lbid.set(parentId, parent);
          }
        }
        sentMap.get(parentId).push(applySegmentStatusFields({ id, text: data.text_final || "", state: data.state || "FINAL", start_ms: data.start_ms || 0, end_ms: data.end_ms || 0, speaker: -1, channelId }, data));
      } else {
        const newLine = applySegmentStatusFields({ id, text: data.text_final || "", state: data.state || "FINAL", start_ms: data.start_ms || 0, end_ms: data.end_ms || 0, speaker: -1, channelId }, data);
        lines.push(newLine);
        lbid.set(id, newLine);
      }
      renderAllChannels();
    } else {
      channelPendingUpd.get(channelId).set(id, data);
    }
    return;
  }

  applySegmentStatusFields(line, data);
  if (data.text_final  !== undefined) line.text = data.text_final;
  if (data.state       !== undefined) {
    if (data.start_ms != null) line.start_ms = data.start_ms;
    if (data.end_ms   != null) line.end_ms   = data.end_ms;
    line.state = data.state;
  }

  renderAllChannels();
}

// === Gecombineerde transcript render ===

function getAllRenderLines() {
  const all = [];
  for (const [channelId, lines] of channelLines.entries()) {
    const sentMap = channelSentenceMap.get(channelId) || new Map();
    const expanded = lines.map(l => {
      const sents = sentMap.get(l.id);
      return sents ? sents : [l];
    }).flat();
    for (const l of expanded) all.push({ ...l, channelId });
  }
  return all;
}

function renderAllChannels() {
  if (isPlaybackMode) {
    console.log("[DIAG][RENDER_SKIPPED] isPlaybackMode=true, render overgeslagen");
    return;
  }
  renderTranscript(getAllRenderLines(), lastBufferTranscription, lastBufferTranslation, lastStatus);
}

// === Transcript render (zowel live als terugluister) ===

function escapeHtml(s) {
  return String(s || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function getStartMs(item) {
  if (Number.isFinite(item?.start_ms)) return item.start_ms;
  if (Number.isFinite(item?.start))    return Math.round(item.start * 1000);
  return Number.MAX_SAFE_INTEGER;
}

function formatMs(ms) {
  const totalSec = Math.floor(ms / 1000);
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  return h > 0
    ? `${String(h).padStart(2,"0")}:${String(m).padStart(2,"0")}:${String(s).padStart(2,"0")}`
    : `${String(m).padStart(2,"0")}:${String(s).padStart(2,"0")}`;
}

function renderTranscript(lines, bufferTranscription, bufferTranslation, status) {
  if (!liveTranscriptDiv) return;

  // Dossierweergave (vaste kolommen, gedempte iconen, ...) geldt nu voor
  // zowel live als terugluisteren -- was eerst uitsluitend playback-only
  // (scope van de vorige ronde), maar gaf daardoor twee verschillende
  // presentaties op hetzelfde scherm. Alle bijbehorende CSS staat nog steeds
  // onder .doc-view; deze klasse blijft dus altijd aan i.p.v. voorwaardelijk.
  // Het LIVE/FINAL-onderscheid (kleur/gewicht) komt nog steeds volledig uit
  // .seg-live/.seg-final, ongewijzigd -- .doc-view regelt alleen
  // de kolomindeling eromheen, niet welke staat een regel heeft.
  liveTranscriptDiv.classList.add("doc-view");

  const scrollParent = liveTranscriptDiv;
  const isAtBottom = scrollParent.scrollHeight - scrollParent.scrollTop - scrollParent.clientHeight < 80;

  if (status === "no_audio_detected") {
    liveTranscriptDiv.innerHTML = "<em>Geen audio gedetecteerd. Probeer dichter bij de microfoon.</em>";
    return;
  }

  const safeLines = (lines || []).filter(item => {
    const sp = item?.speaker ?? item?.speaker_id ?? item?.spk;
    return sp !== -2;
  });

  safeLines.sort((a, b) => getStartMs(a) - getStartMs(b));

  const htmlParts = [];

  for (const item of safeLines) {
    // Correctielaag: een toegepaste correctie vervangt de getoonde tekst (de machinetekst
    // blijft in de data en in de geschiedenis). Alleen bij terugluisteren.
    // Machinetekst = text_final (bij live: de voorlopige tekst); nooit text_batch.
    const machineTxt = (item?.text || item?.text_live || "").trim();
    const applied = isPlaybackMode && item?.correction?.status === "toegepast" ? item.correction : null;
    const isNoSpeech = applied?.kind === "geen_spraak";
    // Automatische contextcorrectie (alleen bij terugluisteren, geen menselijke beslissing): de aangepaste
    // tekst, zonder icoon of label; herkend + aangepast staan in het detailvenster.
    const autoTxt = isPlaybackMode && !applied ? (item?.status?.context_auto?.tekst || "").trim() : "";
    const rawTxt = isNoSpeech ? `[geen spraak${applied.reason ? `: ${applied.reason}` : ""}]`
      : (applied && item.text_corrected) ? item.text_corrected.trim() : autoTxt || machineTxt;
    if (!rawTxt) continue;

    const sp = item?.speaker ?? item?.speaker_id ?? item?.spk;
    const st = (item?.state || "FINAL").toUpperCase();

    // Alleen het LIVE/FINAL-onderscheid (voorlopig vs. afgerond) is zichtbaar in de stijl.
    let cls = "seg" + (st === "LIVE" ? " seg-live" : " seg-final");
    const prefix = (sp === undefined || sp === null || sp === "" || sp === -1)
      ? "" : `[${escapeHtml(sp)}] `;

    const idAttr    = item?.id ? ` data-id="${escapeHtml(item.id)}"` : "";
    const startMs   = getStartMs(item);
    const endMs     = Number.isFinite(item?.end_ms) ? item.end_ms : Number.isFinite(item?.end) ? Math.round(item.end * 1000) : 0;

    // channelId: uit line zelf (multi-channel live) of uit playback context
    const channelId = item.channelId || playbackChannelId || "default";
    const sessionId = currentSessionId || "";

    const kAttr = Number.isFinite(item?.k_start_ms)
      ? ` data-k-start-ms="${item.k_start_ms}" data-k-end-ms="${item.k_end_ms}"` : "";
    const audioAttr = startMs >= 0
      ? ` data-start-ms="${startMs}" data-end-ms="${endMs}"${kAttr} data-session="${escapeHtml(sessionId)}" data-channel="${escapeHtml(channelId)}"`
      : "";

    const onzTitel = Number.isFinite(item?.tijd_onzekerheid_ms)
      ? ` title="Tijd ±${Math.round(item.tijd_onzekerheid_ms)} ms"` : "";
    const timeLabel = item?.tijd_onbekend
      ? `<span class="seg-time seg-time-onbekend" title="Dit stuk opname heeft geen bekende plek in de tijd; het staat na het vorige stuk van deze spreker">[tijd onbekend]</span> `
      : (startMs > 0 || item?.start_ms === 0)
        ? `<span class="seg-time"${onzTitel}>[${item?.tijd_ca ? "ca. " : ""}${formatMs(startMs)}]</span> ` : "";

    const roleId    = channelIdToRoleId(channelId);
    const roleColor = getRoleColor(roleId);
    // .seg-role-dot is alleen zichtbaar onder .doc-view (terugluisteren) --
    // in het live-scherm blijft de bestaande gekleurde .seg-role-tekst
    // ongewijzigd, zie style.css.
    const roleDot   = `<span class="seg-role-dot" style="background:${roleColor}"></span>`;
    const roleLabel = `<span class="seg-role" style="color:${roleColor}">${roleDot}${escapeHtml(getRoleLabel(roleId))}</span> `;

    // Status van dit segment (server: segment_status.py; alleen bij terugluisteren).
    // Een open aandachtspunt krijgt een dunne lijn in de marge; een vinkje komt ALLEEN na een
    // menselijke handeling (akkoord of correctie) -- nooit van de automatische controle.
    const status = isPlaybackMode ? (item?.status || null) : null;
    if (status?.aandachtspunt) cls += " seg-aandacht";
    if (isNoSpeech) cls += " seg-no-speech";
    const humanCheck = status?.vinkje
      ? `<span class="seg-human-check" title="${escapeHtml(status.beoordeling === "akkoord" ? "Beluisterd en akkoord" : "Gecorrigeerd")}${status.beoordeeld_door ? " door " + escapeHtml(status.beoordeeld_door) : ""}"><svg class="icon"><use href="#icon-check"></use></svg></span>` : "";

    // Actie-iconen: alleen bij aanwijzen of toetsenbordfocus zichtbaar, op een vaste plek
    // rechts (geen verschuiving van tekst of regelhoogte). Vertalen kan bij elke daarvoor in
    // aanmerking komende definitieve regel, los van de automatische controle; de
    // kanaalrestrictie (medewerker/advocaat zijn per ontwerp Nederlands) blijft.
    // data-raw-text = de tekst zoals hij nu geldt (met correctie), nooit de ruwe batchtekst.
    const translateIcon = isTranslatable(item, roleId, isNoSpeech)
      ? `<button type="button" class="seg-act seg-translate" title="Vertaal naar het Nederlands" aria-label="Vertaal naar het Nederlands" data-raw-text="${escapeHtml(rawTxt)}"><svg class="icon"><use href="#icon-globe"></use></svg></button>`
      : "";
    const editIcon = (isPlaybackMode && canCorrect() && item?.id && !String(item.id).startsWith("gap_"))
      ? `<button type="button" class="seg-act seg-edit" title="Corrigeren (op basis van de audio)" aria-label="Corrigeren"><svg class="icon"><use href="#icon-pencil"></use></svg></button>` : "";

    const textSpan    = `<span class="seg-text">${prefix}${escapeHtml(rawTxt)}</span>`;
    const actionsSpan = `<span class="seg-actions">${translateIcon}${editIcon}${humanCheck}</span>`;
    const tabAttr = isPlaybackMode ? ` tabindex="0"` : "";

    htmlParts.push(`<div class="${cls} seg-clickable"${idAttr}${audioAttr}${tabAttr}>${timeLabel}${roleLabel}${textSpan}${actionsSpan}</div>`);
  }

  // "Spreekt…": er is nog tekst die alleen live verwerkt is (nog geen batch).
  const hasLiveContent = (lines || []).some(item => (item?.text || item?.text_live) && item?.speaker !== -2
    && (item?.state === "LIVE" || String(item?.verwerking?.stap || "").startsWith("live")));
  if (!isPlaybackMode && (hasLiveContent || (bufferTranscription && bufferTranscription.trim()))) {
    htmlParts.push(`<div class="live-indicator"><span class="live-dot"></span> Spreekt…</div>`);
  }

  liveTranscriptDiv.innerHTML = htmlParts.join("") || "Nog geen tekst ontvangen";
  restoreSegmentDetail();

  if (isAtBottom) scrollParent.scrollTop = scrollParent.scrollHeight;

  // Alleen overschrijven tijdens een actieve, niet-gepauzeerde opname -- anders vecht
  // dit met de "Gepauzeerd"/waakhond-status bij elk binnenkomend serverbericht.
  if (isRecording && !isPaused) {
    setAsrStatus("Live transcriptie actief");
  }
}

// === Startpagina ===
// Georganiseerd rondom zaken/gesprekken, niet rondom bestanden: één lijst
// waarin elke sessie precies één keer voorkomt (i.p.v. drie parallelle
// kolommen met dezelfde sessies), gefilterd via knoppen + een zoekveld.
// Zaaknummer is de primaire identiteit van een rij, niet de technische
// sessie-id. Vervangt ook de vorige sessie-browser-modal.

let landingSessionsCache = [];
let landingActiveFilter = "all";
let landingSortMode = "newest";
let landingPageIndex = 0;
let landingCurrentView = "overview"; // "overview" | "sessions"
const SESSIONS_PER_PAGE = 15;
const OVERVIEW_RECENT_COUNT = 5;

// Bewust geen naam in de begroeting ("Goedemorgen, {naam}") -- er is nog
// geen echt account-systeem (zie CLAUDE.md/de login-discussie), dus een
// naam tonen zou een niet-bestaande login voorwenden. Het tijdstip komt
// gewoon van de systeemklok, geen gebruikersgegeven.
function landingGreetingText() {
  const hour = new Date().getHours();
  if (hour < 12) return "Goedemorgen";
  if (hour < 18) return "Goedemiddag";
  return "Goedenavond";
}

async function loadLandingData() {
  const greetingEl = document.getElementById("landingGreeting");
  if (greetingEl) greetingEl.textContent = landingGreetingText();
  try {
    const resp = await fetch("/sessions/list");
    const data = await resp.json();
    landingSessionsCache = data.sessions || [];
  } catch (e) {
    landingSessionsCache = [];
  }
  landingPageIndex = 0;
  renderLandingStats();
  renderLandingAttention();
  renderOverviewRecent();
  renderLandingList();
}

// Klikbare navigatie tussen Werkoverzicht en Sessies -- beide leunen op
// dezelfde landingSessionsCache/renderfuncties, dus geen nieuwe fetch nodig
// om te wisselen.
function setLandingView(view) {
  landingCurrentView = view;
  document.getElementById("overviewView")?.classList.toggle("hidden", view !== "overview");
  document.getElementById("sessionsView")?.classList.toggle("hidden", view !== "sessions");
  document.querySelectorAll(".app-nav-item[data-view]").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.view === view);
  });
}

// Een héél korte opname (test/per ongeluk gestarte sessie) telt niet mee als
// "moet nog een gehoorverslag krijgen" -- anders ontstaat een permanente
// lijst met schijnproblemen zodra er testfragmenten tussen de echte sessies
// staan. Er is geen "dit was een afgerond gehoor"-vlag, dus duur is de enige
// eerlijke, al beschikbare proxy hiervoor. Onbekende duur (oudere sessies
// zonder wav-header-uitlezing) telt voorzichtigheidshalve WEL mee.
const REPORT_MIN_DURATION_MS = 2 * 60 * 1000;
function isReportWorthy(s) {
  return s.has_transcript && !s.gehoorverslag_generated_at
    && (!Number.isFinite(s.duration_ms) || s.duration_ms >= REPORT_MIN_DURATION_MS);
}

// Bescheiden oriëntatie, geen dashboard -- platte tekst, geen grote
// getal-kaarten.
function renderLandingStats() {
  const statsEl = document.getElementById("landingStats");
  if (!statsEl) return;
  const total = landingSessionsCache.length;
  if (!total) { statsEl.innerHTML = ""; return; }
  const needsReport = landingSessionsCache.filter(isReportWorthy).length;
  const noTranscript = landingSessionsCache.filter(s => !s.has_transcript).length;
  const parts = [`<span><strong>${total}</strong> sessies</span>`, `<span><strong>${needsReport}</strong> zonder verslag</span>`];
  // "Zonder transcriptie" i.p.v. "wordt verwerkt" -- we weten uit deze data
  // niet of er nu daadwerkelijk een achtergrondtaak loopt, alleen dat er
  // (nog) geen transcript-bestand is. "Wordt verwerkt" suggereert actieve
  // voortgang die er misschien allang niet meer is (bv. oude testdata).
  if (noTranscript) parts.push(`<span><strong>${noTranscript}</strong> zonder transcriptie</span>`);
  statsEl.innerHTML = parts.join("");
}

// Zijkolom "Aandacht nodig": alleen categorieën die daadwerkelijk actie
// vragen -- geen "niet aan zaak gekoppeld"-rij: een zaaknummer is bewust
// optioneel (zie Configuratie-tab), dus veel/alle sessies zonder zaaknummer
// is normaal, geen probleem om te melden. Elke rij is klikbaar en filtert
// de hoofdlijst (zelfde definitie als hier, zie matchesFilter in
// renderLandingList()).
function renderLandingAttention() {
  const el = document.getElementById("landingAttentionList");
  if (!el) return;

  const rows = [
    { count: landingSessionsCache.filter(s => !s.has_transcript).length, label: "sessies zonder transcriptie", filter: "no_transcript" },
    { count: landingSessionsCache.filter(isReportWorthy).length, label: "zonder gehoorverslag", filter: "needs_report" },
  ].filter(r => r.count > 0);

  if (rows.length === 0) {
    el.innerHTML = '<li class="landing-attention-empty">Niets dat aandacht vraagt.</li>';
    return;
  }
  el.innerHTML = rows.map(r =>
    `<li><button type="button" class="landing-attention-item" data-filter="${r.filter}"><strong>${r.count}</strong> ${escapeHtml(r.label)}</button></li>`
  ).join("");
  el.querySelectorAll(".landing-attention-item").forEach(btn => {
    btn.addEventListener("click", () => applyLandingFilter(btn.dataset.filter));
  });
}

// Gedeeld tussen de filterknoppen in de toolbar en de klikbare rijen in
// "Aandacht nodig" (die nu op Werkoverzicht staan) -- filteren betekent dus
// ook naar de Sessies-pagina navigeren, want daar leeft de gefilterde lijst.
function applyLandingFilter(filter) {
  landingActiveFilter = filter;
  landingPageIndex = 0;
  document.querySelectorAll(".landing-filter").forEach(b => b.classList.toggle("active", b.dataset.filter === filter));
  setLandingView("sessions");
  renderLandingList();
}

function sortLandingSessions(list) {
  const arr = [...list];
  if (landingSortMode === "oldest") {
    arr.sort((a, b) => (a.created_at || "").localeCompare(b.created_at || ""));
  } else if (landingSortMode === "case_ref") {
    arr.sort((a, b) => {
      if (!a.case_ref && !b.case_ref) return 0;
      if (!a.case_ref) return 1;
      if (!b.case_ref) return -1;
      return a.case_ref.localeCompare(b.case_ref);
    });
  } else {
    arr.sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""));
  }
  return arr;
}

// Werkoverzicht: enkele recente gesprekken, altijd nieuwste-eerst ongeacht de
// sorteerkeuze op de Sessies-pagina (onafhankelijke context) -- geen
// zoeken/filteren hier, dat hoort bij het volledige archief.
function renderOverviewRecent() {
  const el = document.getElementById("overviewRecentList");
  if (!el) return;
  const recent = [...landingSessionsCache]
    .sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""))
    .slice(0, OVERVIEW_RECENT_COUNT);
  el.innerHTML = "";
  if (recent.length === 0) {
    el.innerHTML = '<p class="sessions-loading">Nog geen sessies.</p>';
    return;
  }
  for (const s of recent) el.appendChild(createSessionItemEl(s));
}

// Sessies-pagina: het volledige, doorzoekbare/filterbare/sorteerbare archief
// met echte paginering (i.p.v. de vorige "alles tonen"-toggle -- dit IS nu
// het volledige-lijst-scherm, geen samenvatting meer).
function renderLandingList() {
  const listEl = document.getElementById("landingSessionsList");
  const paginationEl = document.getElementById("landingPagination");
  if (!listEl) return;

  const query = (landingSearchInput?.value || "").trim().toLowerCase();
  const matchesQuery = s => !query
    || s.session_id.toLowerCase().includes(query)
    || (s.case_ref || "").toLowerCase().includes(query);
  const matchesFilter = s => {
    if (landingActiveFilter === "no_transcript") return !s.has_transcript;
    if (landingActiveFilter === "needs_report") return isReportWorthy(s);
    if (landingActiveFilter === "has_report") return !!s.gehoorverslag_generated_at;
    return true;
  };

  const filtered = sortLandingSessions(landingSessionsCache.filter(s => matchesQuery(s) && matchesFilter(s)));
  const totalPages = Math.max(1, Math.ceil(filtered.length / SESSIONS_PER_PAGE));
  if (landingPageIndex >= totalPages) landingPageIndex = totalPages - 1;
  if (landingPageIndex < 0) landingPageIndex = 0;
  const start = landingPageIndex * SESSIONS_PER_PAGE;
  const visible = filtered.slice(start, start + SESSIONS_PER_PAGE);

  listEl.innerHTML = "";
  if (filtered.length === 0) {
    listEl.innerHTML = '<p class="sessions-loading">Geen sessies gevonden.</p>';
  } else {
    for (const s of visible) listEl.appendChild(createSessionItemEl(s));
  }

  if (paginationEl) {
    if (filtered.length <= SESSIONS_PER_PAGE) {
      paginationEl.innerHTML = "";
    } else {
      paginationEl.innerHTML = `
        <button type="button" id="landingPrevBtn"${landingPageIndex === 0 ? " disabled" : ""}>← Vorige</button>
        <span>Pagina ${landingPageIndex + 1} van ${totalPages}</span>
        <button type="button" id="landingNextBtn"${landingPageIndex >= totalPages - 1 ? " disabled" : ""}>Volgende →</button>`;
      document.getElementById("landingPrevBtn")?.addEventListener("click", () => { landingPageIndex--; renderLandingList(); });
      document.getElementById("landingNextBtn")?.addEventListener("click", () => { landingPageIndex++; renderLandingList(); });
    }
  }
}

// "employee"/"foreign_tr"/... zijn interne kanaal-id's -- getRoleLabel()/
// channelIdToRoleId() (al bestaand, ook gebruikt door de live transcriptie
// zelf) vertalen dat naar wat een gebruiker daar ook al ziet staan
// ("Medewerker", "Vreemdeling", ...), hier gededupliceerd.
function humanRoleLabels(channels) {
  const labels = (channels || []).map(ch => getRoleLabel(channelIdToRoleId(ch)));
  return [...new Set(labels)].join(", ");
}

const DUTCH_MONTHS = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"];

function parseCreatedAt(createdAt) {
  const m = createdAt && createdAt.match(/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})/);
  if (!m) return null;
  const month = DUTCH_MONTHS[parseInt(m[2], 10) - 1];
  if (!month) return null;
  return { day: parseInt(m[3], 10), month, year: m[1], hour: m[4], minute: m[5] };
}

// "22 augustus 2026, 07:18" -- volledige datum/tijd voor de detailregel.
function formatDutchDateTime(createdAt) {
  const p = parseCreatedAt(createdAt);
  return p ? `${p.day} ${p.month} ${p.year}, ${p.hour}:${p.minute}` : "onbekende datum";
}

// "22 augustus, 07:18" -- kortere variant + tijd (i.p.v. alleen de datum) voor
// de titel van een sessie zonder zaaknummer: de tijd is nodig om meerdere
// gesprekken op dezelfde dag uit elkaar te houden (zie createSessionItemEl()).
function formatDutchDateTimeShort(createdAt) {
  const p = parseCreatedAt(createdAt);
  return p ? `${p.day} ${p.month}, ${p.hour}:${p.minute}` : null;
}

function createSessionItemEl(s) {
  // Zaaknummer is het hoofdonderwerp van de rij als het er is. Zonder
  // zaaknummer is dat bewust GEEN waarschuwing -- een zaaknummer is
  // optioneel, dus dit is een normale, geen foutieve staat. "Gesprek ·
  // {datum, tijd}" i.p.v. steeds dezelfde generieke tekst (met tijd, anders
  // onderscheiden meerdere gesprekken op één dag zich niet); "Geen
  // zaaknummer" blijft alleen als bescheiden aanduiding staan, niet meer
  // naast de titel maar bij de overige sessiedetails.
  const hasCase = !!s.case_ref;
  // Ongeëscapete versie van dezelfde tekst, alleen voor de confirm()-dialoog
  // hieronder -- confirm() toont platte tekst, geëscapete entities (&amp; e.d.)
  // zouden daar letterlijk fout tonen.
  const plainLabel = hasCase
    ? `Zaak ${s.case_ref}`
    : `Gesprek · ${formatDutchDateTimeShort(s.created_at) || "onbekende datum"}`;
  const title = hasCase
    ? `Zaak ${escapeHtml(s.case_ref)}`
    : `Gesprek · ${escapeHtml(formatDutchDateTimeShort(s.created_at) || "onbekende datum")}`;
  const shortId = `${s.session_id.substring(0, 8)}…`;
  const duration = Number.isFinite(s.duration_ms) ? formatMs(s.duration_ms) : null;

  // Eén doorlopende, met "·" gescheiden regel i.p.v. losse blokjes die tegen
  // elkaar aan stonden. Datum/tijd alleen hier tonen als de titel die nog
  // niet al bevat (bij "Gesprek · {datum, tijd}" zou dat dubbelop zijn).
  const detailBits = hasCase ? [formatDutchDateTime(s.created_at)] : [];
  if (duration) detailBits.push(duration);
  const roles = humanRoleLabels(s.channels);
  if (roles) detailBits.push(roles);

  // Secundaire regel: technische sessie-id (klein/gedempt, alleen relevant
  // voor support/verwijzing) + eventueel "Geen zaaknummer".
  const metaBits = [`sessie ${shortId}`];
  if (!hasCase) metaBits.push("Geen zaaknummer");
  const metaLine = metaBits.map(escapeHtml).join(" · ");

  // Drie eerlijke statussen, geen 4e "klaar voor controle" -- daar is geen
  // echt bijgehouden gegeven voor (zie mark_gehoorverslag_generated() in
  // TriviasServer.py). De feitelijke tijdstempel wordt aan detailBits
  // toegevoegd (niet in de badge zelf) -- vandaar dat detailLine pas hierna
  // wordt opgebouwd.
  let badge;
  let rightSlot;
  const item = document.createElement("div");
  item.className = "session-item";
  if (!s.has_transcript) {
    // "Geen transcriptie" i.p.v. "wordt verwerkt" -- we weten hier niet of
    // er nu echt een achtergrondtaak loopt, alleen dat het bestand ontbreekt.
    badge = `<span class="session-item-badge session-item-badge-pending">Geen transcriptie</span>`;
    // Geen "Open"-aanduiding voor een kaart die niet te openen is -- i.p.v.
    // gewoon leeg, expliciet uitleggen waarom.
    rightSlot = `<span class="session-item-action-note">Nog niet te openen</span>`;
    item.classList.add("session-item-disabled");
  } else {
    rightSlot = `<span class="session-item-open">Open →</span>`;
    if (s.gehoorverslag_generated_at) {
      badge = `<span class="session-item-badge session-item-badge-done">Verslag gegenereerd</span>`;
      detailBits.push(`gegenereerd op ${new Date(s.gehoorverslag_generated_at).toLocaleString("nl-NL")}`);
    } else {
      badge = `<span class="session-item-badge session-item-badge-missing">Verslag nog niet gegenereerd</span>`;
    }
  }

  const detailLine = `<svg class="icon"><use href="#icon-calendar"></use></svg> ${detailBits.map(escapeHtml).join(" · ")}`;

  item.innerHTML = `
    <div class="session-item-main">
      <span class="session-item-title">${title}</span>
      <span class="session-item-actions">
        ${rightSlot}
        <button class="session-item-delete" type="button" title="Sessie verwijderen">
          <svg class="icon"><use href="#icon-trash"></use></svg>
        </button>
      </span>
    </div>
    <div class="session-item-detail">${detailLine}</div>
    <div class="session-item-meta-line">${metaLine}</div>
    ${badge}`;

  if (s.has_transcript) {
    item.addEventListener("click", () => {
      if (!confirmLeaveActiveRecording()) return;
      showWorkspace();
      loadSessionTranscript(s.session_id);
    });
  }

  // Los klikdoel van de kaart zelf (stopPropagation, anders opent dezelfde
  // klik ook nog de sessie via de listener hierboven) -- staat op ELKE kaart,
  // ook (juist) de niet-openbare "Nog niet te openen"-kaarten, want dat is
  // precies de rommel die hiermee opgeruimd moet kunnen worden.
  const deleteBtn = item.querySelector(".session-item-delete");
  if (deleteBtn) {
    deleteBtn.addEventListener("click", e => {
      e.stopPropagation();
      deleteSession(s.session_id, plainLabel);
    });
  }

  return item;
}

// Definitief, geen prullenbak -- gebruiker koos hier expliciet voor (zie
// plan). Ververst na afloop het hele Werkoverzicht + Sessies-lijst in één
// keer via loadLandingData() (beide hergebruiken dezelfde cache/render-
// functies), i.p.v. zelf de DOM-node weg te plukken.
async function deleteSession(sessionId, label) {
  const ok = confirm(
    `Sessie "${label}" definitief verwijderen?\n\n` +
    "Alle audio en transcriptie van deze sessie worden permanent van de " +
    "server gewist. Dit kan niet ongedaan gemaakt worden.\n\nWeet je het zeker?"
  );
  if (!ok) return;
  try {
    const resp = await fetch(`/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      alert("Verwijderen mislukt: " + (data.error || resp.statusText));
      return;
    }
    await loadLandingData();
  } catch (e) {
    alert("Verwijderen mislukt: " + e.message);
  }
}

function showLandingPage() {
  if (landingPage) landingPage.classList.remove("hidden");
  if (workspaceMain) workspaceMain.classList.add("hidden");
  // Model/taal zijn relevant in de werkomgeving, niet op de startpagina.
  document.getElementById("appHeaderTags")?.classList.add("hidden");
  setLandingView("overview");
  loadLandingData();
}

function showWorkspace() {
  if (landingPage) landingPage.classList.add("hidden");
  if (workspaceMain) workspaceMain.classList.remove("hidden");
  document.getElementById("appHeaderTags")?.classList.remove("hidden");
  // Geen navitem blijft "actief" ogen als je hier via een sessiekaart bent
  // beland (i.p.v. via "Nieuwe opname") -- startNewSessionFlow() zet die
  // markering zelf terug aan wanneer dat wél de aanleiding was.
  document.querySelectorAll(".app-nav-item").forEach(b => b.classList.remove("active"));
}

// Haalt altijd het gemergde transcript van ALLE kanalen van een sessie op
// (chronologisch door elkaar, zoals de live-weergave al deed) -- per-kanaal
// bekijken kan achteraf via de filter-chips, i.p.v. vooraf te moeten kiezen
// en de andere kanalen helemaal niet te zien.
async function loadSessionTranscript(sessionId) {
  try {
    const resp = await fetch(`/sessions/${encodeURIComponent(sessionId)}/transcript?channel_id=all`);
    if (!resp.ok) { alert("Transcript niet gevonden."); return; }
    const data = await resp.json();

    hideLiveClipPlayer(); // eventueel nog open van vóór het laden van deze sessie

    currentSessionId   = data.session_id;
    isPlaybackMode     = true;
    playbackChannels   = data.channels || [];
    playbackActiveChannels = new Set(playbackChannels);
    playbackSkipRegions = null; // nieuwe sessie: iedereen getoond, niets overslaan
    playbackDurationMs = data.duration_ms || 0;
    playbackSessionDate = data.date || null;
    playbackCaseRef = data.case_ref || null;
    playbackPersonRef = data.person_ref || null;
    playbackLanguages = data.languages || {};
    playbackLanguages2 = data.languages2 || {};
    playbackGehoorverslagGeneratedAt = data.gehoorverslag_generated_at || null;
    playbackGehoorverslagVerouderd = !!data.gehoorverslag_verouderd;
    playbackCreatedAt = data.created_at || null;
    playbackConnection = data.connection || {};
    playbackVaststelling = data.vaststelling || {};
    playbackUnmatchedCorrections = data.unmatched_corrections || [];
    playbackRefreshStatus = data.refresh_status || null;
    playbackVerversVerouderd = data.ververs_verouderd || null;
    tolkStand = null;
    laadTolkStand(currentSessionId);
    contextStand = null;
    laadContextStand(currentSessionId);

    playbackLines       = [];
    playbackLineById    = new Map();
    playbackSentenceMap = new Map();
    openDetailId = null;
    openDetailCh = null;
    detailViaNavigatie = false;
    playbackTijdlijn = data.tijdlijn || null;

    for (const seg of (data.segments || [])) {
      const id = seg.id;
      if (!id) continue;
      const channelId = seg.channel_id || "default";
      const sentMatch = id.match(/^(.+)_s(\d+)$/);
      if (sentMatch) {
        const parentId = sentMatch[1];
        if (!playbackSentenceMap.has(parentId)) {
          playbackSentenceMap.set(parentId, []);
          if (!playbackLineById.has(parentId)) {
            const parent = { id: parentId, text: "", state: "FINAL", ...tijdVelden(seg), speaker: -1, channelId };
            playbackLines.push(parent);
            playbackLineById.set(parentId, parent);
          }
        }
        playbackSentenceMap.get(parentId).push({
          id, text: seg.text_final || "", verwerking: seg.verwerking || null,
          state: "FINAL", ...tijdVelden(seg), speaker: -1, channelId,
          ...correctionFields(seg),
        });
      } else {
        const line = { id, text: seg.text_final || "", verwerking: seg.verwerking || null, state: "FINAL", ...tijdVelden(seg), speaker: -1, channelId, ...correctionFields(seg) };
        playbackLines.push(line);
        playbackLineById.set(id, line);
      }
    }

    for (const [pid, sents] of playbackSentenceMap.entries()) {
      sents.sort((a, b) => a.start_ms - b.start_ms);
    }

    renderPlaybackChannelFilter();
    renderPlaybackFiltered();
    renderPlaybackTimeline();
    updatePlaybackSkipRegions(); // pauzes overslaan ook als alle kanalen aan staan
    updateRefreshPlaybackButtonUI();
    updateLiveVsPlaybackUI();
    setAsrStatus(`Sessie geladen: ${sessionId.substring(0, 12)}…`);
  } catch (e) {
    alert("Fout bij laden transcript: " + e.message);
  }
}

// Bouwt de per-kanaal filter-chips boven het gemergde sessie-transcript.
// Bij één kanaal (geen echte multi-channel sessie) toont het geen filter --
// niets om te filteren.
function renderPlaybackChannelFilter() {
  const el = document.getElementById("playbackChannelFilter");
  if (!el) return;
  if (!isPlaybackMode || playbackChannels.length <= 1) {
    el.classList.add("hidden");
    el.innerHTML = "";
    return;
  }

  const chips = playbackChannels.map(ch => {
    const roleId = channelIdToRoleId(ch);
    const label = getRoleLabel(roleId);
    const color = getRoleColor(roleId);
    const checked = playbackActiveChannels.has(ch) ? "checked" : "";
    return `<label class="channel-filter-chip">
      <input type="checkbox" data-channel="${escapeHtml(ch)}" ${checked} />
      <span class="channel-filter-dot" style="background:${color}"></span>
      <span>${escapeHtml(label)}</span>
    </label>`;
  }).join("");

  el.innerHTML = `<span class="channel-filter-label">Toon:</span>${chips}`;
  el.classList.remove("hidden");

  el.querySelectorAll("input[type=checkbox]").forEach(cb => {
    cb.addEventListener("change", () => {
      const ch = cb.dataset.channel;
      if (cb.checked) playbackActiveChannels.add(ch);
      else playbackActiveChannels.delete(ch);
      renderPlaybackFiltered();
      updatePlaybackSkipRegions();
      // Wat je hoort volgt wat je toont: mix opnieuw laden vanaf dezelfde plek.
      const player = document.getElementById("playbackAudioPlayer");
      if (playbackAudioLoaded && player) {
        const posMs = playbackAudioSliceStartMs + (player.currentTime || 0) * 1000;
        playMixAt(posMs, !player.paused);
      }
    });
  });
}

function hidePlaybackChannelFilter() {
  const el = document.getElementById("playbackChannelFilter");
  if (el) { el.classList.add("hidden"); el.innerHTML = ""; }
}

// === Playback-tijdlijn (terugluisteren van een sessie) ===
// Kleurbanden per kanaal op basis van de al-bekende segment-timestamps --
// bewust géén canvas/echte waveform-peaks, zie CLAUDE.md "live vs. batch" en
// de mockup-discussie in Log/AUDIOTIMELINE.png: functioneel (transcriptiesegment
// ↔ tijdstip ↔ audiofragment koppelen), niet decoratief.

// Zelfde flattening als renderPlaybackFiltered(), maar zonder het
// kanaalfilter -- de tijdlijn toont altijd alle kanalen voor oriëntatie,
// los van welke kanalen momenteel als tekst zichtbaar zijn.
function getAllPlaybackSegmentsFlat() {
  return playbackLines
    .map(l => {
      const sents = playbackSentenceMap.get(l.id);
      return sents ? sents : [l];
    })
    .flat();
}

function getPlaybackDurationMs() {
  if (playbackDurationMs > 0) return playbackDurationMs;
  const segments = getAllPlaybackSegmentsFlat();
  return Math.max(1000, ...segments.map(s => s.end_ms || 0), 1000);
}

function renderPlaybackTimeline() {
  const wrap   = document.getElementById("playbackTimeline");
  const labels = document.getElementById("playbackTimelineLabels");
  const list   = document.getElementById("playbackTimelineLanesList");
  const player = document.getElementById("playbackAudioPlayer");
  if (!wrap || !list || !labels) return;

  if (!isPlaybackMode || playbackChannels.length === 0) {
    hidePlaybackTimeline();
    return;
  }

  const segments   = getAllPlaybackSegmentsFlat();
  const durationMs = getPlaybackDurationMs();

  const scrubber = document.getElementById("playbackScrubber");
  if (scrubber && !isScrubbingPlayback) scrubber.max = String(durationMs);

  labels.innerHTML = "";
  list.innerHTML = "";
  for (const channelId of playbackChannels) {
    const roleId = channelIdToRoleId(channelId);
    const color  = getRoleColor(roleId);

    const labelEl = document.createElement("div");
    labelEl.className = "playback-timeline-label";
    labelEl.style.color = color;
    labelEl.textContent = getRoleLabel(roleId);
    labels.appendChild(labelEl);

    const lane = document.createElement("div");
    lane.className = "playback-timeline-lane";
    lane.dataset.channel = channelId;

    for (const seg of segments) {
      if (seg.channelId !== channelId) continue;
      const startMs = seg.start_ms || 0;
      const endMs   = Math.max(seg.end_ms || 0, startMs + 200); // minimale zichtbare breedte
      const left  = Math.min(100, (startMs / durationMs) * 100);
      const width = Math.max(0.3, ((endMs - startMs) / durationMs) * 100);
      const block = document.createElement("div");
      block.className = "playback-timeline-segment";
      block.dataset.segId   = seg.id || "";
      block.dataset.startMs = String(startMs);
      block.dataset.endMs   = String(endMs);
      block.style.left  = left + "%";
      block.style.width = width + "%";
      block.style.background = color;
      block.title = `[${formatMs(startMs)}] ${getRoleLabel(roleId)}`;
      lane.appendChild(block);
    }
    // Onderbrekingen en pauzes op de baan (ontbrekende audio != pauze != opgenomen stilte;
    // opgenomen stilte is gewoon baan zonder blokje).
    for (const v of playbackTijdlijn?.kanalen?.[channelId]?.vakken || []) {
      if (v.soort === "opgenomen" || !(v.sessie_tot_ms > v.sessie_van_ms)) continue;
      const vak = document.createElement("div");
      vak.className = `playback-timeline-vak vak-${v.soort}` + (v.nauwkeurigheid === "onbekend" ? " vak-onbekend" : "");
      vak.style.left = Math.min(100, (v.sessie_van_ms / durationMs) * 100) + "%";
      vak.style.width = Math.max(0.3, ((v.sessie_tot_ms - v.sessie_van_ms) / durationMs) * 100) + "%";
      vak.title = `[${formatMs(v.sessie_van_ms)}] ${tijdasVakTekst(channelId, v)}`;
      lane.appendChild(vak);
    }
    if (playbackTijdlijn?.kanalen?.[channelId]?.tijd_onbekend?.length) {
      labelEl.textContent += " · deels tijd onbekend";
      labelEl.title = "Een deel van de opname van dit kanaal heeft geen bekende plek in de tijd; die tekst staat na het vorige stuk van deze spreker, met 'tijd onbekend'.";
    }
    list.appendChild(lane);
  }

  wrap.classList.remove("hidden");

  const timeLabelEl = document.getElementById("playbackTimeLabel");
  if (timeLabelEl && !isScrubbingPlayback) {
    const posMs = playbackAudioLoaded ? (playbackAudioSliceStartMs + (player?.currentTime || 0) * 1000) : 0;
    timeLabelEl.textContent = `${formatMs(posMs)} / ${formatMs(durationMs)}`;
  }

  if (player && player.dataset.wired !== "1") {
    player.dataset.wired = "1";
    player.addEventListener("timeupdate", () => {
      if (!isPlaybackMode || !playbackAudioLoaded) return;
      const absMs = playbackAudioSliceStartMs + player.currentTime * 1000;
      if (skipToNextSpeech(player, absMs)) return;
      const melding = onderbrekingOp(absMs);
      const el = document.getElementById("playbackTijdMelding");
      if (melding) toonAfspeelMelding(melding);
      else if (el && !el._t && !el.classList.contains("hidden")) toonAfspeelMelding("");
      movePlayheadTo(absMs);
      highlightSegmentAt(absMs);
      if (timeLabelEl && !isScrubbingPlayback) {
        timeLabelEl.textContent = `${formatMs(absMs)} / ${formatMs(getPlaybackDurationMs())}`;
      }
      if (scrubber && !isScrubbingPlayback) scrubber.value = String(absMs);
    });

    const playPauseBtn = document.getElementById("playbackPlayPause");
    if (playPauseBtn) {
      const setIcon = paused => {
        playPauseBtn.innerHTML = `<svg class="icon"><use href="#${paused ? "icon-play" : "icon-pause"}"></use></svg>`;
      };
      playPauseBtn.addEventListener("click", () => {
        if (!isPlaybackMode) return;
        if (!playbackAudioLoaded) {
          // Nog niets geladen (nog niet op een regel/baan geklikt): begin vooraan.
          playMixAt(0);
          return;
        }
        if (player.paused) player.play().catch(() => {});
        else player.pause();
      });
      player.addEventListener("play",  () => setIcon(false));
      player.addEventListener("pause", () => setIcon(true));
      player.addEventListener("ended", () => setIcon(true));
    }

    if (scrubber) {
      scrubber.addEventListener("input", () => {
        isScrubbingPlayback = true;
        if (timeLabelEl) timeLabelEl.textContent = `${formatMs(Number(scrubber.value))} / ${formatMs(getPlaybackDurationMs())}`;
      });
      scrubber.addEventListener("change", () => {
        const targetMs = Number(scrubber.value);
        isScrubbingPlayback = false;
        playMixAt(targetMs);
      });
    }

    const volumeInput = document.getElementById("playbackVolume");
    if (volumeInput) {
      volumeInput.addEventListener("input", () => {
        player.volume = Number(volumeInput.value);
      });
    }
  }
}

function hidePlaybackTimeline() {
  const wrap   = document.getElementById("playbackTimeline");
  const labels = document.getElementById("playbackTimelineLabels");
  const list   = document.getElementById("playbackTimelineLanesList");
  const player = document.getElementById("playbackAudioPlayer");
  if (player) player.pause();
  if (wrap) wrap.classList.add("hidden");
  if (labels) labels.innerHTML = "";
  if (list) list.innerHTML = "";
  playbackAudioLoaded = false;
  isScrubbingPlayback = false;
  const playPauseBtn = document.getElementById("playbackPlayPause");
  if (playPauseBtn) playPauseBtn.innerHTML = '<svg class="icon"><use href="#icon-play"></use></svg>';
  const timeLabelEl = document.getElementById("playbackTimeLabel");
  if (timeLabelEl) timeLabelEl.textContent = "00:00 / 00:00";
  const scrubber = document.getElementById("playbackScrubber");
  if (scrubber) scrubber.value = "0";
  movePlayheadTo(-1);
}

// Laadt de mix van de getoonde kanalen vanaf `atMs` in de ingebouwde speler en
// start afspelen -- geen sleepbaar scrubben over de hele sessie (/audio-mix
// ondersteunt geen HTTP Range, dus vooraf alles laden zou bij lange zittingen te
// veel data zijn). Klikken vraagt telkens een nieuwe slice op vanaf het gekozen
// moment tot het einde. Eén spreker apart beluisteren: de andere rollen bij
// "Toon" uitvinken.
function playMixAt(atMs, autoplay = true) {
  if (!currentSessionId) return;
  const player = document.getElementById("playbackAudioPlayer");
  if (!player) return;
  const channels = playbackChannels.filter(ch => playbackActiveChannels.has(ch));
  const ms = Math.max(0, Math.round(atMs));
  if (channels.length === 0) {
    player.pause();
    playbackAudioLoaded = false;
    movePlayheadTo(ms);
    return;
  }
  playbackAudioLoaded = true;
  playbackAudioSliceStartMs = ms;
  const chParam = channels.map(encodeURIComponent).join(",");
  player.src = `/audio-mix/${encodeURIComponent(currentSessionId)}?channels=${chParam}&start_ms=${ms}&tijd=sessie`;
  if (autoplay) player.play().catch(() => {});
  movePlayheadTo(ms);

  // Directe feedback i.p.v. te wachten op de eerste timeupdate-tick van de
  // net herladen speler (die duurt soms een fractie na een nieuwe src).
  const scrubber = document.getElementById("playbackScrubber");
  if (scrubber) scrubber.value = String(ms);
  const timeLabelEl = document.getElementById("playbackTimeLabel");
  if (timeLabelEl) timeLabelEl.textContent = `${formatMs(ms)} / ${formatMs(getPlaybackDurationMs())}`;
}

// Haal (eenmalig per kanaal) de spraakstukken op en voeg ze samen voor de
// gekozen kanalen. Alle kanalen getoond (of geen): geen overslaan.
async function updatePlaybackSkipRegions() {
  if (playbackRegionsSessionId !== currentSessionId) {
    playbackSpeechRegions = new Map();
    playbackRegionsSessionId = currentSessionId;
  }
  const active = playbackChannels.filter(ch => playbackActiveChannels.has(ch));
  if (!currentSessionId || active.length === 0) {
    playbackSkipRegions = null;
    return;
  }
  if (active.length === playbackChannels.length) {
    // Iedereen aan: alles speelt door (opgenomen stilte ook), behalve bewuste pauzes van de
    // sessie -- daar is niets opgenomen; die worden met een melding overgeslagen.
    playbackSkipRegions = afspeelStukkenZonderPauzes();
    return;
  }
  const missing = active.filter(ch => !playbackSpeechRegions.has(ch));
  if (missing.length) {
    try {
      const res = await fetch(`/sessions/${encodeURIComponent(currentSessionId)}/speech_regions?channels=${missing.map(encodeURIComponent).join(",")}&tijd=sessie`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      for (const ch of missing) playbackSpeechRegions.set(ch, (data.regions || {})[ch] || []);
    } catch (err) {
      // Liever alles afspelen dan iets overslaan op basis van onvolledige gegevens.
      console.warn("[playback] spraakstukken ophalen mislukt, geen overslaan:", err);
      playbackSkipRegions = null;
      return;
    }
  }
  // Selectie kan intussen veranderd zijn (await): opnieuw bepalen.
  const now = playbackChannels.filter(ch => playbackActiveChannels.has(ch));
  if (now.length === 0) { playbackSkipRegions = null; return; }
  if (now.length === playbackChannels.length) { playbackSkipRegions = afspeelStukkenZonderPauzes(); return; }
  const all = now.flatMap(ch => playbackSpeechRegions.get(ch) || [])
    .map(([a, b]) => [Math.max(0, a - SKIP_LEAD_MS), b + SKIP_TAIL_MS])
    .sort((x, y) => x[0] - y[0]);
  const merged = [];
  for (const r of all) {
    const last = merged[merged.length - 1];
    if (last && r[0] - last[1] <= SKIP_MERGE_MS) last[1] = Math.max(last[1], r[1]);
    else merged.push([r[0], r[1]]);
  }
  playbackSkipRegions = merged;
}

// Stukken sessietijd buiten de bewuste pauzes, of null als er geen pauzes zijn.
function afspeelStukkenZonderPauzes() {
  const pauzes = (playbackTijdlijn?.pauzes || []).filter(p => Number.isFinite(p.sessie_tot_ms));
  if (!pauzes.length) return null;
  const eind = getPlaybackDurationMs();
  const uit = [];
  let van = 0;
  for (const p of pauzes) {
    if (p.sessie_van_ms > van) uit.push([van, p.sessie_van_ms]);
    van = Math.max(van, p.sessie_tot_ms);
  }
  if (van < eind) uit.push([van, eind]);
  return uit;
}

// --- Afspeelhulp: wat een sprong overslaat (pure functies; getest in tests/test_tijdlijn_browser.js)
// Met een deel van de kanalen springt de speler van spraakstuk naar spraakstuk. Een technische
// onderbreking (ontbrekende audio, opname onderbroken, gestopt en hervat) ligt nooit in een
// spraakstuk en zou dus ongemerkt verdwijnen: elke sprong noemt daarom wat hij overslaat.
const TECHNISCHE_ONDERBREKING = new Set(["ontbreekt", "opname_onderbroken", "gestopt_en_hervat"]);

function duurTekst(ms) {
  if (!Number.isFinite(ms)) return "duur onbekend";
  const s = ms / 1000;
  if (s < 1) return `${Math.round(ms)} ms`;
  if (s < 60) return s < 10 ? `${s.toFixed(1).replace(".", ",")} s` : `${Math.round(s)} s`;
  return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

const TIJDAS_SOORT = {
  pauze: "Pauze: bewust onderbroken, niet opgenomen",
  ontbreekt: "Audio ontbreekt (storing of verbinding weg)",
  opname_onderbroken: "Opname onderbroken",
  gestopt_en_hervat: "Opname gestopt en later hervat",
  nog_niet_gestart: "Nog niet gestart",
  gestopt: "Gestopt",
};
const NAUWKEURIGHEID = { exact: "exact", berekend: "berekend", systeemklok: "ca., systeemklok", onbekend: "duur onbekend" };

function vakTekst(rol, v) {
  const wat = TIJDAS_SOORT[v.soort] || v.soort;
  const duur = v.nauwkeurigheid === "onbekend" ? "duur onbekend" : duurTekst(v.duur_ms ?? (v.sessie_tot_ms - v.sessie_van_ms));
  return `${rol} · ${wat} · ${duur}`
    + (v.nauwkeurigheid && v.nauwkeurigheid !== "onbekend" ? ` (${NAUWKEURIGHEID[v.nauwkeurigheid] || v.nauwkeurigheid})` : "");
}

// Pauzes en technische onderbrekingen van de gekozen kanalen die (deels) in [vanMs, totMs) liggen.
function overgeslagenTussen(tl, kanalen, vanMs, totMs) {
  const uit = [];
  if (!tl) return uit;
  for (const p of tl.pauzes || []) {
    const eind = Number.isFinite(p.sessie_tot_ms) ? p.sessie_tot_ms : Infinity;
    if (p.sessie_van_ms < totMs && eind > vanMs) uit.push({ soort: "pauze", van: p.sessie_van_ms, pauze: p });
  }
  for (const ch of kanalen) {
    for (const v of tl.kanalen?.[ch]?.vakken || []) {
      if (!TECHNISCHE_ONDERBREKING.has(v.soort) || !(v.sessie_tot_ms > v.sessie_van_ms)) continue;
      if (v.sessie_van_ms < totMs && v.sessie_tot_ms > vanMs) uit.push({ soort: v.soort, van: v.sessie_van_ms, ch, vak: v });
    }
  }
  return uit.sort((x, y) => x.van - y.van);
}

// Tekst voor de melding bij een sprong van vanMs naar totMs ("" = niets bijzonders overgeslagen).
// rolVan(ch) geeft de rolnaam; formatMs maakt mm:ss.
function sprongMelding(tl, kanalen, vanMs, totMs, rolVan, formatMs) {
  const delen = overgeslagenTussen(tl, kanalen, vanMs, totMs).map(o => o.soort === "pauze"
    ? `Pauze ${duurTekst(o.pauze.sessie_tot_ms - o.pauze.sessie_van_ms)} bij ${formatMs(o.van)} (bewust onderbroken, niets opgenomen)`
    : `${vakTekst(rolVan(o.ch), o.vak)} bij ${formatMs(o.van)}`);
  return delen.length ? `Overgeslagen: ${delen.join("; ")}.` : "";
}

// Lange stukken waarin bij geen enkele spreker een regel staat terwijl de opname doorliep (user
// 2026-12-25). Zelfde regel en grens als in het verslag (gehoorverslag.py): valt er een pauze of
// onderbreking in, dan staat die er al en komt er geen regel "zonder tekst" bij.
const ZONDER_TEKST_MS = 10000;
function stukkenZonderTekst(tl, regels) {
  const uit = [];
  let eind = null;
  for (const r of regels.filter(r => Number.isFinite(r.start_ms)).sort((a, b) => a.start_ms - b.start_ms)) {
    if (eind !== null && r.start_ms - eind >= ZONDER_TEKST_MS
        && !overgeslagenTussen(tl, Object.keys(tl?.kanalen || {}), eind, r.start_ms).length) {
      uit.push({ van: eind, tot: r.start_ms });
    }
    eind = Math.max(eind ?? 0, Number.isFinite(r.end_ms) ? r.end_ms : r.start_ms);
  }
  return uit;
}
// --- einde afspeelhulp

// Tijdens afspelen in een stilte van de gekozen sprekers (of in een pauze): spring naar het
// volgende stuk (of stop na het laatste). true = er is gesprongen. Wat er overgeslagen wordt
// aan pauzes en technische onderbrekingen staat in de melding (nooit ongemerkt).
function skipToNextSpeech(player, absMs) {
  if (!playbackSkipRegions || player.paused) return false;
  if (playbackSkipping) return true;
  const regions = playbackSkipRegions;
  if (regions.some(([a, b]) => absMs >= a && absMs < b)) return false;
  const next = regions.find(([a]) => a > absMs);
  const actief = playbackChannels.filter(ch => playbackActiveChannels.has(ch));
  const melding = sprongMelding(playbackTijdlijn, actief, absMs, next ? next[0] : Infinity,
    ch => getRoleLabel(channelIdToRoleId(ch)), formatMs);
  if (melding) toonAfspeelMelding(melding, 10000);
  if (!next) {
    player.pause();
    return true;
  }
  seekMixTo(player, next[0]);
  return true;
}

function tijdasVakTekst(ch, v) {
  return vakTekst(getRoleLabel(channelIdToRoleId(ch)), v);
}

// Melding onder de speler: waar een getoond kanaal geen audio heeft, hoort men stilte -- dat
// is geen opgenomen stilte maar een onderbreking; dat staat er dan bij.
function toonAfspeelMelding(tekst, ms = 0) {
  let el = document.getElementById("playbackTijdMelding");
  const wrap = document.getElementById("playbackTimeline");
  if (!el && wrap) {
    el = document.createElement("div");
    el.id = "playbackTijdMelding";
    el.className = "playback-tijd-melding hidden";
    el.setAttribute("role", "status");
    wrap.appendChild(el);
  }
  if (!el) return;
  clearTimeout(el._t);
  el._t = null;
  el.textContent = tekst || "";
  el.classList.toggle("hidden", !tekst);
  if (tekst && ms) el._t = setTimeout(() => { el.classList.add("hidden"); el._t = null; }, ms);
}

function onderbrekingOp(absMs) {
  const kanalen = playbackTijdlijn?.kanalen || {};
  const actief = playbackChannels.filter(ch => playbackActiveChannels.has(ch));
  const hier = [];
  for (const ch of actief) {
    for (const v of kanalen[ch]?.vakken || []) {
      if (v.soort === "opgenomen" || v.soort === "pauze" || v.soort === "nog_niet_gestart" || v.soort === "gestopt") continue;
      if (absMs >= v.sessie_van_ms && absMs < v.sessie_tot_ms) hier.push(tijdasVakTekst(ch, v));
    }
  }
  return hier.length ? `U hoort stilte: ${hier.join("; ")}.` : "";
}

// Binnen de geladen slice en al gebufferd: gewoon verspringen; anders vanaf dat
// moment een nieuwe slice ophalen (/audio-mix kent geen HTTP Range).
function seekMixTo(player, ms) {
  const rel = (ms - playbackAudioSliceStartMs) / 1000;
  const buffered = player.buffered;
  let inBuffer = false;
  for (let i = 0; i < buffered.length; i++) {
    if (rel >= buffered.start(i) && rel < buffered.end(i)) { inBuffer = true; break; }
  }
  playbackSkipping = true;
  const done = () => { playbackSkipping = false; };
  setTimeout(done, 3000); // vangnet als de speler geen seeked/playing meldt
  if (rel >= 0 && inBuffer) {
    // Zonder HTTP Range lukt verspringen niet altijd (de speler begint dan weer vooraan):
    // controleren, en anders vanaf dat moment opnieuw laden.
    player.addEventListener("seeked", () => {
      if (Math.abs(player.currentTime - rel) > 0.5) {
        player.addEventListener("playing", done, { once: true });
        playMixAt(ms);
      } else done();
    }, { once: true });
    player.currentTime = rel;
  } else {
    player.addEventListener("playing", done, { once: true });
    playMixAt(ms);
  }
  movePlayheadTo(ms);
}

function movePlayheadTo(atMs) {
  const playhead = document.getElementById("playbackTimelinePlayhead");
  if (!playhead) return;
  if (atMs < 0) { playhead.style.display = "none"; return; }
  const durationMs = getPlaybackDurationMs();
  const pct = Math.min(100, Math.max(0, (atMs / durationMs) * 100));
  playhead.style.left = pct + "%";
  playhead.style.display = "block";
}

// Highlight het transcriptiesegment (en het bijbehorende blokje op de
// tijdlijn) dat overeenkomt met de huidige afspeelpositie -- gebruikt
// dezelfde data-start-ms/data-end-ms/data-channel attributen die
// renderTranscript() al op elk .seg-clickable-element zet, en de identieke
// start/end-tijden die renderPlaybackTimeline() op elk tijdlijn-blokje zet.
// Met de mix kan elk getoond kanaal op dit moment spreken: in de tekst krijgt de
// regel die het laatst begon (en nog loopt) de markering -- bij overlap is dat
// wie er net bij kwam; op de tijdlijn alle lopende blokjes van getoonde kanalen.
function highlightSegmentAt(absMs) {
  if (liveTranscriptDiv) {
    const prev = liveTranscriptDiv.querySelector(".seg-now-playing");
    let best = null, bestStart = -1;
    for (const el of liveTranscriptDiv.querySelectorAll(".seg-clickable")) {
      if (!playbackActiveChannels.has(el.dataset.channel)) continue;
      const s  = parseInt(el.dataset.startMs || "0", 10);
      const en = parseInt(el.dataset.endMs || "0", 10) || (s + 1);
      if (absMs >= s && absMs < en && s > bestStart) { best = el; bestStart = s; }
    }
    if (prev && prev !== best) prev.classList.remove("seg-now-playing");
    if (best && best !== prev) {
      best.classList.add("seg-now-playing");
      best.scrollIntoView({ block: "nearest" });
    }
  }

  const list = document.getElementById("playbackTimelineLanesList");
  if (list) {
    list.querySelectorAll(".seg-playing").forEach(b => b.classList.remove("seg-playing"));
    for (const lane of list.querySelectorAll(".playback-timeline-lane")) {
      if (!playbackActiveChannels.has(lane.dataset.channel)) continue;
      for (const block of lane.querySelectorAll(".playback-timeline-segment")) {
        const s  = parseInt(block.dataset.startMs || "0", 10);
        const en = parseInt(block.dataset.endMs || "0", 10) || (s + 1);
        if (absMs >= s && absMs < en) {
          block.classList.add("seg-playing");
          break;
        }
      }
    }
  }
}

// Toont de "Ververs Transcriptie"-knop boven het transcript alleen wanneer we
// daadwerkelijk een specifieke (net gestopte of eerder opgenomen) sessie bekijken --
// currentSessionId moet dan bekend zijn.
function updateRefreshPlaybackButtonUI() {
  if (!refreshPlaybackButton) return;
  renderVaststellingBar();
  // Vastgesteld = bevroren: Ververs pas weer na heropenen (de server weigert het ook).
  refreshPlaybackButton.classList.toggle("hidden",
    !(isPlaybackMode && currentSessionId) || playbackVaststelling?.status === "vastgesteld");
  if (gehoorverslagButton) {
    gehoorverslagButton.classList.toggle("hidden", !(isPlaybackMode && currentSessionId));
  }
  const resumeBtn = document.getElementById("resumeSessionButton");
  if (resumeBtn) {
    const interrupted = Object.values(playbackConnection || {}).some(c => c && c.state === "onderbroken");
    resumeBtn.classList.toggle("hidden", !(isPlaybackMode && currentSessionId && interrupted));
  }
}

// === Doorgaan met een onderbroken sessie (plan fase 3, 2026-11-19) ===
// Was de verbinding langer weg (of is de pagina intussen ververst), dan kan de opname
// vanaf hier verder in DEZELFDE sessie: de server vult de bestaande WAV per kanaal aan.
// Audio uit de onderbreking zelf ontbreekt dan; dat wordt zichtbaar gemarkeerd.
// (playbackConnection: gedeclareerd bij de andere playback-state bovenaan.)

async function resumeInterruptedSession() {
  if (!currentSessionId || isRecording) return;
  const needed = playbackChannels || [];
  const configured = channelConfigs.map(getChannelId);
  const missing = needed.filter(ch => !configured.includes(ch));
  if (missing.length) {
    alert("De kanaalconfiguratie komt niet overeen met deze sessie. Ontbrekende kanalen: " +
          missing.join(", ") + "\nStel deze kanalen in via Configuratie en probeer opnieuw.");
    return;
  }
  const ok = confirm(
    "Verder opnemen in deze onderbroken sessie?\n\n" +
    "De nieuwe opname wordt achter de bestaande opname gezet. De periode van de onderbreking " +
    "wordt in het transcript gemarkeerd."
  );
  if (!ok) return;
  await startRecording({ resumeSessionId: currentSessionId, resumeChannels: needed });
}

{
  const resumeBtn = document.getElementById("resumeSessionButton");
  if (resumeBtn) resumeBtn.addEventListener("click", resumeInterruptedSession);
}

// Downloadt het (v1, letterlijke) gehoorverslag als .docx voor de huidig
// bekeken sessie. Geen fetch/blob nodig -- de browser handelt de
// Content-Disposition: attachment-header van GET /sessions/{id}/gehoorverslag
// vanzelf af.
function downloadGehoorverslag() {
  if (!currentSessionId) return;
  if (awaitingFinalTranscript) {
    alert("Het definitieve transcript wordt nog gemaakt. Probeer het gehoorverslag zo opnieuw.");
    return;
  }
  window.location.href = `/sessions/${encodeURIComponent(currentSessionId)}/gehoorverslag`;
}

// Rendert playbackLines, gefilterd op de momenteel aangevinkte kanalen.
function renderPlaybackFiltered() {
  const renderLines = playbackLines
    .filter(l => playbackActiveChannels.has(l.channelId))
    .map(l => {
      const sents = playbackSentenceMap.get(l.id);
      return sents ? sents : [l];
    })
    .flat();

  if (liveTranscriptDiv) renderTranscript(renderLines, "", "", "active_transcription");
  plaatsTijdlijnMarkeringen(renderLines);
  plaatsSignaleringen();
}

// Pauzes en onderbrekingen als eigen regel op hun plek in het transcript (sessietijd), los van
// de sprekersregels: een pauze geldt voor de hele sessie, een onderbreking per kanaal (gelijke
// onderbrekingen van meerdere kanalen op één regel). Een lang stuk zonder tekst krijgt een regel met
// een afspeelknop: informatie, geen aandachtspunt.
function plaatsTijdlijnMarkeringen(lines) {
  if (!liveTranscriptDiv) return;
  liveTranscriptDiv.querySelectorAll(".tijdlijn-markering").forEach(e => e.remove());
  const tl = playbackTijdlijn;
  if (!isPlaybackMode || !tl || tl.zonder_logboek) return;
  const actief = playbackChannels.filter(ch => playbackActiveChannels.has(ch));
  if (!actief.length) return;
  const items = [];
  for (const p of tl.pauzes || []) {
    items.push({ ms: p.sessie_van_ms, soort: "pauze",
      tekst: `Pauze · ${duurTekst(p.sessie_tot_ms - p.sessie_van_ms)} (${formatMs(p.sessie_van_ms)}–${Number.isFinite(p.sessie_tot_ms) ? formatMs(p.sessie_tot_ms) : "?"}) · bewust onderbroken, niet opgenomen` });
  }
  const perSoort = new Map();
  for (const ch of actief) {
    for (const v of tl.kanalen?.[ch]?.vakken || []) {
      if (v.soort === "opgenomen" || v.soort === "pauze") continue;
      if (v.soort === "nog_niet_gestart" && (v.duur_ms ?? 0) < 1000) continue;
      // al een regel van de server voor deze onderbreking ("[opname onderbroken]")?
      if (lines.some(l => l.channelId === ch && String(l.id).startsWith("gap_") && Math.abs(l.start_ms - v.sessie_van_ms) < 50)) continue;
      const sleutel = `${v.soort}|${Math.round(v.sessie_van_ms / 1000)}|${Math.round((v.sessie_tot_ms - v.sessie_van_ms) / 1000)}`;
      if (!perSoort.has(sleutel)) perSoort.set(sleutel, { ms: v.sessie_van_ms, v, rollen: [] });
      perSoort.get(sleutel).rollen.push(getRoleLabel(channelIdToRoleId(ch)));
    }
  }
  for (const { ms, v, rollen } of perSoort.values()) {
    const tekst = tijdasVakTekst(actief[0], v).split(" · ").slice(1).join(" · ");
    items.push({ ms, soort: v.soort, tekst: `${rollen.join(", ")} · ${tekst} (${formatMs(v.sessie_van_ms)}–${formatMs(v.sessie_tot_ms)})` });
  }
  for (const s of stukkenZonderTekst(tl, playbackLines.flatMap(l => playbackSentenceMap.get(l.id) || [l]))) {
    items.push({ ms: s.tot, soort: "zonder-tekst", stuk: s,
      tekst: `${duurTekst(s.tot - s.van)} zonder tekst (${formatMs(s.van)}–${formatMs(s.tot)}) · de opname liep door` });
  }
  const segs = [...liveTranscriptDiv.querySelectorAll(".seg[data-start-ms]")];
  for (const it of items.sort((a, b) => a.ms - b.ms)) {
    const div = document.createElement("div");
    div.className = `tijdlijn-markering markering-${it.soort}`;
    div.setAttribute("role", "note");
    div.textContent = it.tekst;
    if (it.stuk) {
      const knop = document.createElement("button");
      knop.type = "button";
      knop.textContent = AFSPELEN_LABEL;
      // alle kanalen samen: het gaat erom of er iemand iets zei
      knop.addEventListener("click", () => speelFragment(knop,
        `/audio-mix/${encodeURIComponent(currentSessionId)}?channels=${playbackChannels.map(encodeURIComponent).join(",")}&start_ms=${Math.round(it.stuk.van)}&end_ms=${Math.round(it.stuk.tot)}&tijd=sessie`));
      div.appendChild(knop);
    }
    const na = segs.find(e => +e.dataset.startMs >= it.ms);
    if (na) na.before(div); else (segs[segs.length - 1] || liveTranscriptDiv.lastElementChild)?.after(div);
  }
}

// === Klik op segment tijdens LIVE opnemen → losse clip terugluisteren ===
// Los van #playbackTimeline (die hoort bij een geladen opgeslagen sessie met
// vaste duur/kanalen, bestaat niet tijdens een nog lopende opname) -- eigen
// kleine speler-state, zelfde visuele stijl. Raakt geen WebSocket-/
// LIVE-FINAL-/auto-scroll-/multi-kanaal-logica: puur het afspelen van een
// al-opgenomen fragment via de bestaande /audio-slice-endpoint (zelfde
// endpoint als hierboven, nu alleen met een nette balk i.p.v. een losse
// zwevende <audio controls>-popup).
let liveClipHighlightedSeg = null;

function hideLiveClipPlayer() {
  const bar = document.getElementById("liveClipPlayer");
  const player = document.getElementById("liveClipAudioPlayer");
  if (player) player.pause();
  if (bar) bar.classList.add("hidden");
  if (liveClipHighlightedSeg) {
    liveClipHighlightedSeg.classList.remove("seg-now-playing");
    liveClipHighlightedSeg = null;
  }
}

function playLiveSegmentAt(session, channel, startMs, endMs, seg) {
  const bar        = document.getElementById("liveClipPlayer");
  const player      = document.getElementById("liveClipAudioPlayer");
  const playPauseBtn = document.getElementById("liveClipPlayPause");
  const labelEl     = document.getElementById("liveClipLabel");
  const timeLabelEl = document.getElementById("liveClipTimeLabel");
  const scrubber    = document.getElementById("liveClipScrubber");
  const volumeInput = document.getElementById("liveClipVolume");
  const closeBtn    = document.getElementById("liveClipClose");
  if (!bar || !player) return;

  if (liveClipHighlightedSeg && liveClipHighlightedSeg !== seg) {
    liveClipHighlightedSeg.classList.remove("seg-now-playing");
  }
  liveClipHighlightedSeg = seg || null;
  if (seg) seg.classList.add("seg-now-playing");

  if (labelEl) {
    const roleId = channelIdToRoleId(channel);
    labelEl.textContent = `${getRoleLabel(roleId)} · ${formatMs(startMs)}`;
  }
  bar.classList.remove("hidden");
  player.src = `/audio/${encodeURIComponent(session)}/${encodeURIComponent(channel)}?start_ms=${startMs}&end_ms=${endMs}`;
  player.play().catch(() => {});

  if (player.dataset.wired === "1") return;
  player.dataset.wired = "1";

  // De /audio-slice-endpoint levert exact het gevraagde fragment (start_ms..end_ms)
  // als eigen WAV -- player.currentTime/duration zijn dus al clip-relatief, geen
  // eigen offset-berekening nodig (i.t.t. de open-eindige playback-tijdlijn-slice).
  let scrubbing = false;
  player.addEventListener("loadedmetadata", () => {
    if (Number.isFinite(player.duration)) scrubber.max = String(Math.round(player.duration * 1000));
  });
  player.addEventListener("timeupdate", () => {
    if (scrubbing) return;
    const posMs = Math.round(player.currentTime * 1000);
    const durMs = Number.isFinite(player.duration) ? Math.round(player.duration * 1000) : posMs;
    if (timeLabelEl) timeLabelEl.textContent = `${formatMs(posMs)} / ${formatMs(durMs)}`;
    if (scrubber) scrubber.value = String(posMs);
  });
  player.addEventListener("play",  () => { playPauseBtn.innerHTML = '<svg class="icon"><use href="#icon-pause"></use></svg>'; });
  player.addEventListener("pause", () => { playPauseBtn.innerHTML = '<svg class="icon"><use href="#icon-play"></use></svg>'; });
  player.addEventListener("ended", () => { playPauseBtn.innerHTML = '<svg class="icon"><use href="#icon-play"></use></svg>'; });

  if (playPauseBtn) {
    playPauseBtn.addEventListener("click", () => {
      if (player.paused) player.play().catch(() => {});
      else player.pause();
    });
  }
  if (scrubber) {
    scrubber.addEventListener("input", () => {
      scrubbing = true;
      if (timeLabelEl) {
        const durMs = Number.isFinite(player.duration) ? Math.round(player.duration * 1000) : Number(scrubber.value);
        timeLabelEl.textContent = `${formatMs(Number(scrubber.value))} / ${formatMs(durMs)}`;
      }
    });
    scrubber.addEventListener("change", () => {
      player.currentTime = Number(scrubber.value) / 1000;
      scrubbing = false;
    });
  }
  if (volumeInput) {
    volumeInput.addEventListener("input", () => { player.volume = Number(volumeInput.value); });
  }
  if (closeBtn) closeBtn.addEventListener("click", hideLiveClipPlayer);
}

// === Klik op segment → terugluisteren ===

if (liveTranscriptDiv) {
  liveTranscriptDiv.addEventListener("click", async e => {
    const translateIcon = e.target.closest(".seg-translate");
    if (translateIcon) {
      e.stopPropagation();
      await handleTranslateClick(translateIcon);
      return;
    }
    if (e.target.closest(".seg-detail")) return; // het detailvenster regelt zijn eigen knoppen
    // Actie-icoon: alleen de actie, niet ook de normale klik op de regel (afspelen).
    const editBtn = e.target.closest(".seg-edit");
    if (editBtn) { e.stopPropagation(); openSegmentDetail(editBtn.closest(".seg"), { editor: true }); return; }

    const seg = e.target.closest(".seg-clickable");
    if (!seg) return;
    const startMs = parseInt(seg.dataset.startMs || "0", 10);
    const endMs   = parseInt(seg.dataset.endMs   || "0", 10);
    const kStartMs = parseInt(seg.dataset.kStartMs ?? seg.dataset.startMs ?? "0", 10);
    const kEndMs   = parseInt(seg.dataset.kEndMs ?? seg.dataset.endMs ?? "0", 10);
    const session = seg.dataset.session;
    const channel = seg.dataset.channel;
    if (!session) return;

    // In playback-mode hergebruiken we de ingebouwde speler + tijdlijn-playhead
    // uit #playbackTimeline (zie renderPlaybackTimeline()) i.p.v. steeds een
    // nieuwe losse popup te spawnen -- zelfde klik-to-listen, maar nu zichtbaar
    // gekoppeld aan de kanaalbanden en met transcript-highlight tijdens afspelen.
    if (isPlaybackMode) {
      playMixAt(startMs);
      openSegmentDetail(seg); // handmatig geopend: na afhandelen blijft de medewerker hier
      return;
    }

    // Buiten playback-mode (live opnemen, of een net-gestopte sessie die nog
    // niet als opgeslagen sessie geladen is): losse clip-speler, zie hierboven.
    playLiveSegmentAt(session, channel, kStartMs, kEndMs, seg); // eigen WAV: kanaaltijd
  });
}

// Toetsenbord: Enter/spatie op een regel opent het detailvenster; Esc sluit het.
if (liveTranscriptDiv) {
  liveTranscriptDiv.addEventListener("keydown", e => {
    if (!isPlaybackMode) return;
    if (e.key === "Escape" && openDetailId) {
      const id = openDetailId, ch = openDetailCh;
      closeSegmentDetail();
      playbackRowEl(id, ch)?.focus();
      return;
    }
    if ((e.key === "Enter" || e.key === " ") && e.target.classList?.contains("seg-clickable")) {
      e.preventDefault();
      openSegmentDetail(e.target);
    }
  });
}
document.getElementById("aandachtVorige")?.addEventListener("click", () => gotoAandachtspunt(-1));
document.getElementById("aandachtVolgende")?.addEventListener("click", () => gotoAandachtspunt(1));

// Klik op de tijdlijn zelf (niet op een transcriptsegment) -- springt naar
// dat moment (mix van de getoonde kanalen, ongeacht op welke baan geklikt).
const playbackTimelineLanesList = document.getElementById("playbackTimelineLanesList");
if (playbackTimelineLanesList) {
  playbackTimelineLanesList.addEventListener("click", e => {
    const lane = e.target.closest(".playback-timeline-lane");
    if (!lane) return;
    const rect = lane.getBoundingClientRect();
    const frac = rect.width > 0 ? Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width)) : 0;
    const targetMs = Math.round(frac * getPlaybackDurationMs());
    playMixAt(targetMs);
  });
}

// === Vertaling niet-NL tekst (on-demand, zie features/vertaling-niet-nl-tekst.md) ===

// Client-side cache binnen dit paginabezoek -- niet persistent, geen sessionStorage/
// localStorage: een vertaling is een AI-afleiding, geen onderdeel van de autoritatieve
// transcriptie (CLAUDE.md "audio is authoritative"). Alleen bedoeld om een dubbele klik
// op dezelfde regel geen tweede LLM-call te laten kosten.
const translationCache = new Map();

async function handleTranslateClick(iconEl) {
  const seg = iconEl.closest(".seg-clickable");
  if (!seg) return;

  const rawText = iconEl.dataset.rawText || "";
  const channel = seg.dataset.channel || "default";
  const session = seg.dataset.session || currentSessionId || "";
  if (!rawText.trim()) return;

  const existing = seg.querySelector(".seg-translation, .seg-translation-error");
  if (existing) {
    existing.remove();
    return;
  }

  const cacheKey = `${channel}::${rawText}`;
  if (translationCache.has(cacheKey)) {
    insertTranslationLine(seg, translationCache.get(cacheKey));
    return;
  }

  // Laadstatus via een class (spin-animatie op het bestaande icoontje, zie
  // style.css) i.p.v. het icoontje te vervangen -- iconEl bevat nu een
  // <svg>, dus textContent overschrijven zou die weer vervangen door platte
  // tekst.
  iconEl.classList.add("loading");
  try {
    const resp = await fetch("/translate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: rawText, channel_id: channel, session_id: session }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data.translation) {
      insertTranslationLine(seg, null, data.error || "Vertalen mislukt");
      return;
    }
    translationCache.set(cacheKey, data.translation);
    insertTranslationLine(seg, data.translation);
  } catch (err) {
    insertTranslationLine(seg, null, "Vertalen mislukt (verbindingsfout)");
  } finally {
    iconEl.classList.remove("loading");
  }
}

function insertTranslationLine(seg, translation, errorMessage) {
  const existing = seg.querySelector(".seg-translation, .seg-translation-error");
  if (existing) existing.remove();

  // Neutrale "Vertaling"-aanduiding i.p.v. het gekleurde globe-icoon +
  // cursief -- zodat het leest als een rustige vervolgregel van dezelfde
  // spreker, niet als een nieuwe/opvallende gebeurtenis. Nu overal zo (was
  // eerst playback-only, zie .doc-view hierboven -- zelfde reden om dit nu
  // ook op live door te trekken).
  const line = document.createElement("div");
  if (translation) {
    line.className = "seg-translation doc-translation";
    line.innerHTML = `<span class="doc-translation-tag">Vertaling</span>${escapeHtml(translation)}`;
  } else {
    line.className = "seg-translation-error";
    line.innerHTML = `<svg class="icon"><use href="#icon-warning"></use></svg> ${escapeHtml(errorMessage || "Vertalen mislukt")}`;
  }
  seg.appendChild(line);
}

// === Event wiring ===

// #recordButton is hetzelfde element in twee contexten: "Start" in het
// Bediening-tabblad (start meteen op met de al ingestelde kanaalconfiguratie
// -- correct in die context) vs. "Nieuwe opname starten" in de read-only
// sessiesamenvatting tijdens terugluisteren (zie updateRecordButtonUI()).
// Dat laatste moet NIET blind opnemen met een willekeurige oude configuratie
// -- de gebruiker heeft nog niets voor déze nieuwe opname ingesteld. Zelfde
// bestemming als de "Nieuwe opname"-hoofdnavigatie: naar Configuratie, niet
// direct starten.
if (recordButton) {
  recordButton.addEventListener("click", () => {
    if (isViewingStoredSession()) startNewSessionFlow();
    else startRecording();
  });
}

const startFromConfigBtn = document.getElementById("startFromConfigBtn");
if (startFromConfigBtn) {
  startFromConfigBtn.addEventListener("click", async () => {
    await startRecording();
    // Springt na het starten zelf naar Bediening, zodat de live-status en
    // Pauze/Stop meteen zichtbaar zijn i.p.v. dat je handmatig moet wisselen.
    document.querySelector('.tab-btn[data-tab="control"]')?.click();
  });
}
if (pauseButton) pauseButton.addEventListener("click", togglePause);
if (stopButton) stopButton.addEventListener("click", confirmAndStop);
if (refreshButton) refreshButton.addEventListener("click", refreshTranscript);
if (refreshPlaybackButton) refreshPlaybackButton.addEventListener("click", refreshTranscript);
if (gehoorverslagButton) gehoorverslagButton.addEventListener("click", downloadGehoorverslag);

// Een lopende opname mag niet ongemerkt buiten beeld raken: de WebSocket-
// verbindingen zijn onafhankelijk van welke view zichtbaar is, dus wegnavigeren
// stopt de opname NIET -- maar Pauze/Stop zijn dan niet meer bereikbaar zonder
// terug te navigeren. Risicovol tijdens een gehoor, dus expliciete bevestiging
// i.p.v. stilzwijgend wegklikken (zelfde confirm()-patroon als confirmAndStop()).
function confirmLeaveActiveRecording() {
  if (!isRecording) return true;
  return confirm(
    "Er loopt nog een actieve opname.\n\n" +
    "Wegnavigeren stopt de opname niet, maar Pauze/Stop zijn dan niet meer " +
    "in beeld totdat je terugkeert naar de werkomgeving.\n\nToch doorgaan?"
  );
}

// Gedeeld door de hero-knop op Werkoverzicht en de "Nieuwe opname"-navitem.
function startNewSessionFlow() {
  if (!confirmLeaveActiveRecording()) return;
  resetSessionRefs();

  // Kwam je hier vanuit "Sessie terugluisteren" (isPlaybackMode nog true),
  // dan moet het hoofdpaneel eerst terug naar de live-weergave voordat we
  // naar Configuratie schakelen -- anders bleven titel/subtitel, Ververs
  // Transcriptie/Genereer gehoorverslag, de tijdlijn en de oude transcript-
  // regels van de bekeken sessie zichtbaar staan, én bleef de tab-bar zelf
  // verborgen (die wordt tijdens terugluisteren bewust weggehaald, zie
  // updateLiveVsPlaybackUI()). isRecording is hier altijd al false (anders
  // was confirmLeaveActiveRecording() hierboven al gestopt), dus dit start
  // geen opname en verstoort er ook geen.
  isPlaybackMode = false;
  hidePlaybackChannelFilter();
  hidePlaybackTimeline();
  hideLiveClipPlayer();
  updateRefreshPlaybackButtonUI();
  updateLiveVsPlaybackUI();
  if (liveTranscriptDiv) {
    liveTranscriptDiv.classList.remove("doc-view");
    liveTranscriptDiv.innerHTML = `<div class="empty-state">
      <svg class="icon empty-state-icon"><use href="#icon-mic"></use></svg>
      <p class="empty-state-title">Klaar voor een nieuwe opname</p>
      <p class="empty-state-subtitle">Configureer de audiokanalen en start de opname.</p>
    </div>`;
  }

  showWorkspace();
  document.querySelectorAll('.app-nav-item[data-view="new"]').forEach(b => b.classList.add("active"));
  document.querySelector('.tab-btn[data-tab="config"]')?.click();
}

if (newSessionBtn) newSessionBtn.addEventListener("click", startNewSessionFlow);

// Hoofdnavigatie: Werkoverzicht/Sessies wisselen binnen de startpagina (geen
// nieuwe fetch nodig, zie setLandingView()); "Nieuwe opname" gaat naar de
// werkomgeving. Vervangt de vorige losse "◄ Overzicht"-knop -- die had geen
// functie meer nu de navigatie er is.
document.querySelectorAll(".app-nav-item[data-view]").forEach(btn => {
  btn.addEventListener("click", () => {
    const view = btn.dataset.view;
    if (view === "new") { startNewSessionFlow(); return; }
    if (!confirmLeaveActiveRecording()) return;
    showLandingPage();
    setLandingView(view);
  });
});

const viewAllSessionsBtn = document.getElementById("viewAllSessionsBtn");
if (viewAllSessionsBtn) {
  viewAllSessionsBtn.addEventListener("click", () => {
    document.querySelector('.app-nav-item[data-view="sessions"]')?.click();
  });
}

if (landingSearchInput) {
  landingSearchInput.addEventListener("input", () => {
    landingPageIndex = 0;
    renderLandingList();
  });
}

document.querySelectorAll(".landing-filter").forEach(btn => {
  btn.addEventListener("click", () => applyLandingFilter(btn.dataset.filter));
});

const landingSortSelect = document.getElementById("landingSortSelect");
if (landingSortSelect) {
  landingSortSelect.addEventListener("change", () => {
    landingSortMode = landingSortSelect.value;
    landingPageIndex = 0;
    renderLandingList();
  });
}

const addChannelBtn = document.getElementById("addChannelBtn");
if (addChannelBtn) addChannelBtn.addEventListener("click", addChannelConfig);

const crossGateToggle = document.getElementById("crossGateToggle");
if (crossGateToggle) {
  crossGateToggle.addEventListener("change", () => {
    crossGateEnabled = crossGateToggle.checked;
    saveCrossGateEnabled();
  });
}

// === Init ===

function initWebsocketUrl() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host || "localhost:8000"}/ws`;
}

// Alleen kijken, niet vragen: de vraag om toestemming komt pas bij Configuratie.
function volgMicrofoons() {
  refreshMicrophoneList();
  // aansluiten of losmaken tijdens het instellen, en toestemming die later wordt gegeven
  navigator.mediaDevices?.addEventListener?.("devicechange", refreshMicrophoneList);
  navigator.permissions?.query?.({ name: "microphone" }).then(perm => {
    perm.onchange = () => {
      if (perm.state === "granted") vraagMicrofoonToestemming();
    };
  }).catch(() => {});
}

loadChannelConfigs();
loadCrossGateEnabled();
if (crossGateToggle) crossGateToggle.checked = crossGateEnabled;
initTabs();
renderChannelConfigs();
volgMicrofoons();
updateRecordButtonUI();
updateHint();
setConnectionStatus(0, channelConfigs.length);
setAsrStatus("Wachten op opname");

// Startpagina is de landingsplek i.p.v. direct het live-scherm (index.html
// toont #landingPage al zichtbaar / .app-main al hidden by default -- dit
// vult 'm alleen met data, wisselt geen zichtbaarheid).
loadLandingData();


// =====================================================================
// === Correctielaag en vaststellen (whisperlivekit/corrections.py) ===
// =====================================================================
// Besluiten 2026-12-06: een correctie is een aparte laag (het machinetranscript
// blijft), alleen t.o.v. de AUDIO -- niet om zinnen mooier te maken voor het verslag.
// Vaststellen = versie N, bevroren met hashes; heropenen met verplichte reden.
// Alleen de hoormedewerker; de server dwingt alles af, de UI verbergt alleen knoppen.

// Tijd van een regel in het terugluisterscherm: start_ms/end_ms = sessietijd (volgorde, label,
// banen, meelezen), k_start_ms/k_end_ms = kanaaltijd (fragment uit de eigen WAV). Zonder
// tijdlijn (oude opname) zijn ze gelijk.
function tijdVelden(seg) {
  const k0 = seg.start_ms || 0, k1 = seg.end_ms || 0;
  const s0 = Number.isFinite(seg.sessie_start_ms) ? seg.sessie_start_ms : k0;
  const s1 = Number.isFinite(seg.sessie_end_ms) ? seg.sessie_end_ms : k1;
  return {
    start_ms: Math.round(s0), end_ms: Math.round(s1), k_start_ms: k0, k_end_ms: k1,
    tijd_onbekend: !!seg.tijd_onbekend,
    // 'ca.' bij een onzekerheid van een seconde of meer, of alleen de systeemklok
    tijd_ca: (seg.tijd_onzekerheid_ms || 0) >= 1000 || seg.tijd_bron === "systeemklok",
    tijd_onzekerheid_ms: seg.tijd_onzekerheid_ms ?? null,
  };
}

function correctionFields(seg) {
  const c = seg.correction || null;
  return {
    correction: c,
    text_corrected: (c && c.status === "toegepast") ? (seg.text_corrected ?? null) : null,
    // afgeleid door de server (segment_status.py): aandachtspunt, beoordeling, uitleg, vinkje
    status: seg.status || null,
    kwaliteit: seg.kwaliteit || null,
  };
}

// === Aandachtspunten: één teller met vorige/volgende (status komt van de server) ===
let openDetailId = null;        // regel waarvan het detailvenster open is (id + kanaal)
let openDetailCh = null;
let detailViaNavigatie = false; // geopend via ‹ ›: na afhandelen door naar het volgende punt

function allPlaybackItems() {
  return playbackLines.flatMap(l => playbackSentenceMap.get(l.id) || [l]);
}

function aandachtspunten() {
  return allPlaybackItems().filter(l => l.status?.aandachtspunt)
    .sort((a, b) => getStartMs(a) - getStartMs(b));
}

// Spring naar het vorige/volgende open aandachtspunt (dir = +1 / -1), vanaf de open regel.
function gotoAandachtspunt(dir) {
  const els = [...(liveTranscriptDiv?.querySelectorAll(".seg-aandacht") || [])];
  if (!els.length) {
    if (aandachtspunten().length) alert("Zet alle sprekers aan om de aandachtspunten te zien.");
    return;
  }
  const cur = openDetailId ? els.findIndex(e => e.dataset.id === openDetailId && e.dataset.channel === openDetailCh) : -1;
  let i;
  if (cur >= 0) i = (cur + dir + els.length) % els.length;
  else {
    const fromMs = openDetailId ? (getStartMs(findPlaybackLine(openDetailId, openDetailCh) || {}) || 0) : -1;
    i = dir > 0 ? els.findIndex(e => Number(e.dataset.startMs) > fromMs) : -1;
    if (dir < 0) { for (let j = els.length - 1; j >= 0; j--) if (Number(els[j].dataset.startMs) < fromMs) { i = j; break; } }
    if (i < 0) i = dir > 0 ? 0 : els.length - 1;
  }
  openSegmentDetail(els[i], { viaNavigatie: true });
}

// Na een afgehandeld punt: via de navigatie door naar het volgende open punt; anders
// blijft de medewerker op dezelfde regel.
function naAfhandelen(lineId, ch) {
  if (!detailViaNavigatie) return;
  if (findPlaybackLine(lineId, ch)?.status?.aandacht_context) return; // nog een voorstel op deze regel: blijven staan
  const open = aandachtspunten();
  if (!open.length) { closeSegmentDetail(); return; }
  const ms = getStartMs(findPlaybackLine(lineId, ch) || {}) || 0;
  const next = open.find(l => getStartMs(l) > ms) || open[0];
  const el = playbackRowEl(next.id, next.channelId);
  if (el) openSegmentDetail(el, { viaNavigatie: true });
}

function canCorrect() {
  return hasPerm("transcript.correct") && playbackVaststelling?.status !== "vastgesteld";
}

// Een segment-id (refresh_<start_ms>) is alleen PER KANAAL uniek: twee sprekers die op
// dezelfde milliseconde beginnen hebben hetzelfde id. Daarom altijd op id + kanaal zoeken.
function findPlaybackLine(id, ch) {
  for (const l of playbackLines) {
    if (ch && l.channelId !== ch) continue;
    if (l.id === id) return l;
    const sents = playbackSentenceMap.get(l.id);
    if (sents) { const s = sents.find(x => x.id === id); if (s) return s; }
  }
  return null;
}

function playbackRowEl(id, ch) {
  if (!liveTranscriptDiv || !id) return null;
  return liveTranscriptDiv.querySelector(
    `.seg-clickable[data-id="${CSS.escape(id)}"]${ch ? `[data-channel="${CSS.escape(ch)}"]` : ""}`);
}

// --- dialoog ---
function showModal(title, bodyHtml, buttons) {
  const modal = document.getElementById("triviasModal");
  document.getElementById("triviasModalTitle").textContent = title;
  document.getElementById("triviasModalBody").innerHTML = bodyHtml;
  const btnBox = document.getElementById("triviasModalButtons");
  btnBox.innerHTML = "";
  const close = () => modal.classList.add("hidden");
  for (const b of buttons) {
    const el = document.createElement("button");
    el.type = "button";
    el.className = "refresh-button" + (b.primary ? "" : " button-secondary");
    el.textContent = b.label;
    el.addEventListener("click", async () => {
      if (!b.onClick) { close(); return; }
      el.disabled = true;
      try { if ((await b.onClick()) !== false) close(); } finally { el.disabled = false; }
    });
    btnBox.appendChild(el);
  }
  modal.classList.remove("hidden");
  return close;
}

async function postJson(url, body) {
  const res = await fetch(url, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  let data = {};
  try { data = await res.json(); } catch {}
  return { ok: res.ok, status: res.status, data };
}

// Correcties/status opnieuw ophalen zonder de terugluisterstand (kanalen, audio) te resetten.
async function reloadPlaybackCorrections() {
  if (!currentSessionId) return;
  const res = await fetch(`/sessions/${encodeURIComponent(currentSessionId)}/transcript?channel_id=all`);
  if (!res.ok) return;
  const data = await res.json();
  playbackVaststelling = data.vaststelling || {};
  playbackUnmatchedCorrections = data.unmatched_corrections || [];
  playbackRefreshStatus = data.refresh_status || null;
  if (playbackGehoorverslagVerouderd !== !!data.gehoorverslag_verouderd) {
    playbackGehoorverslagVerouderd = !!data.gehoorverslag_verouderd;
    const cardsEl = document.getElementById("sessionInfoCards");
    if (cardsEl && isPlaybackMode) cardsEl.innerHTML = buildSessionInfoCardsHTML();
  }
  let missing = false;
  // Verandert de tekst van de open regel zonder dat de medewerker zelf iets deed (bv. een afgeronde
  // contextanalyse), dan zegt het detailvenster dat -- de tekst verspringt nooit ongemerkt.
  const openLine = openDetailId ? findPlaybackLine(openDetailId, openDetailCh) : null;
  const openTekstVoor = openLine ? getoondeTekst(openLine) : null;
  for (const seg of (data.segments || [])) {
    const line = findPlaybackLine(seg.id, seg.channel_id || "default");
    if (!line) { missing = true; continue; }
    Object.assign(line, correctionFields(seg));
  }
  if (missing) { await loadSessionTranscript(currentSessionId); return; } // transcript intussen ververst
  detailIntussenAangepast = !eigenWijziging && !!openLine && openTekstVoor !== getoondeTekst(openLine);
  eigenWijziging = false;
  renderPlaybackFiltered();
  detailIntussenAangepast = false;
  updateRefreshPlaybackButtonUI();
  laadTolkStand(); // een correctie maakt een eerdere vertaalvergelijking verouderd
  laadContextStand();
}

// Wat er op een regel getoond wordt: menselijke correctie > automatische contextcorrectie > machinetekst.
function getoondeTekst(line) {
  const applied = line?.correction?.status === "toegepast";
  return ((applied ? line.text_corrected : null) ?? line?.status?.context_auto?.tekst ?? (line?.text || "")).trim();
}
let eigenWijziging = false;          // de volgende herlading komt door een handeling van de medewerker zelf
let detailIntussenAangepast = false; // tijdens het opnieuw tekenen: de open regel veranderde buiten de medewerker om

// --- corrigeren ---
const FRAGMENT_MARGIN_MS = 250;
let editorFragmentAudio = null;
let editorFragmentButton = null;

const AFSPELEN_LABEL = "▶ Afspelen";

function stopEditorFragment() {
  if (editorFragmentAudio) { editorFragmentAudio.pause(); editorFragmentAudio = null; }
  if (editorFragmentButton) { editorFragmentButton.textContent = AFSPELEN_LABEL; editorFragmentButton = null; }
}

// Eén stuk afspelen en dan stoppen; nog een klik op de knop stopt ook.
function speelFragment(knop, url) {
  const zelfde = editorFragmentButton === knop;
  stopEditorFragment();
  if (zelfde) return;
  document.getElementById("playbackAudioPlayer")?.pause();
  const audio = new Audio(url);
  const klaar = () => { if (editorFragmentAudio === audio) stopEditorFragment(); };
  editorFragmentAudio = audio;
  editorFragmentButton = knop;
  knop.textContent = "■ Stop";
  audio.addEventListener("ended", klaar);
  audio.addEventListener("error", klaar);
  audio.play().catch(klaar);
}

// Vertalen kan bij elke daarvoor in aanmerking komende definitieve regel, los van de
// automatische controle. Niet: live/voorlopig, markering, "geen spraak", onderbreking, en de
// kanalen die per ontwerp Nederlands zijn (medewerker, advocaat).
function isTranslatable(item, roleId, isNoSpeech) {
  if (currentUser?.vertalen === false) return false; // vertalen staat op deze server niet aan: geen knop die niets doet
  if (!item || isNoSpeech || roleId === "employee" || roleId === "lawyer") return false;
  if ((item.state || "FINAL").toUpperCase() === "LIVE" || String(item.id || "").startsWith("gap_")) return false;
  if (isPlaybackMode) return !!item.status?.definitief && !item.status?.markering;
  const v = item.verwerking || {};
  return (v.stap === "batch" || v.stap === "ververs") && v.herkomst_tekst !== "markering";
}

const VERWERKING_TEKST = {
  ververs: "Definitief transcript (Ververs)", batch: "Tijdens het gehoor (batch)",
  live_afgerond: "Alleen live-herkenning", live_voorlopig: "Live, voorlopig",
};
const HERKOMST_TEKST = { ververs: "herkende tekst", batch: "herkende tekst", live: "live-tekst",
  markering: "vervangen door een markering" };

function closeSegmentDetail() {
  stopEditorFragment();
  liveTranscriptDiv?.querySelectorAll(".seg-detail").forEach(d => d.remove());
  liveTranscriptDiv?.querySelectorAll(".seg-detail-open").forEach(d => d.classList.remove("seg-detail-open"));
  openDetailId = null;
  openDetailCh = null;
  detailViaNavigatie = false;
}

// Na een nieuwe weergave (bv. na een correctie) het open detailvenster terugzetten.
function restoreSegmentDetail() {
  if (!isPlaybackMode || !openDetailId) return;
  const el = playbackRowEl(openDetailId, openDetailCh);
  if (!el) { openDetailId = null; openDetailCh = null; detailViaNavigatie = false; return; }
  buildSegmentDetail(el, findPlaybackLine(openDetailId, openDetailCh), {});
}

// Het detailvenster: onder de regel, in het transcript zelf (geen extra dialoog). Afspelen,
// Tekst klopt, Corrigeren, Geen spraak, Vertalen; technische details ingeklapt.
// Openen of beluisteren levert NOOIT een vinkje op: alleen een expliciete handeling.
function openSegmentDetail(segEl, { viaNavigatie = false, editor = false } = {}) {
  if (!segEl || !isPlaybackMode) return;
  const line = findPlaybackLine(segEl.dataset.id, segEl.dataset.channel);
  if (!line) return;
  const alOpen = openDetailId === line.id && openDetailCh === line.channelId && segEl.querySelector(".seg-detail");
  if (!alOpen) {
    closeSegmentDetail();
    openDetailId = line.id;
    openDetailCh = line.channelId;
    buildSegmentDetail(segEl, line, { editor });
  } else if (editor) {
    segEl.querySelector(".seg-detail [data-act=edit]")?.click();
  }
  detailViaNavigatie = viaNavigatie;
  if (viaNavigatie) {
    segEl.scrollIntoView({ block: "center" });
    playMixAt(getStartMs(line));
    segEl.querySelector(".seg-detail button")?.focus({ preventScroll: true });
  }
}

function buildSegmentDetail(segEl, line, { editor = false }) {
  if (!segEl || !line) return;
  segEl.querySelector(".seg-detail")?.remove();
  segEl.classList.add("seg-detail-open");
  const st = line.status || {};
  const corr = line.correction || null;
  const applied = corr?.status === "toegepast";
  const isNoSpeech = applied && corr.kind === "geen_spraak";
  const current = getoondeTekst(line);
  const machineTekst = (line.text || "").trim();
  const roleId = channelIdToRoleId(line.channelId);
  const isGap = String(line.id || "").startsWith("gap_");
  const kan = canCorrect() && !isGap;

  let statusHtml = "";
  const ctxVoorstellen = st.context?.voorstellen || [];
  const ctxOpen = ctxVoorstellen.filter(v => v.status === "open");
  const ctxGenegeerd = ctxOpen.length ? [] : ctxVoorstellen.filter(v => v.status === "genegeerd");
  const ctxOvergenomen = ctxVoorstellen.some(v => v.status === "overgenomen");
  const ctxAuto = st.context_auto ? ctxVoorstellen.filter(v => v.status === "automatisch") : [];
  const ctxTerug = ctxVoorstellen.filter(v => v.status === "teruggedraaid");
  if (st.aandachtspunt && st.uitleg && st.aandacht_technisch !== false) {
    statusHtml = `<div class="seg-detail-status aandacht">${escapeHtml(st.uitleg)}</div>`;
  } else if (st.vinkje) {
    const wat = st.beoordeling === "akkoord" ? "Beluisterd en akkoord" : isNoSpeech ? "Gecorrigeerd: geen spraak"
      : ctxOvergenomen ? "Gecorrigeerd (voorstel overgenomen)" : "Gecorrigeerd";
    statusHtml = `<div class="seg-detail-status">${wat}${st.beoordeeld_door ? ` · ${escapeHtml(st.beoordeeld_door)}` : ""}${st.beoordeeld_op ? ` · ${escapeHtml(formatIso(st.beoordeeld_op))}` : ""}</div>`;
  }

  const knoppen = [
    `<button type="button" class="refresh-button button-secondary" data-act="listen" title="Alleen dit stuk, alleen de microfoon van deze spreker">${AFSPELEN_LABEL}</button>`,
    kan && (st.beoordeling === "niet_beoordeeld" || st.beoordeling === "conflict") && !st.markering && !isNoSpeech
      ? `<button type="button" class="refresh-button button-secondary" data-act="confirm" title="Beluisterd: de tekst klopt">Tekst klopt</button>` : "",
    kan && !ctxOpen.length ? `<button type="button" class="refresh-button button-secondary" data-act="edit">Corrigeren</button>` : "",
    kan && !isNoSpeech ? `<button type="button" class="refresh-button button-secondary" data-act="nospeech" title="Hier is niets gezegd: de regel komt niet in het verslag, wel in de correctiebijlage">Geen spraak</button>` : "",
    isTranslatable(line, roleId, isNoSpeech)
      ? `<button type="button" class="refresh-button button-secondary seg-translate" data-raw-text="${escapeHtml(current)}">Vertalen</button>` : "",
    corr?.status === "conflict" ? `<button type="button" class="refresh-button button-secondary" data-act="conflict">Conflict bekijken</button>` : "",
    applied ? `<button type="button" class="refresh-button button-secondary" data-act="history">Geschiedenis</button>` : "",
  ].join("");

  const v = line.verwerking || {};
  const k = line.kwaliteit || null;
  const kwal = st.kwaliteit === "aandacht" ? `aandacht (${escapeHtml(st.kwaliteit_reden || "")})`
    : st.kwaliteit === "geen_bijzonderheden" ? "geen bijzonderheden" : "onbekend (niet automatisch gecontroleerd)";
  const beo = { niet_beoordeeld: "niet beoordeeld", akkoord: "akkoord", gecorrigeerd: "gecorrigeerd", conflict: "conflict" }[st.beoordeling] || "niet beoordeeld";
  const tech = `
    <details class="seg-detail-tech"><summary>Technische details</summary><dl>
      <dt>Verwerking</dt><dd>${escapeHtml(VERWERKING_TEKST[v.stap] || v.stap || "onbekend")}${v.herkomst_tekst ? `, ${escapeHtml(HERKOMST_TEKST[v.herkomst_tekst] || v.herkomst_tekst)}` : ""}</dd>
      <dt>Automatische controle</dt><dd>${kwal}${k?.regels_versie ? ` · regels ${escapeHtml(k.regels_versie)}` : ""}${st.uitleg && !st.aandachtspunt ? ` · ${escapeHtml(st.uitleg)}` : ""}</dd>
      <dt>Menselijke beoordeling</dt><dd>${beo}</dd>
      ${v.run_id ? `<dt>Run</dt><dd>${escapeHtml(v.run_id)}</dd>` : ""}
      ${contextTechHtml(st.context)}
      <dt>Fragment</dt><dd>${escapeHtml(line.channelId || "")} · ${formatMs(line.k_start_ms ?? line.start_ms ?? 0)}–${formatMs(line.k_end_ms ?? line.end_ms ?? 0)} (kanaaltijd)</dd>
    </dl></details>`;

  const panel = document.createElement("div");
  panel.className = "seg-detail";
  panel.setAttribute("role", "region");
  panel.setAttribute("aria-label", "Details van deze regel");
  const ctxHtml = (detailIntussenAangepast ? `<div class="seg-detail-status aandacht">Deze regel is intussen aangepast.</div>` : "")
    + (ctxAuto.length ? contextAutoHtml(st.context_auto, ctxAuto, machineTekst, kan) : "")
    + ctxOpen.map(cv => contextVoorstelHtml(cv, applied ? current : machineTekst, kan)).join("")
    + ctxTerug.slice(0, 1).map(cv => `<div class="seg-detail-status">Automatische aanpassing teruggedraaid${kan && cv.besluit_event_id
      ? ` · <button type="button" class="link-button" data-ctx-undo="${escapeHtml(cv.besluit_event_id)}">Opnieuw toepassen</button>` : ""}</div>`).join("")
    + ctxGenegeerd.map(cv => `<div class="seg-detail-status">Voorstel genegeerd${kan && cv.besluit_event_id
      ? ` · <button type="button" class="link-button" data-ctx-undo="${escapeHtml(cv.besluit_event_id)}">Weer tonen</button>` : ""}</div>`).join("");
  panel.innerHTML = `
    ${ctxHtml}
    ${statusHtml}
    <div class="seg-detail-acties">${knoppen}
      <button type="button" class="seg-detail-close" data-act="close" title="Sluiten (Esc)" aria-label="Sluiten">×</button></div>
    <div class="seg-editor hidden">
      <textarea aria-label="Verbeterde tekst">${escapeHtml(current)}</textarea>
      <input type="text" placeholder="Toelichting (optioneel), bv. 'getal verkeerd verstaan' of 'deur'" aria-label="Toelichting">
      <div class="seg-editor-row">
        <button type="button" class="refresh-button" data-act="save">Opslaan</button>
        <button type="button" class="refresh-button button-secondary" data-act="cancel">Annuleren</button>
        <span class="seg-editor-hint">Corrigeer alleen wat er volgens de audio gezegd is.</span>
      </div>
    </div>
    <div class="seg-editor-error"></div>
    ${tech}`;
  segEl.appendChild(panel);

  const errEl = panel.querySelector(".seg-editor-error");
  const ed = panel.querySelector(".seg-editor");
  const ta = ed.querySelector("textarea");
  const on = (act, fn) => panel.querySelector(`[data-act=${act}]`)?.addEventListener("click", fn);

  on("close", () => { closeSegmentDetail(); playbackRowEl(line.id, line.channelId)?.focus(); });
  // Afspelen: alleen DIT stuk, alleen het kanaal van deze spreker (de tekst wordt tegen diens
  // microfoon getoetst), met wat marge -- en dan stoppen (user 2026-12-06).
  const listenBtn = panel.querySelector("[data-act=listen]");
  on("listen", () => {
    const k0 = line.k_start_ms ?? line.start_ms ?? 0, k1 = line.k_end_ms ?? line.end_ms ?? k0;
    speelFragment(listenBtn, `/audio/${encodeURIComponent(currentSessionId)}/${encodeURIComponent(line.channelId)}?start_ms=${Math.max(0, k0 - FRAGMENT_MARGIN_MS)}&end_ms=${(k1 || k0) + FRAGMENT_MARGIN_MS}`);
  });
  const openEditor = () => { ed.classList.remove("hidden"); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); };
  on("edit", openEditor);
  on("cancel", () => { ed.classList.add("hidden"); ta.value = current; errEl.textContent = ""; ctxZelf = null; });
  on("conflict", () => showConflictDialog(corr, line));
  on("history", () => showCorrectionDetails(segEl));

  let ctxZelf = null; // "Zelf corrigeren" vanuit een contextvoorstel: de verwijzing gaat mee
  const submit = async (newText, kind, ctx = null) => {
    const ref = ctx || (ctxZelf && kind === null ? { contextvoorstel_id: ctxZelf, besluit: "zelf_gecorrigeerd" } : {});
    eigenWijziging = true;
    const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/corrections`, {
      channel_id: line.channelId, segment_id: line.id, expected_text: current,
      new_text: newText, reason: ed.querySelector("input").value.trim() || null, kind, ...ref,
    });
    if (!r.ok) {
      errEl.textContent = r.data.error || `Opslaan mislukt (HTTP ${r.status})`;
      if (r.status === 409 && r.data.current_text !== undefined) errEl.textContent += ` Huidige tekst: "${r.data.current_text}"`;
      if (r.status === 409 && ctx) await reloadPlaybackCorrections(); // voorstel achterhaald: actuele stand tonen
      return;
    }
    stopEditorFragment();
    await reloadPlaybackCorrections();
    naAfhandelen(line.id, line.channelId);
  };
  on("save", () => {
    const newText = ta.value.trim();
    if (!newText) { errEl.textContent = "De tekst mag niet leeg zijn. Is er niets gezegd, kies dan \"Geen spraak\"."; return; }
    if (newText === current) { ed.classList.add("hidden"); return; }
    return submit(newText, null);
  });
  on("nospeech", () => submit("", "geen_spraak"));
  // Contextvoorstel: niets hiervan is verplicht. Overnemen = één klik (alleen niet-kritiek); negeren sluit
  // alleen het contextpunt (geen akkoord); zelf corrigeren opent de editor met de HUIDIGE tekst.
  panel.querySelectorAll("[data-ctx]").forEach(btn => btn.addEventListener("click", async () => {
    const cv = ctxOpen.find(x => x.voorstel_id === btn.dataset.vid);
    if (!cv) return;
    if (btn.dataset.ctx === "overnemen") {
      return submit(cv.overname_tekst, null, { contextvoorstel_id: cv.voorstel_id, besluit: "overgenomen" });
    }
    if (btn.dataset.ctx === "zelf") { ctxZelf = cv.voorstel_id; ta.value = current; openEditor(); return; }
    eigenWijziging = true;
    const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/context/${encodeURIComponent(cv.voorstel_id)}/negeren`);
    if (!r.ok) { errEl.textContent = r.data.error || `Mislukt (HTTP ${r.status})`; if (r.status === 409) await reloadPlaybackCorrections(); return; }
    stopEditorFragment();
    await reloadPlaybackCorrections();
    naAfhandelen(line.id, line.channelId);
  }));
  panel.querySelector("[data-ctx-terug]")?.addEventListener("click", async ev => {
    eigenWijziging = true;
    const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/context/${encodeURIComponent(ev.currentTarget.dataset.ctxTerug)}/terugdraaien`,
      { expected_text: current });
    if (!r.ok) { errEl.textContent = r.data.error || `Mislukt (HTTP ${r.status})`; if (r.status === 409) await reloadPlaybackCorrections(); return; }
    stopEditorFragment();
    await reloadPlaybackCorrections();
  });
  panel.querySelectorAll("[data-ctx-undo]").forEach(btn => btn.addEventListener("click", async () => {
    eigenWijziging = true;
    const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/corrections/${encodeURIComponent(btn.dataset.ctxUndo)}/undo`);
    if (!r.ok) { errEl.textContent = r.data.error || "Mislukt"; return; }
    await reloadPlaybackCorrections();
  }));
  on("confirm", () => submit(current, "akkoord"));
  ta.addEventListener("keydown", ev => {
    if (ev.key === "Escape") { ev.stopPropagation(); panel.querySelector("[data-act=cancel]").click(); }
    if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) panel.querySelector("[data-act=save]").click();
  });
  if (editor) openEditor();
}

// --- contextcontrole (whisperlivekit/contextcontrole.py) ---
// Een contextvoorstel is altijd een hypothese. Geen scores, geen iconen per regel; alleen in het
// detailvenster van een regel die al een aandachtspunt is. Kritiek: 'Mogelijk gezegd', geen één klik.
function markeerStuk(tekst, van, tot) {
  return `${escapeHtml(tekst.slice(0, van))}<mark>${escapeHtml(tekst.slice(van, tot))}</mark>${escapeHtml(tekst.slice(tot))}`;
}

function contextVoorstelHtml(cv, current, kan) {
  const s = cv.stuk || {};
  const klopt = Number.isInteger(s.van) && current.slice(s.van, s.tot) === s.tekst;
  const herkend = klopt ? markeerStuk(current, s.van, s.tot) : escapeHtml(current);
  const alt = cv.overname_tekst || cv.mogelijk_tekst || null;
  const altKlopt = alt && klopt && alt.slice(s.van, s.van + (cv.voorstel || "").length) === cv.voorstel;
  const altHtml = !alt ? "" : altKlopt ? markeerStuk(alt, s.van, s.van + cv.voorstel.length) : escapeHtml(alt);
  const toelichting = cv.categorie === "kritiek" || cv.categorie === "signalering"
    ? `<div class="ctx-uitleg">${escapeHtml(cv.uitleg || "")}</div>` : "";
  const knop = (act, label, extra = "") =>
    `<button type="button" class="refresh-button button-secondary" data-ctx="${act}" data-vid="${escapeHtml(cv.voorstel_id)}"${extra}>${label}</button>`;
  return `<div class="ctx-voorstel ctx-${escapeHtml(cv.categorie)}">
    <div class="ctx-kop">${escapeHtml(cv.kop || "Mogelijke herkenningsfout")}</div>${toelichting}
    <div class="ctx-regel"><span class="ctx-label">Herkend:</span> <span>${herkend}</span></div>
    ${alt ? `<div class="ctx-regel"><span class="ctx-label">${cv.overneembaar ? "Voorstel:" : "Mogelijk gezegd:"}</span> <span>${altHtml}</span></div>` : ""}
    ${kan ? `<div class="ctx-acties">${cv.overneembaar && cv.overname_tekst ? knop("overnemen", "Overnemen", ' title="Neem deze tekst over als correctie"') : ""}${knop("negeren", "Negeren", ' title="Dit voorstel niet meer tonen. Dit is geen akkoord op de tekst."')}${knop("zelf", "Zelf corrigeren")}</div>` : ""}
  </div>`;
}

// Automatisch aangepast op basis van de context (modus automatisch): herkend en aangepast, en terugdraaien.
// Geen icoon in de lijst; alleen hier, in het detailvenster dat de medewerker zelf opent.
function contextAutoHtml(auto, voorstellen, machine, kan) {
  const vs = [...voorstellen].sort((a, b) => (a.stuk?.van ?? 0) - (b.stuk?.van ?? 0));
  const klopt = vs.every(v => Number.isInteger(v.stuk?.van) && machine.slice(v.stuk.van, v.stuk.tot) === v.stuk.tekst);
  let herkend = "", aangepast = "", pos = 0;
  if (klopt) {
    for (const v of vs) {
      herkend += escapeHtml(machine.slice(pos, v.stuk.van)) + `<mark>${escapeHtml(v.stuk.tekst)}</mark>`;
      aangepast += escapeHtml(machine.slice(pos, v.stuk.van)) + `<mark>${escapeHtml(v.voorstel || "")}</mark>`;
      pos = v.stuk.tot;
    }
    herkend += escapeHtml(machine.slice(pos));
    aangepast += escapeHtml(machine.slice(pos));
  } else {
    herkend = escapeHtml(auto.herkend || machine);
    aangepast = escapeHtml(auto.tekst || "");
  }
  const soort = vs.filter(v => v.categorie === "kritiek").map(v => v.soort_tekst).filter(Boolean)[0];
  const kritiek = auto.kritiek
    ? `<div class="ctx-uitleg">Luister deze passage terug${soort ? ` (aangepast: ${escapeHtml(soort)})` : ""}.</div>` : "";
  return `<div class="ctx-voorstel ctx-auto">
    <div class="ctx-kop">Automatisch aangepast op basis van de context</div>${kritiek}
    <div class="ctx-regel"><span class="ctx-label">Herkend:</span> <span>${herkend}</span></div>
    <div class="ctx-regel"><span class="ctx-label">Aangepast:</span> <span>${aangepast}</span></div>
    ${kan ? `<div class="ctx-acties"><button type="button" class="refresh-button button-secondary" data-ctx-terug="${escapeHtml(vs[0].voorstel_id)}" title="De herkende tekst geldt weer; op deze regel wordt niets meer automatisch aangepast">Terugdraaien</button></div>` : ""}
  </div>`;
}

function contextTechHtml(ctx) {
  if (!ctx) return "";
  const h = ctx.herkomst || {};
  const tm = h.taalmodel || {};
  const statusTekst = { open: "open voorstel", automatisch: "automatisch aangepast", teruggedraaid: "automatische aanpassing teruggedraaid", genegeerd: "genegeerd", overgenomen: "overgenomen",
    zelf_gecorrigeerd: "zelf gecorrigeerd", verouderd: "verouderd", mislukt: "niet gelukt", geen: "geen opmerkingen" }[ctx.status] || ctx.status;
  const vs = (ctx.voorstellen || []).map(v => `${escapeHtml(v.categorie)}${v.soort_tekst ? ` (${escapeHtml(v.soort_tekst)})` : ""}: ${escapeHtml({ open: "open", automatisch: "automatisch toegepast", teruggedraaid: "teruggedraaid", genegeerd: "genegeerd", overgenomen: "overgenomen", zelf_gecorrigeerd: "zelf gecorrigeerd", verouderd: "verouderd" }[v.status] || v.status)}${v.verouderd?.length ? ` -- ${escapeHtml(v.verouderd.join("; "))}` : ""}`).join("<br>");
  const ctxBeurten = h.context ? `${(h.context.voor || []).length} beurt(en) ervoor, ${(h.context.na || []).length} erna (zelfde spreker)` : "";
  return `<dt>Contextcontrole</dt><dd>${escapeHtml(statusTekst)}${vs ? `<br>${vs}` : ""}</dd>
    <dt>Context</dt><dd>${escapeHtml(ctxBeurten || "onbekend")}${h.hergebruikt ? " · eerder antwoord hergebruikt" : ""}</dd>
    <dt>Taalmodel</dt><dd>${escapeHtml([tm.model, tm.revisie, tm.verwerkingswijze].filter(Boolean).join(" · ") || "onbekend")}</dd>
    <dt>Modus</dt><dd>${escapeHtml(ctx.modus === "automatisch" ? "automatisch" : "advies")}</dd>
    <dt>Contextrun</dt><dd>${escapeHtml(h.run_id || "")}${h.prompt_versie ? ` · prompt ${escapeHtml(h.prompt_versie)}` : ""}${h.indeling_versie ? ` · ${escapeHtml(h.indeling_versie)}` : ""}</dd>`;
}

// Voortgang: één regel boven het transcript, die bij scrollen in beeld blijft. Nooit wachten, nooit verplicht.
let contextStand = null;
let contextPoll = null;
let contextGeladen = null; // welke uitkomst staat er op het scherm (run + aantal voorstellen + klaar/bezig)
const contextLoopt = st => !!st && (st.status === "bezig" || st.status === "wachtrij");
const contextUitkomst = st => `${st.run_id}|${st.voorstellen || 0}|${st.status}`;
async function laadContextStand(sessionId = currentSessionId) {
  if (!sessionId) return;
  clearTimeout(contextPoll);
  let st = null, bereikt = false;
  try {
    const res = await fetch(`/sessions/${encodeURIComponent(sessionId)}/context`);
    if (res.ok) { st = await res.json(); bereikt = true; }
  } catch { /* server even niet bereikbaar: hieronder opnieuw proberen als er iets liep */ }
  if (sessionId !== currentSessionId || !isPlaybackMode) return;
  const was = contextStand;
  if (!bereikt && was) {
    if (contextLoopt(was) || was.opnieuw_gepland) contextPoll = setTimeout(() => laadContextStand(sessionId), 3000);
    return;
  }
  contextStand = st;
  renderContextVoortgang();
  if (!st) return;
  if (contextLoopt(st) || st.opnieuw_gepland) contextPoll = setTimeout(() => laadContextStand(sessionId), 3000);
  // Nieuwe voorstellen verschijnen zodra een stuk klaar is, maar niet terwijl de medewerker in het
  // transcript bezig is: dan een volgende keer. Zonder iets nieuws wordt het transcript niet opnieuw getekend.
  // Net geladen transcript: dat klopt al, behalve als er intussen nog stukken klaarkomen (dan één keer nakijken).
  if (!was) { contextGeladen = contextLoopt(st) ? null : contextUitkomst(st); }
  const nieuw = contextUitkomst(st) !== contextGeladen && (st.voorstellen || !contextLoopt(st));
  if (!nieuw) return;
  if (medewerkerBezigInTranscript()) {
    clearTimeout(contextPoll);
    contextPoll = setTimeout(() => laadContextStand(sessionId), 3000);
    return;
  }
  contextGeladen = contextUitkomst(st);
  reloadPlaybackCorrections();
}

// Typen, een fragment beluisteren of tekst selecteren: dan het transcript niet onder de handen vandaan tekenen.
function medewerkerBezigInTranscript() {
  if (liveTranscriptDiv?.querySelector(".seg-detail .seg-editor:not(.hidden)")) return true;
  if (editorFragmentAudio && !editorFragmentAudio.paused && !editorFragmentAudio.ended) return true;
  const sel = window.getSelection?.();
  return !!sel && !sel.isCollapsed && !!liveTranscriptDiv?.contains(sel.anchorNode);
}

function nogOngeveerTekst(s) {
  if (!Number.isFinite(s)) return "";
  const m = Math.max(1, Math.round(s / 60)); // nooit "bijna klaar": de laatste vraag kan ruim een minuut duren
  if (m < 90) return `nog ongeveer ${m} ${m === 1 ? "minuut" : "minuten"}`;
  return `nog ongeveer ${(Math.round(m / 30) / 2).toLocaleString("nl-NL")} uur`;
}

// -> {bezig, kop, rest} of null (niets te melden). open = open voorstellen die nu op het scherm staan.
function contextVoortgangTekst(st, open, automatisch) {
  if (!st || !st.aan) return null;
  const voorstellen = open ? `${open} ${open === 1 ? "voorstel" : "voorstellen"} te bekijken` : "";
  const rij = (...x) => x.filter(Boolean).join(" · ");
  if (contextLoopt(st)) {
    const klaar = st.totaal ? `${st.beoordeeld || 0} van ${st.totaal} stukken klaar` : "";
    if (st.gepauzeerd) return { bezig: false, kop: "Contextcontrole gepauzeerd", rest: rij("gaat verder na de opname of Ververs", klaar, voorstellen) };
    if (st.status === "wachtrij") return { bezig: true, kop: "Contextcontrole begint zo", rest: voorstellen };
    if (st.trigger === "na_correctie") return { bezig: true, kop: "Contextcontrole kijkt opnieuw na een correctie", rest: rij(klaar, voorstellen, nogOngeveerTekst(st.nog_ongeveer_s)) };
    return { bezig: true, kop: "Contextcontrole bezig", rest: rij(klaar, voorstellen, nogOngeveerTekst(st.nog_ongeveer_s)) };
  }
  if (st.status === "mislukt") {
    return { bezig: false, kop: "Contextcontrole niet gelukt", rest: rij(st.fout, st.opnieuw_gepland ? "wordt later vanzelf opnieuw geprobeerd" : "") };
  }
  if (st.status === "klaar") {
    const mislukt = st.mislukt_beurten ? `${st.mislukt_beurten} ${st.mislukt_beurten === 1 ? "stuk" : "stukken"} niet gelukt` : "";
    const auto = automatisch ? `${automatisch} ${automatisch === 1 ? "regel" : "regels"} automatisch aangepast` : "";
    return { bezig: false, kop: "Contextcontrole klaar", rest: rij(voorstellen || (auto ? "" : "geen open voorstellen"), auto, mislukt,
      st.opnieuw_gepland ? "kijkt zo opnieuw na een correctie" : "") };
  }
  return null;
}

function renderContextVoortgang() {
  const el = document.getElementById("contextVoortgang");
  if (!el) return;
  const items = isPlaybackMode && currentSessionId ? allPlaybackItems() : [];
  const open = items.reduce((n, l) => n + (l.status?.context?.voorstellen || []).filter(v => v.status === "open").length, 0);
  const t = isPlaybackMode && currentSessionId && playbackVaststelling?.status !== "vastgesteld"
    ? contextVoortgangTekst(contextStand, open, items.filter(l => l.status?.context_auto).length) : null;
  el.classList.toggle("hidden", !t);
  el.classList.toggle("bezig", !!t?.bezig);
  const html = t ? `${t.bezig ? '<span class="context-draaier" aria-hidden="true"></span>' : ""}<strong>${escapeHtml(t.kop)}</strong>${t.rest ? `<span>${escapeHtml(t.rest)}</span>` : ""}` : "";
  if (el.dataset.html !== html) { el.dataset.html = html; el.innerHTML = html; el.title = t?.rest || ""; } // de draaier niet telkens opnieuw starten
}

// Wat een correctie inhoudt, als leesbare tekst (geschiedenis en conflicten).
function correctionResultText(c) {
  return c.kind === "geen_spraak" ? "[geen spraak]" : c.kind === "akkoord" ? "[beluisterd, akkoord]" : (c.new_text || "");
}

// --- geschiedenis / conflict ---
async function showCorrectionDetails(segEl) {
  const line = segEl && findPlaybackLine(segEl.dataset.id, segEl.dataset.channel);
  const corr = line?.correction;
  if (!corr) return;
  if (corr.status === "conflict") { showConflictDialog(corr, line); return; }
  const res = await fetch(`/sessions/${encodeURIComponent(currentSessionId)}/corrections`);
  const events = res.ok ? (await res.json()).events || [] : [];
  const chain = new Set(corr.chain || [corr.event_id]);
  const items = events.filter(e => chain.has(e.event_id) || chain.has(e.target)).map(e => e.type === "undo"
    ? `<li class="undo"><div class="meta">${escapeHtml(e.user || "")} · ${escapeHtml(formatIso(e.ts))}</div>Ongedaan gemaakt</li>`
    : `<li><div class="meta">${escapeHtml(e.user || "")} · ${escapeHtml(formatIso(e.ts))}</div>
         <div><span class="corr-old">${escapeHtml(e.original_text || "")}</span></div>
         <div>${escapeHtml(correctionResultText(e))}</div>
         ${e.reason ? `<div class="meta">Reden: ${escapeHtml(e.reason)}</div>` : ""}</li>`).join("");
  const buttons = [{ label: "Sluiten" }];
  if (canCorrect()) {
    buttons.unshift({ label: "Ongedaan maken", onClick: async () => {
      const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/corrections/${encodeURIComponent(corr.event_id)}/undo`);
      if (!r.ok) { alert(r.data.error || "Ongedaan maken mislukt"); return false; }
      await reloadPlaybackCorrections();
    } });
  }
  showModal(`Correctie · ${formatMs(line.start_ms || 0)}`,
    `<p class="meta">Automatische tekst blijft bewaard; dit is de correctielaag erboven.</p><ul class="corr-history">${items}</ul>`,
    buttons);
}

function showConflictDialog(corr, line) {
  const current = corr.current_machine_text ?? (line ? (line.text || "") : null);
  const body = `
    <p>${escapeHtml(corr.conflict || "Deze correctie past niet meer op het transcript.")}
       De correctie is daarom <strong>niet</strong> toegepast; beoordeel hem opnieuw aan de hand van de audio.</p>
    <p class="meta">Eerder gecorrigeerd door ${escapeHtml(corr.user || "")} (${escapeHtml(formatIso(corr.ts))}):</p>
    <p><span class="corr-old">${escapeHtml(corr.original_text || "")}</span><br>${escapeHtml(correctionResultText(corr))}</p>
    ${current !== null && line ? `<p class="meta">Huidige automatische tekst:</p><p>${escapeHtml(current)}</p>` : ""}`;
  const buttons = [{ label: "Sluiten" }];
  if (canCorrect()) {
    buttons.unshift({ label: "Laten vervallen", onClick: async () => {
      const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/corrections/${encodeURIComponent(corr.event_id)}/undo`);
      if (!r.ok) { alert(r.data.error || "Mislukt"); return false; }
      await reloadPlaybackCorrections();
    } });
    // "Beluisterd" gold voor andere tekst: niet ongezien overnemen.
    if (line && corr.kind !== "akkoord") {
      buttons.unshift({ label: "Correctie opnieuw toepassen", primary: true, onClick: async () => {
        const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/corrections`, {
          channel_id: line.channelId, segment_id: line.id, expected_text: (current || "").trim(),
          new_text: corr.new_text, reason: corr.reason || null, kind: corr.kind || null,
        });
        if (!r.ok) { alert(r.data.error || "Mislukt"); return false; }
        await reloadPlaybackCorrections();
      } });
    }
  }
  showModal(`Correctie met conflict · ${formatMs(corr.start_ms || 0)}`, body, buttons);
}

function formatIso(ts) {
  if (!ts) return "";
  const d = new Date(ts);
  return isNaN(d) ? ts : d.toLocaleString("nl-NL", { dateStyle: "short", timeStyle: "short" });
}

// --- vaststellen ---
function renderVaststellingBar() {
  renderContextVoortgang();
  const bar = document.getElementById("vaststellingBar");
  if (!bar) return;
  if (!(isPlaybackMode && currentSessionId)) { bar.classList.add("hidden"); return; }
  bar.classList.remove("hidden");
  const vs = playbackVaststelling || {};
  const statusEl = document.getElementById("vaststellingStatus");
  if (vs.status === "vastgesteld") {
    statusEl.innerHTML = `<span class="vaststelling-pill vastgesteld">Vastgesteld</span>
      Versie ${escapeHtml(vs.version)} · ${escapeHtml(vs.by?.full_name || vs.by?.username || "")} · ${escapeHtml(formatIso(vs.at))}`;
  } else if (vs.status === "heropend") {
    statusEl.innerHTML = `<span class="vaststelling-pill heropend">Heropend</span>
      na versie ${escapeHtml(vs.version)} · reden: ${escapeHtml(vs.reopen_reason || "")}`;
  } else {
    statusEl.innerHTML = `<span class="vaststelling-pill">Concept</span> Nog niet vastgesteld`;
  }
  // Eén teller voor alle open aandachtspunten (incl. correcties met conflict op een regel).
  // Losse conflicten (segment bestaat na Ververs niet meer) houden hun eigen melding.
  const loose = (playbackUnmatchedCorrections || []).length;
  const items = allPlaybackItems();
  const nietDefinitief = items.some(l => l.status) && !items.some(l => l.status?.definitief);
  if (nietDefinitief && vs.status !== "vastgesteld") {
    statusEl.innerHTML += ` · <span class="vaststelling-pill heropend" title="Aandachtspunten verschijnen zodra het definitieve transcript er is">Nog geen definitief transcript</span>`;
  }
  if (playbackVerversVerouderd && vs.status !== "vastgesteld") {
    statusEl.innerHTML += ` · <span class="vaststelling-pill heropend" title="${escapeHtml(playbackVerversVerouderd)}">Transcript verouderd: opnieuw Ververs</span>`;
  }
  const cEl = document.getElementById("vaststellingConflicts");
  cEl.textContent = loose ? `${loose} losse correctie(s) met conflict` : "";
  cEl.classList.toggle("hidden", !loose);
  cEl.onclick = () => showUnmatchedConflicts();
  const open = aandachtspunten().length;
  const teller = document.getElementById("aandachtTeller");
  document.getElementById("aandachtAantal").textContent = open
    ? `${open} ${open === 1 ? "aandachtspunt" : "aandachtspunten"}` : "";
  teller.classList.toggle("hidden", !open || vs.status === "vastgesteld");

  const isHm = hasPerm("transcript.vaststellen");
  document.getElementById("vaststellenButton").classList.toggle("hidden", !isHm || vs.status === "vastgesteld");
  document.getElementById("heropenenButton").classList.toggle("hidden", !isHm || vs.status !== "vastgesteld");
  document.getElementById("verifyButton").classList.toggle("hidden", !vs.version);
  renderTolkStatus();
}

function showUnmatchedConflicts() {
  const loose = playbackUnmatchedCorrections || [];
  const inline = playbackLines.flatMap(l => playbackSentenceMap.get(l.id) || [l]).filter(l => l.correction?.status === "conflict");
  const rows = [
    ...inline.map(l => `<li>${formatMs(l.start_ms || 0)} -- klik in het transcript op het rode label "conflict".</li>`),
    ...loose.map(c => `<li>${formatMs(c.start_ms || 0)} -- ${escapeHtml(c.conflict || "")}:
        <span class="corr-old">${escapeHtml(c.original_text || "")}</span> → ${escapeHtml(correctionResultText(c))}
        ${canCorrect() ? `<button type="button" class="refresh-button button-secondary" data-drop="${escapeHtml(c.event_id)}">Laten vervallen</button>` : ""}</li>`),
  ].join("");
  showModal("Correcties met conflict", `<p>Deze correcties zijn niet toegepast. Vaststellen kan pas als ze beoordeeld zijn.</p><ul class="corr-history">${rows}</ul>`, [{ label: "Sluiten" }]);
  document.querySelectorAll("#triviasModalBody [data-drop]").forEach(btn => btn.addEventListener("click", async () => {
    const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/corrections/${encodeURIComponent(btn.dataset.drop)}/undo`);
    if (!r.ok) { alert(r.data.error || "Mislukt"); return; }
    document.getElementById("triviasModal").classList.add("hidden");
    await reloadPlaybackCorrections();
  }));
}

async function vaststellenClicked() {
  const nCorr = playbackLines.flatMap(l => playbackSentenceMap.get(l.id) || [l]).filter(l => l.correction?.status === "toegepast").length;
  const next = (playbackVaststelling?.version || 0) + 1;
  const open = aandachtspunten().length;
  const warning = open ? `<p class="vaststelling-warning"><strong>Let op: ${open} ${open === 1 ? "aandachtspunt is" : "aandachtspunten zijn"} niet beoordeeld.</strong>
      Vaststellen kan; in het verslag staat er dan "[controleer de audio]" bij.</p>` : "";
  const review = open ? [{ label: "Eerst langslopen", onClick: () => { setTimeout(() => gotoAandachtspunt(1), 0); } }] : [];
  showModal(`Gehoor vaststellen (versie ${next})`,
    `${warning}<p>Hiermee wordt het transcript met ${nCorr} correctie(s) vastgelegd als <strong>versie ${next}</strong>,
      inclusief een vingerafdruk (SHA-256) van de audio. Daarna zijn correcties en Ververs niet meer
      mogelijk, tenzij iemand het gehoor met opgave van reden heropent.</p>
     <p class="meta">Vaststellen geldt voor het hele gehoor; het betekent niet dat elke regel door een medewerker is beluisterd.</p>
     <p class="meta">Wordt vastgelegd op naam van ${escapeHtml(currentUser?.full_name || currentUser?.username || "")}.</p>`,
    [{ label: "Annuleren" }, ...review, { label: "Vaststellen", primary: true, onClick: async () => {
      const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/vaststellen`);
      if (!r.ok) { alert(r.data.error || `Vaststellen mislukt (HTTP ${r.status})`); return false; }
      await reloadPlaybackCorrections();
    } }]);
}

async function heropenenClicked() {
  const vs = playbackVaststelling || {};
  showModal(`Heropenen (versie ${vs.version})`,
    `<p>Versie ${escapeHtml(vs.version)} blijft bewaard. Na heropenen kun je weer corrigeren;
      opnieuw vaststellen levert versie ${(vs.version || 0) + 1} op.</p>
     <label for="reopenReason"><strong>Reden (verplicht)</strong></label>
     <textarea id="reopenReason" placeholder="bv. correcties en aanvullingen van de gemachtigde verwerken"></textarea>`,
    [{ label: "Annuleren" }, { label: "Heropenen", primary: true, onClick: async () => {
      const reason = document.getElementById("reopenReason").value.trim();
      if (reason.length < 3) { alert("Geef een reden op."); return false; }
      const r = await postJson(`/sessions/${encodeURIComponent(currentSessionId)}/heropenen`, { reason });
      if (!r.ok) { alert(r.data.error || "Heropenen mislukt"); return false; }
      await reloadPlaybackCorrections();
    } }]);
}

async function verifyClicked() {
  const res = await fetch(`/sessions/${encodeURIComponent(currentSessionId)}/verify`);
  const r = await res.json().catch(() => ({}));
  if (!res.ok) { alert(r.error || "Controle mislukt"); return; }
  const okSpan = (ok, yes, no) => `<span class="${ok ? "integrity-ok" : "integrity-bad"}">${ok ? yes : no}</span>`;
  const short = h => h ? `${h.slice(0, 8)}…${h.slice(-4)}` : "–";
  const audioRows = Object.entries(r.audio || {}).map(([ch, st]) =>
    `<li>Audio ${escapeHtml(getRoleLabel(channelIdToRoleId(ch)))}: ${okSpan(st === "ok", "ongewijzigd", escapeHtml(st))}
       <div class="meta">vingerafdruk <code title="${escapeHtml(r.audio_sha256?.[ch] || "")}">${short(r.audio_sha256?.[ch])}</code></div></li>`).join("");
  const by = r.vastgesteld_by || {};
  showModal(`Integriteit versie ${r.version}`,
    `<p>${okSpan(r.ok, "In orde: audio en vastgestelde versie zijn ongewijzigd.", "LET OP: er wijkt iets af van de vastgestelde versie.")}</p>
     <p class="meta">Vastgesteld ${escapeHtml(formatIso(r.vastgesteld_at))} door ${escapeHtml(by.full_name || by.username || "")}</p>
     <div class="integrity-fingerprint">
       <div class="meta">Vingerafdruk vastgestelde versie (SHA-256)</div>
       <code title="${escapeHtml(r.manifest_sha256 || "")}">${escapeHtml(r.manifest_sha256 || "")}</code>
     </div>
     <ul class="corr-history">
       <li>Vastgestelde versie: ${okSpan(r.manifest_ok, "ongewijzigd", "GEWIJZIGD")}</li>
       <li>Vingerafdruk komt overeen met het logboek: ${okSpan(r.audit_hash_ok, "ja", r.audit_entry_found ? "NEE" : "niet gevonden in logboek")}</li>
       <li>Logboek zelf: ${okSpan(r.audit_chain_ok, "intact", "KETEN GEBROKEN")}</li>
       ${audioRows}
     </ul>`,
    [{ label: "Sluiten" }]);
}

document.getElementById("vaststellenButton")?.addEventListener("click", vaststellenClicked);
document.getElementById("heropenenButton")?.addEventListener("click", heropenenClicked);
document.getElementById("verifyButton")?.addEventListener("click", verifyClicked);

// === Vertaalvergelijking (intern: tolkcontrole, whisperlivekit/tolkcontrole.py) ===
// De medewerker kiest wanneer ("Vertaling vergelijken"): in een Pauze of na Stop, altijd op het
// definitieve transcript. De signaleringen staan bij de tolkbeurt in het transcript, met beide
// audiofragmenten en de herkomst; geen verplicht oordeel. Geen tekst noemt de tolk als oorzaak.
// Is de tekst daarna veranderd, dan blijft de vergelijking staan met "Verouderd"; opnieuw
// vergelijken gebeurt alleen met de knop. Alle vergelijkingen blijven in te zien.

const TOLK_VEROUDERD = {
  aangevuld: "Verouderd: na deze vergelijking is er tekst bijgekomen.",
  gewijzigd: "Verouderd: na deze vergelijking is het transcript gewijzigd.",
  tijdlijn: "Verouderd: de tijdlijn (volgorde van de beurten) is veranderd sinds deze vergelijking.",
  onbekend: "Niet vast te stellen of deze vergelijking nog bij de huidige tekst hoort.",
};

function tolkKanStarten() {
  return !!currentUser?.tolkcontrole?.beschikbaar && hasPerm("tolkcontrole.uitvoeren");
}

async function laadTolkStand(sessionId = currentSessionId) {
  if (!sessionId || !hasPerm("tolkcontrole.inzien")) { tolkStand = null; renderTolkStatus(); return null; }
  try {
    const res = await fetch(`/sessions/${encodeURIComponent(sessionId)}/tolkcontrole`);
    const st = res.ok ? await res.json() : null;
    if (sessionId !== currentSessionId) return null; // intussen andere sessie geopend
    tolkStand = st;
  } catch { tolkStand = null; }
  plaatsSignaleringen(); // werkt ook de status bij
  return tolkStand;
}

function renderTolkStatus() {
  const el = document.getElementById("tolkcontroleStatus");
  const btn = document.getElementById("tolkcontroleButton");
  if (!el || !btn) return;
  const zicht = isPlaybackMode && currentSessionId;
  const st = tolkStand || {};
  btn.classList.toggle("hidden", !zicht || !tolkKanStarten() || st.status === "bezig" || tolkBezig);
  let tekst = "";
  if (st.status === "bezig" || tolkBezig) tekst = "Vertaling wordt vergeleken…"
    + (st.status === "bezig" && st.verouderd ? " (de tekst is intussen veranderd)" : "");
  else if (st.status === "klaar") {
    const n = st.meldingen.length, alsnog = n - st.open;
    tekst = n === 0 ? "Vertaling vergeleken: niets gevonden"
      : `Vertaling vergeleken: ${n} ${n === 1 ? "signalering" : "signaleringen"}${alsnog ? ` (${alsnog} alsnog vertaald)` : ""}`;
    if (tolkNietInBeeld) tekst += ` · ${tolkNietInBeeld} niet in beeld`;
    if (st.weggelaten_tijd_onbekend) tekst += ` · ${st.weggelaten_tijd_onbekend} stuk(ken) zonder bekende tijd niet vergeleken`;
    if (st.volgorde_onzeker) tekst += ` · volgorde ${st.volgorde_onzeker}× niet zeker`;
    if (st.verouderd) tekst += " · verouderd";
  } else if (st.status === "mislukt") tekst = "Vertaling vergelijken mislukt";
  else if (st.status === "afgebroken") tekst = "Vertaling vergelijken afgebroken";
  el.textContent = tekst;
  el.classList.toggle("hidden", !zicht || !tekst);
  el.classList.toggle("open", !!(st.status === "klaar" && (st.open || st.verouderd)));
  const hist = document.getElementById("tolkcontroleHistorie");
  if (hist) {
    hist.textContent = `Alle vergelijkingen (${st.aantal || 0})`;
    hist.classList.toggle("hidden", !zicht || !st.aantal);
    hist.onclick = toonTolkHistorie;
  }
  el.onclick = tolkStatusClicked;
  el.onkeydown = e => { if (e.key === "Enter") tolkStatusClicked(); };
}

function tolkHerkomst(st) {
  return `${escapeHtml(st.model || "")}${st.model_antwoordde && st.model_antwoordde !== st.model
    ? ` (antwoord van ${escapeHtml(st.model_antwoordde)})` : ""} · ${st.extern ? "extern" : "on-prem"} ·
    ${escapeHtml(formatIso(st.ts))} · ${escapeHtml(st.user || "")} · opdracht ${escapeHtml(st.prompt_versie || "")}`;
}

// Klik op de status: naar de eerste open signalering, of (mislukt) de reden met herkomst.
function tolkStatusClicked() {
  const st = tolkStand || {};
  if (st.status === "mislukt" || st.status === "afgebroken") {
    showModal("Vertaling vergelijken " + (st.status === "mislukt" ? "mislukt" : "afgebroken"),
      `<p>${escapeHtml(st.fout || "De vergelijking is niet afgerond (bijvoorbeeld door een herstart van de server).")}</p>
       <p class="meta">${tolkHerkomst(st)}</p>`, [{ label: "Sluiten" }]);
    return;
  }
  const el = document.querySelector(".tolk-sig:not(.alsnog)") || document.querySelector(".tolk-sig");
  if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
  else if (st.meldingen?.length) toonTolkHistorie(); // geen enkele beurt in beeld
}

// Eén signalering, gelijk in het transcript en in de lijst met alle vergelijkingen.
function tolkSignalering(m, st, sid) {
  const knop = (f, wie) => f ? `<button type="button" class="refresh-button button-secondary tolk-play"
      data-ch="${escapeHtml(f.channel_id)}" data-start="${f.start_ms}" data-end="${f.end_ms}">▶ ${escapeHtml(wie)} ${fragTijd(f)}</button>` : "";
  // label op sessietijd (zoals het transcript); het fragment zelf komt op kanaaltijd uit de WAV
  const fragTijd = f => `${(f.onz_ms || 0) >= 1000 ? "ca. " : ""}${formatMs(Number.isFinite(f.sessie_ms) ? f.sessie_ms : (f.start_ms || 0))}`;
  const rolVan = f => f ? getRoleLabel(channelIdToRoleId(f.channel_id)) : "";
  const weg = m.soort === "weglating";
  const titel = weg ? "Niet teruggevonden in de vertaling"
    : `Niet teruggevonden in wat de ${rolVan(m.spreker).toLowerCase() || "spreker"} zei`;
  const kop = weg ? `${escapeHtml(rolVan(m.spreker))} zei ook: “${escapeHtml(m.stuk)}”` : `“${escapeHtml(m.stuk)}”`;
  const div = document.createElement("div");
  div.className = "tolk-sig" + (m.alsnog ? " alsnog" : "");
  div.innerHTML = `
      <div class="tolk-sig-kop"><strong>${titel}${m.alsnog ? " · alsnog vertaald" : ""}</strong></div>
      ${st.verouderd ? `<div class="tolk-verouderd">${TOLK_VEROUDERD[st.verouderd] || TOLK_VEROUDERD.onbekend}</div>` : ""}
      <div>${kop}</div>
      ${(m.transcriptie_onzeker || []).length ? `<div class="tolk-onzeker">Mogelijk een verschil in de herkende tekst, niet in wat er gezegd is: de tekst van ${m.transcriptie_onzeker.map(k => k === "tolkbeurt" ? "deze vertaling" : "de beurt die vertaald wordt").join(" en ")} was bij deze vergelijking onzeker of nog niet nagekeken. Controleer eerst de opname.</div>` : ""}
      ${m.uitleg ? `<div class="meta">Strekking (taalmodel, ter oriëntatie): ${escapeHtml(m.uitleg)}</div>` : ""}
      ${m.alsnog ? `<div class="meta">Kwam terug in de tolkbeurt van ${fragTijd(m.alsnog)}.</div>` : ""}
      ${m.alsnog_onzeker ? `<div class="meta">Het taalmodel noemt een tolkbeurt van ${fragTijd(m.alsnog_onzeker)} waarin dit terugkomt, maar de volgorde in de tijd staat niet vast; daarom niet als "alsnog vertaald" geteld. Luister zelf.</div>` : ""}
      ${m.volgorde_onzeker ? `<div class="meta">Let op: de volgorde van deze beurt t.o.v. de vorige staat niet vast (tijd onzeker); welke beurt hier vertaald wordt, is niet zeker.</div>` : ""}
      ${m.beurt_onbekend ? `<div class="meta">Het taalmodel noemt hier een beurt die geen vertaling is; luister zelf.</div>` : ""}
      <div class="tolk-knoppen">${knop(m.spreker, rolVan(m.spreker))}${knop(m.tolk, rolVan(m.tolk))}${m.alsnog ? knop(m.alsnog, "Alsnog " + rolVan(m.alsnog).toLowerCase()) : ""}</div>
      <div class="meta tolk-herkomst">Vertaalvergelijking · ${tolkHerkomst(st)}</div>`;
  div.querySelectorAll(".tolk-play").forEach(b => b.addEventListener("click", e => {
    e.stopPropagation();
    playLiveSegmentAt(sid, b.dataset.ch, +b.dataset.start, +b.dataset.end, null);
  }));
  return div;
}

// Alle vergelijkingen van deze sessie, nieuwste eerst, ook verouderde en mislukte.
async function toonTolkHistorie() {
  const sid = currentSessionId;
  let lijst;
  try {
    const res = await fetch(`/sessions/${encodeURIComponent(sid)}/tolkcontrole/historie`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    lijst = (await res.json()).vergelijkingen;
  } catch (e) { alert("Vergelijkingen niet geladen: " + e.message); return; }
  if (sid !== currentSessionId) return;
  showModal("Vertaalvergelijkingen", `<div id="tolkHistorie"></div>`, [{ label: "Sluiten" }]);
  const box = document.getElementById("tolkHistorie");
  for (const v of lijst) {
    const n = (v.meldingen || []).length;
    const uitkomst = v.status === "klaar" ? (n === 0 ? "niets gevonden" : `${n} ${n === 1 ? "signalering" : "signaleringen"}`) : v.status;
    const deel = document.createElement("section");
    deel.className = "tolk-run";
    deel.innerHTML = `<h4>${escapeHtml(formatIso(v.ts))} · ${escapeHtml(uitkomst)}</h4>
      ${v.verouderd ? `<div class="tolk-verouderd">${TOLK_VEROUDERD[v.verouderd] || TOLK_VEROUDERD.onbekend}</div>` : ""}
      ${v.fout ? `<div class="meta">${escapeHtml(v.fout)}</div>` : ""}
      ${n ? "" : `<div class="meta">${tolkHerkomst(v)}</div>`}`;
    // de regel "Verouderd" staat al bij de vergelijking zelf
    for (const m of v.meldingen || []) deel.appendChild(tolkSignalering(m, { ...v, verouderd: null }, sid));
    box.appendChild(deel);
  }
}

// Zet de signaleringen van de laatste vergelijking direct onder hun tolkbeurt in het transcript.
// De beurt wordt gevonden op kanaal + tijd (de audio is de sleutel, ADR-001), niet op nummer.
function plaatsSignaleringen() {
  if (!liveTranscriptDiv) return;
  liveTranscriptDiv.querySelectorAll(".tolk-sig").forEach(e => e.remove());
  const st = tolkStand;
  tolkNietInBeeld = 0;
  if (isPlaybackMode && st?.status === "klaar" && st.meldingen?.length) {
    const segs = [...liveTranscriptDiv.querySelectorAll(".seg-clickable[data-channel]")];
    for (const m of st.meldingen) {
      const t = m.tolk;
      const kStart = e => +(e.dataset.kStartMs ?? e.dataset.startMs);
      const inBeurt = t ? segs.filter(e => e.dataset.channel === t.channel_id
        && kStart(e) >= t.start_ms - 50 && kStart(e) <= t.end_ms) : [];
      let anker = inBeurt[inBeurt.length - 1];
      // Kanaal verborgen of beurt niet (meer) in beeld: tellen en melden, nooit stil weglaten.
      if (!anker) { tolkNietInBeeld++; continue; }
      while (anker.nextElementSibling && !anker.nextElementSibling.classList.contains("seg")
             && !anker.nextElementSibling.classList.contains("tolk-sig")) anker = anker.nextElementSibling;
      anker.after(tolkSignalering(m, st, currentSessionId));
    }
  }
  renderTolkStatus();
}

async function startTolkcontrole(tijdensPauze) {
  const sid = currentSessionId;
  if (!sid || tolkBezig) return;
  const ok = confirm(
    "Vertaling vergelijken: Trivias zoekt met een taalmodel naar stukken van minstens 4 woorden die " +
    "in de vertaling niet terug te vinden zijn, of andersom. Dit duurt enkele minuten." +
    (tijdensPauze ? " Eerst wordt het definitieve transcript gemaakt; zolang blijft de opname gepauzeerd. " +
      "Daarna kun je de opname hervatten terwijl de vergelijking loopt." : "") + "\n\nDoorgaan?");
  if (!ok) return;
  const liveBtn = document.getElementById("tolkcontroleLiveButton");
  tolkBezig = true;
  if (liveBtn) liveBtn.disabled = true;
  if (refreshButton) refreshButton.disabled = true;
  renderTolkStatus();
  let st = null;
  try {
    if (tijdensPauze) {
      // Eerst het definitieve transcript van alles tot nu toe (Ververs); daarop wordt vergeleken.
      setAsrStatus("Definitief transcript wordt gemaakt… (opname gepauzeerd)");
      if (!(await verversNu())) return;
    }
    const r = await postJson(`/sessions/${encodeURIComponent(sid)}/tolkcontrole`);
    if (!r.ok && !(r.status === 409 && r.data.status === "bezig")) {
      alert("Vertaling vergelijken niet gestart: " + (r.data.error || `HTTP ${r.status}`));
      return;
    }
    // Vanaf hier is de tekst vastgelegd: de opname mag weer verder.
    setAsrStatus(tijdensPauze ? "Vertaling wordt vergeleken – je kunt de opname hervatten" : "Vertaling wordt vergeleken…");
    while (sid === currentSessionId) {
      await new Promise(res => setTimeout(res, 3000));
      st = await laadTolkStand(sid);
      if (st && st.status !== "bezig") break;
    }
  } catch (e) {
    alert("Vertaling vergelijken mislukt: " + e.message);
  } finally {
    tolkBezig = false;
    if (liveBtn) liveBtn.disabled = false;
    if (refreshButton) refreshButton.disabled = false;
    setAsrStatus(!isRecording ? "Klaar" : isPaused ? "Gepauzeerd" : "Live transcriptie actief");
    renderTolkStatus();
  }
  if (st && sid === currentSessionId) {
    if (st.status === "klaar") tolkStatusClicked();
    else if (st.status === "mislukt") tolkStatusClicked();
  }
}

document.getElementById("tolkcontroleButton")?.addEventListener("click", () => startTolkcontrole(false));
document.getElementById("tolkcontroleLiveButton")?.addEventListener("click", () => startTolkcontrole(true));
