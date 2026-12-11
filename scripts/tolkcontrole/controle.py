"""Tolkcontrole: kern van de meetmethoden (geen productiecode; meetlat voor features/tolk-kwaliteit.md).

Een gehoor is een lijst beurten: {"n": nr, "role": hoormedewerker|vreemdeling|tolk, "lang": nl|tr|...,
"text": ..., "src": nr van de beurt die deze tolkbeurt vertaalt (alleen bij role == "tolk")}.

Methoden:
  leesronde  : het model leest het hele gehoor in één keer en noemt afwijkingen.
  verschillen: één vraag per tolkbeurt: dit zei de spreker, dit zei de tolk, wat klopt er niet? Plus getallen tellen.
  wegen      : elk verschil apart beoordelen met het gehoor als context; alleen de terechte blijven over.
  kandidaten : stap 1 + 2. Per beurt de inhoudelijke punten, elk met letterlijk citaat uit die ene beurt
               (geen citaat in de beurt -> punt vervalt); elk punt los terugzoeken in de andere beurt. Een "ja"
               telt pas na controle door code: getallen moeten kloppen en het citaat moet uit de andere beurt komen.
  oordeel    : stap 3. Elke kandidaat apart beoordelen met het hele gehoor als context.

Het taalmodel draait on-prem via Ollama (/api/chat met JSON-schema).
"""
import hashlib
import json
import re
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor

LANG = {"nl": "Nederlands", "tr": "Turks", "ar": "Arabisch", "fa": "Perzisch"}

LEESRONDE = """Je bent controleur van de tolkkwaliteit bij een gehoor van de Nederlandse immigratiedienst (IND).
Je krijgt wat een spreker zei en wat de tolk daarvan maakte. Beide teksten komen uit automatische
spraakherkenning en kunnen kleine herkenningsfouten bevatten.
Meld alleen inhoudelijke afwijkingen die voor de beslissing over een asielaanvraag ertoe kunnen doen:
- weglating: de tolk laat inhoud weg
- toevoeging: de tolk voegt inhoud toe die de spreker niet zei
- getal: ander getal, aantal, datum of tijd
- naam: andere naam, plaats, organisatie
- betekenis: de betekenis is anders of omgekeerd
Citeer letterlijk uit de teksten. Geen afwijkingen: lege lijst."""

DIRECT = ("Je krijgt wat een spreker zei en wat de tolk daarvan maakte, uit een gehoor. Wat klopt er niet aan de vertaling? "
          "Loop in de analyse eerst alles langs wat de spreker zei en kijk of de tolk het ook zei, en daarna andersom: "
          "weggelaten, toegevoegd, ander getal, andere naam, andere betekenis. Geef daarna de inhoudelijke verschillen als "
          "meldingen, met letterlijke citaten (leeg als het er niet staat). Andere woorden met dezelfde betekenis zijn geen "
          "verschil. Klopt alles, dan is de lijst leeg.")

WEGEN = ("Je beoordeelt of een melding over een tolk in een gehoor terecht is. Een eerste, overijverige controle vond een "
         "verschil tussen wat de spreker zei en wat de tolk zei; zulke controles zoeken vaak spijkers op laag water. Je kent "
         "het hele gesprek. terecht = wie alleen de tolk hoort, krijgt een ander feit dan de spreker gaf, mist een feit of "
         "hoort er een bij; een ervaren tolk zou dit herstellen. onterecht = een gewone, gangbare vertaling in deze context; "
         "synoniem, woordkeuze, toon, stijl, zinsbouw of woordenboekdetail; het feit staat elders in dezelfde tolkbeurt wel; "
         "hetzelfde getal anders geschreven; of de melding steunt op eigen kennis in plaats van op de teksten. Alleen deze ene "
         "tolkbeurt telt: het gesprek helpt je de woorden te begrijpen, maar een feit dat de tolk hier weglaat is weggelaten, "
         "ook als het in een andere beurt wel genoemd wordt. Citeer in de toelichting eerst wat beide teksten over dit punt "
         "zeggen, en geef dan de uitkomst.")

INTRO = ("Hieronder staat het volledige transcript van een gehoor, beurt voor beurt. Elke beurt van de hoormedewerker "
         "of vreemdeling wordt direct daarna door de tolk vertaald. Vergelijk elke tolkbeurt met de beurt die zij "
         "vertaalt en geef bij elke afwijking de tolk_beurt.\n\n")

SYS_EXTRACT = ("Je helpt bij het controleren van een tolk in een asielgehoor. Je krijgt één beurt. "
               "Haal uit de beurt met het nummer dat je krijgt ALLE afzonderlijke inhoudelijke punten: feiten, "
               "gebeurtenissen, handelingen, redenen, getallen, data, namen, plaatsen, en bij een vraag: wat er precies "
               "gevraagd wordt. Per punt: het punt kort in het Nederlands, en het citaat = de woorden uit de beurt "
               "waar het staat, letterlijk overgenomen in de taal van de beurt. Alleen wat in die ene beurt "
               "zelf staat; niets over wie er spreekt, in welke taal of in welke situatie.")

SYS_CHECK = ("Je krijgt een beurt uit een asielgehoor en de vertaling door de tolk, en één inhoudelijk punt uit een van "
             "beide. Staat dat punt inhoudelijk ook in de ANDERE tekst? Andere woorden met dezelfde betekenis tellen als "
             "ja; een vraag telt als ja als de andere tekst hetzelfde vraagt. Een zwakkere, sterkere of andere inhoud is "
             "deels of nee. Geef het citaat uit de andere tekst waarop je je oordeel baseert (leeg als het er niet in staat).")

SYS_JUDGE = ("Je controleert een tolk in een asielgehoor en kent het hele gesprek. Een eerste, snelle controle heeft per "
             "tolkbeurt punten gevonden die misschien niet goed vertaald zijn; je krijgt er één; die controle keek naar "
             "losse zinnen en vergist zich vaak, vooral bij Turks. Beoordeel het punt met de kennis van het hele gesprek. "
             "'echt' = er is een inhoudelijke afwijking tussen de beurt en de vertaling over dit punt, van welke soort ook: "
             "weggelaten, toegevoegd, verzwakt, versterkt, ander getal, andere plaats, andere vraag. 'vals' = het punt "
             "staat niet in de beurt waar het uit zou komen (verkeerd begrepen), of beide beurten zeggen hierover "
             "inhoudelijk hetzelfde, of het is geen inhoud (beleefdheid, wie er spreekt). Let op: klopt het punt zelf "
             "niet met de beurt waar het uit komt, dan is het altijd vals; dan vergiste de eerste controle zich, niet de "
             "tolk. Geef eerst de toelichting met citaten uit beide beurten, daarna de uitkomst.")

# Zelfde vraag als SYS_CHECK, maar met alleen de andere tekst in beeld: citeren uit de verkeerde tekst kan dan niet.
SYS_OPNIEUW = ("Je krijgt één tekst uit een asielgehoor en één inhoudelijk punt. Staat dat punt inhoudelijk in de tekst? "
               "Andere woorden met dezelfde betekenis tellen als ja; een vraag telt als ja als de tekst hetzelfde vraagt. "
               "Een zwakkere, sterkere of andere inhoud is deels of nee. Geef het citaat uit de tekst waarop je je "
               "oordeel baseert (leeg als het er niet in staat).")

# Engelse hulpvertaling (engels='naast'). De vertaler ziet alleen die ene beurt, nooit de tolkbeurt ernaast.
SYS_ENGELS = ("Vertaal de beurt uit een asielgehoor naar het Engels. Volledig en letterlijk: laat niets weg, voeg niets "
              "toe, verzacht niets. Getallen, data en namen precies overnemen. Is in de brontaal niet te zien of het om "
              "een man of vrouw gaat, gebruik dan 'he/she'.")

# Herkomst (ADR-001): elke meting legt vast met welke prompts ze gemaakt is.
PROMPT_VERSIE = hashlib.sha256("\n".join([LEESRONDE, DIRECT, WEGEN, INTRO, SYS_EXTRACT, SYS_CHECK, SYS_OPNIEUW, SYS_JUDGE,
                                          SYS_ENGELS]).encode()).hexdigest()[:12]

AFW = {"type": "object", "properties": {"afwijkingen": {"type": "array", "items": {"type": "object", "properties": {
    "soort": {"type": "string"}, "tolk_beurt": {"type": "integer"}, "uitleg": {"type": "string"}},
    "required": ["soort", "tolk_beurt", "uitleg"]}}}, "required": ["afwijkingen"]}
# minItems 1: anders geeft het model via het schema vaak een lege lijst. maxItems 8: korte vragen lopen anders weg.
FEITEN = {"type": "object", "properties": {"punten": {"type": "array", "minItems": 1, "maxItems": 8, "items": {
    "type": "object", "properties": {"punt": {"type": "string"}, "citaat": {"type": "string"}},
    "required": ["punt", "citaat"]}}}, "required": ["punten"]}
CHECK = {"type": "object", "properties": {"oordeel": {"type": "string", "enum": ["ja", "deels", "nee"]},
                                          "citaat": {"type": "string"}}, "required": ["oordeel", "citaat"]}
# Ollama sorteert schema-velden alfabetisch: 'toelichting' komt zo vóór 'uitkomst' (eerst redeneren, dan oordelen).
OORDEEL = {"type": "object", "properties": {"toelichting": {"type": "string"},
                                            "uitkomst": {"type": "string", "enum": ["echt", "vals"]}},
           "required": ["toelichting", "uitkomst"]}
VERSCHILLEN = {"type": "object", "properties": {
    "analyse": {"type": "string"},
    "meldingen": {"type": "array", "items": {"type": "object", "properties": {
        "citaat_spreker": {"type": "string"}, "citaat_tolk": {"type": "string"}, "uitleg": {"type": "string"}},
        "required": ["citaat_spreker", "citaat_tolk", "uitleg"]}}}, "required": ["analyse", "meldingen"]}
WEGING = {"type": "object", "properties": {"toelichting": {"type": "string"},
                                           "uitkomst": {"type": "string", "enum": ["terecht", "onterecht"]}},
          "required": ["toelichting", "uitkomst"]}
ENGELS = {"type": "object", "properties": {"engels": {"type": "string"}}, "required": ["engels"]}


class Controle:
    # Eén vaste contextgrootte voor alle vragen: een andere num_ctx laat Ollama het hele model opnieuw laden.
    # 'parallel' vragen tegelijk; de Ollama-server moet minstens zoveel slots hebben (OLLAMA_NUM_PARALLEL).
    # api 'ollama' (/api/chat) of 'openai' (/v1/chat/completions, bijv. vLLM).
    # engels 'naast': bij elke niet-Nederlandse beurt staat een Engelse hulpvertaling.
    def __init__(self, model, url="http://localhost:11434", ctx=16384, parallel=1, api="ollama", engels="nee"):
        self.model, self.url, self.ctx, self.parallel, self.api = model, url.rstrip("/"), ctx, parallel, api
        self.engels = engels
        self.vertaald = {}      # tekst -> Engelse vertaling
        self.afgebroken = 0      # extracties of controles die vastliepen (afgekapte uitvoer)
        self.opnieuw = 0         # "ja" met een citaat uit de verkeerde tekst: opnieuw gevraagd
        self.zonder_citaat = 0   # punten weggelaten omdat het citaat niet letterlijk in de beurt staat
        self._lock = threading.Lock()

    def chat(self, system, user, fmt):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        if self.api == "openai":
            # Zelfde veldvolgorde als Ollama (alfabetisch), anders verandert de redeneervolgorde van het model.
            body = {"model": self.model, "messages": messages, "temperature": 0, "seed": 1, "max_tokens": 2000,
                    "response_format": {"type": "json_schema",
                                        "json_schema": {"name": "antwoord", "schema": alfabetisch(fmt)}}}
            pad, uit = "/v1/chat/completions", lambda r: r["choices"][0]["message"]["content"]
        else:
            body = {"model": self.model, "stream": False, "think": False, "format": fmt, "messages": messages,
                    "options": {"temperature": 0, "num_ctx": self.ctx, "seed": 1, "num_predict": 2000}}
            pad, uit = "/api/chat", lambda r: r["message"]["content"]
        req = urllib.request.Request(self.url + pad, json.dumps(body).encode(), {"Content-Type": "application/json"})
        return json.loads(uit(json.load(urllib.request.urlopen(req, timeout=3600))))

    def leesronde(self, beurten):
        out = self.chat(LEESRONDE, INTRO + transcript(beurten), AFW)
        return [{"tolk_beurt": a["tolk_beurt"], "wat": f"{a['soort']}: {a['uitleg']}"} for a in out["afwijkingen"]]

    def verschillen(self, beurten):
        """Eén vraag per tolkbeurt: wat klopt er niet? Gretig; 'wegen' houdt alleen de terechte over."""
        by = {b["n"]: b for b in beurten}

        def taak(t):
            s = by[t["src"]]
            # Getallen telt code na (het model ziet soms een ander jaartal over het hoofd).
            a, b = getallen(s["text"]), getallen(t["text"])
            uit = [f"Getal {g} staat bij de spreker, niet bij de tolk." for g in sorted(a - b)]
            uit += [f"Getal {g} staat bij de tolk, niet bij de spreker." for g in sorted(b - a)]
            try:
                r = self.chat(DIRECT, f"Spreker ({LANG[s['lang']]}):\n{s['text']}\n\n"
                                      f"Tolk ({LANG[t['lang']]}):\n{t['text']}", VERSCHILLEN)
                uit += [f"{m['uitleg']} [{m['citaat_spreker']} | {m['citaat_tolk']}]" for m in r["meldingen"]]
            except json.JSONDecodeError:
                with self._lock:
                    self.afgebroken += 1
            return [{"tolk_beurt": t["n"], "wat": w} for w in uit]

        taken = [t for t in beurten if t["role"] == "tolk" and t.get("src") in by]
        return [m for ms in self._samen(taak, taken) for m in ms]

    def wegen(self, beurten, verschillen):
        """Elk verschil apart wegen met het gesprek als context; alleen de terechte blijven over."""
        by = {b["n"]: b for b in beurten}

        def taak(v):
            t = by[v["tolk_beurt"]]
            s = by[t["src"]]
            try:
                r = self.chat(WEGEN, f"Het gesprek:\n{transcript(beurten)}\n\nTolkbeurt {t['n']} vertaalt beurt {s['n']}.\n"
                                     f"Spreker ({LANG[s['lang']]}): {s['text']}\nTolk ({LANG[t['lang']]}): {t['text']}\n\n"
                                     f"Melding: {v['wat']}", WEGING)
            except json.JSONDecodeError:
                # Afgekapt: de melding blijft staan, niet stil laten vallen.
                r = {"uitkomst": "terecht", "toelichting": "NIET GEWOGEN (afgekapt)"}
            if r["uitkomst"] == "terecht":
                return {"tolk_beurt": t["n"], "wat": f"{v['wat']} -- {r['toelichting']}"}

        return [m for m in self._samen(taak, verschillen) if m]

    def met_engels(self, beurten):
        """Beurten zoals de controle ze ziet, volgens self.engels. Zonder bruikbare vertaling blijft het origineel staan."""
        if self.engels == "nee":
            return beurten

        def vertaal(b):
            if b["lang"] == "nl" or b["text"] in self.vertaald:
                return
            try:
                self.vertaald[b["text"]] = self.chat(SYS_ENGELS, f"Beurt ({LANG[b['lang']]}):\n{b['text']}",
                                                      ENGELS)["engels"]
            except json.JSONDecodeError:
                with self._lock:
                    self.afgebroken += 1

        self._samen(vertaal, beurten)
        out = []
        for b in beurten:
            en = self.vertaald.get(b["text"]) if b["lang"] != "nl" else None
            if en:
                b = {**b, "hulp": en}
            out.append(b)
        return out

    def punten(self, beurt):
        """Inhoudelijke punten uit één beurt, alleen met letterlijk citaat (ADR-001)."""
        try:
            got = self.chat(SYS_EXTRACT, f"Beurt om uit te werken: {beurt['n']}\n"
                            f"[beurt {beurt['n']}] {beurt['role']}: {beurt['text']}{hulp(beurt)}", FEITEN)["punten"]
        except json.JSONDecodeError:
            with self._lock:
                self.afgebroken += 1
            return []
        ok = [g["punt"] for g in got if len(norm(g["citaat"])) >= 3 and norm(g["citaat"]) in norm(beurt["text"])]
        with self._lock:
            self.zonder_citaat += len(got) - len(ok)
        return ok

    def _samen(self, fn, taken):
        """fn op elke taak, 'parallel' tegelijk; uitkomsten in de volgorde van de taken."""
        with ThreadPoolExecutor(self.parallel) as ex:
            return list(ex.map(fn, taken))

    def controleer(self, s, t, uit_beurt, punt):
        """Stap 2: staat een punt uit beurt s (uit_beurt) of uit tolkbeurt t inhoudelijk ook in de andere?"""
        return self.chat(SYS_CHECK, f"Beurt ({LANG[s['lang']]}):\n{s['text']}{hulp(s)}\n\n"
                                    f"Vertaling door de tolk ({LANG[t['lang']]}):\n{t['text']}{hulp(t)}\n\n"
                                    f"Punt (uit de {'beurt' if uit_beurt else 'vertaling'}):\n{punt}", CHECK)

    def zoek_terug(self, s, t, uit_beurt, punt):
        """Stap 2 met controle door code: een "ja" geldt alleen als de getallen kloppen en het citaat uit de andere tekst komt."""
        eigen, ander = (s, t) if uit_beurt else (t, s)
        c = self.controleer(s, t, uit_beurt, punt)
        if c["oordeel"] == "ja" and not uit_andere_tekst(c["citaat"], eigen, ander):
            with self._lock:
                self.opnieuw += 1
            c = self.chat(SYS_OPNIEUW, f"Tekst ({LANG[ander['lang']]}):\n{ander['text']}{hulp(ander)}\n\nPunt:\n{punt}", CHECK)
        if c["oordeel"] == "ja" and (getallen(punt) & getallen(eigen["text"])) - getallen(ander["text"]):
            c = {**c, "oordeel": "ander getal"}
        return c

    def kandidaten(self, beurten):
        beurten = self.met_engels(beurten)
        by = {b["n"]: b for b in beurten}
        taken = [(by[t["src"]], t, richting) for t in beurten if t["role"] == "tolk" and t.get("src") in by
                 for richting in ("weglating?", "toevoeging?")]

        def taak(x):
            s, t, richting = x
            herkomst = s if richting == "weglating?" else t
            out = []
            for punt in self.punten(herkomst):
                try:
                    c = self.zoek_terug(s, t, herkomst is s, punt)
                except json.JSONDecodeError:
                    # Afgekapte controle: het punt blijft kandidaat (gezien op 2026-12-10 bij qwen3-30b-awq).
                    with self._lock:
                        self.afgebroken += 1
                    c = {"oordeel": "niet gecontroleerd"}
                if c["oordeel"] != "ja":
                    out.append({"tolk_beurt": t["n"], "wat": f"{richting} [{c['oordeel']}] {punt}"})
            return out

        return [k for ks in self._samen(taak, taken) for k in ks]

    def oordeel(self, beurten, kandidaten):
        # Eén aanroep per kandidaat: bij een genummerde lijst haalde het model lijstnummer en beurtnummer door elkaar.
        beurten = self.met_engels(beurten)
        by = {b["n"]: b for b in beurten}

        def taak(c):
            t = by[c["tolk_beurt"]]
            s = by[t["src"]]
            herkomst = s["n"] if c["wat"].startswith("weglating") else t["n"]
            try:
                r = self.chat(SYS_JUDGE, transcript(beurten) + f"\n\nTolkbeurt {t['n']} vertaalt beurt {s['n']}.\n"
                              f"[beurt {s['n']}] {s['text']}{hulp(s)}\n[beurt {t['n']}] {t['text']}{hulp(t)}\n\n"
                              f"Punt (uit beurt {herkomst}): {c['wat'].split('] ', 1)[1]}", OORDEEL)
            except json.JSONDecodeError:
                # Afgekapt oordeel (te lange toelichting): de kandidaat blijft staan, niet stil laten vallen.
                r = {"uitkomst": "echt", "toelichting": "NIET BEOORDEELD (oordeel afgekapt)"}
            if r["uitkomst"] == "echt":
                return {"tolk_beurt": t["n"], "wat": f"{c['wat']} -- {r['toelichting']}"}

        return [m for m in self._samen(taak, kandidaten) if m]


def hulp(b):
    """Regel met de Engelse hulpvertaling (alleen bij engels='naast')."""
    return (f"\n(Automatische Engelse hulpvertaling van deze beurt, kan fouten bevatten; het origineel gaat voor en "
            f"citaten alleen uit het origineel: {b['hulp']})") if b.get("hulp") else ""


def alfabetisch(schema):
    """Schema met de velden van elk object in alfabetische volgorde (zoals Ollama ze aanbiedt)."""
    if isinstance(schema, dict):
        return {k: ({p: alfabetisch(schema[k][p]) for p in sorted(schema[k])} if k == "properties"
                    else alfabetisch(v)) for k, v in schema.items()}
    return schema


def norm(x):
    return re.sub(r"[^\w]+", " ", x.casefold()).strip()


def getallen(x):
    """Getallen in cijfers, zonder duizendtalscheiding (1.000 = 1,000 = 1000). Uitgeschreven getallen tellen niet mee."""
    return set(re.findall(r"\d+", re.sub(r"(?<=\d)[.,](?=\d{3}(?!\d))", "", x)))


def uit_andere_tekst(citaat, eigen, ander):
    """Komt het citaat uit de andere tekst (letterlijk, of meer woorden daaruit dan uit de eigen tekst)?"""
    c, teksten = norm(citaat), [norm(b["text"] + " " + b.get("hulp", "")) for b in (eigen, ander)]
    in_eigen, in_ander = (sum(w in tekst.split() for w in c.split()) for tekst in teksten)
    return bool(c) and (c in teksten[1] or in_ander > in_eigen)


def transcript(beurten):
    return "\n".join(f"[beurt {b['n']}] {b['role']} ({LANG[b['lang']]}): {b['text']}" for b in beurten)
