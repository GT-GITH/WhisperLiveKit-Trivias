"""Tolkcontrole: kern van de meetmethoden (geen productiecode; meetlat voor features/tolk-kwaliteit.md).

Een gehoor is een lijst beurten: {"n": nr, "role": hoormedewerker|vreemdeling|tolk, "lang": nl|tr|...,
"text": ..., "src": nr van de beurt die deze tolkbeurt vertaalt (alleen bij role == "tolk")}.

Methoden:
  leesronde  : het model leest het hele gehoor in één keer en noemt afwijkingen.
  verschillen: één vraag per tolkbeurt: dit zei de spreker, dit zei de tolk, wat klopt er niet? Plus getallen tellen.
  wegen      : elk verschil apart beoordelen met het gehoor als context; alleen de terechte blijven over.
  herstel    : eerst verkeerd verstane woorden herstellen, per spreker op grond van diens eigen woorden en het onderwerp
               (nooit met wat de ander zei, anders verdwijnen echte tolkfouten); daarna
  geheel     : het hele (herstelde) gehoor in één vraag vergelijken, tolkbeurt voor tolkbeurt.
               Opzet van de user, 2026-12-11, eerst met de hand in ChatGPT geprobeerd.

Het taalmodel draait on-prem, via Ollama (/api/chat) of een OpenAI-compatibele server zoals vLLM, met JSON-schema.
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
          "verschil. Klopt alles, dan is de lijst leeg. Geef bij elke melding na de uitleg aan of er echt een verschil is (ja "
          "of nee).")

WEGEN = ("Je beoordeelt of een melding over een tolk in een gehoor terecht is. Een eerste, overijverige controle vond een "
         "verschil tussen wat de spreker zei en wat de tolk zei; zulke controles zoeken vaak spijkers op laag water. Je kent "
         "het hele gesprek. terecht = wie alleen de tolk hoort, krijgt een ander feit dan de spreker gaf, mist een feit of "
         "hoort er een bij; een ervaren tolk zou dit herstellen. onterecht = een gewone, gangbare vertaling in deze context; "
         "synoniem, woordkeuze, toon, stijl, zinsbouw of woordenboekdetail; het feit staat elders in de tolkbeurt wel; "
         "hetzelfde getal anders geschreven; of de melding steunt op eigen kennis in plaats van op de teksten. Citeer in de "
         "toelichting eerst wat beide teksten over dit punt zeggen, en geef dan de uitkomst.")

INTRO = ("Hieronder staat het volledige transcript van een gehoor, beurt voor beurt. Elke beurt van de hoormedewerker "
         "of vreemdeling wordt direct daarna door de tolk vertaald. Vergelijk elke tolkbeurt met de beurt die zij "
         "vertaalt en geef bij elke afwijking de tolk_beurt.\n\n")

HERSTEL = ("Je krijgt de automatische spraakherkenning van een asielgehoor bij de IND. Er spreken drie mensen: de "
           "hoormedewerker (Nederlands), de vreemdeling en de tolk (vertaalt elke beurt naar de andere taal). De "
           "spraakherkenning verstaat soms woorden verkeerd: een ander woord dat er op lijkt, een verkeerd gespelde naam, een "
           "woord dat in de zin geen betekenis heeft.\n"
           "Opdracht: corrigeer alleen herkenningsfouten. Regels:\n"
           "- Corrigeer elke spreker alleen op grond van wat die spreker zelf zegt, het onderwerp van het gehoor en gewone "
           "taalkennis.\n"
           "- Gebruik NIET wat de andere spreker zei om de tolk 'goed' te maken. Als de tolk iets anders zegt dan de spreker, "
           "maar het is een normale, zinnige zin, laat het staan: dat kan een echte tolkfout zijn en die moet zichtbaar "
           "blijven.\n"
           "- Geef per correctie: beurtnummer, de oude tekst letterlijk zoals hij er staat (zo kort mogelijk), waarom, en de "
           "nieuwe tekst.\n"
           "- Twijfel je, verbeter dan niet.")

GEHEEL = ("Je krijgt het transcript van een asielgehoor bij de IND, beurt voor beurt. Elke beurt van de hoormedewerker of de "
          "vreemdeling wordt direct daarna door de tolk vertaald. Vergelijk elke tolkbeurt met de beurt die hij vertaalt. "
          "Meld alleen inhoudelijke verschillen: iets weggelaten, toegevoegd, verzacht, versterkt, of een ander feit (getal, "
          "plaats, persoon, tijd). Geen stijl of woordkeus. Geef per melding: wat de spreker zei, wat de tolk zei, de "
          "tolkbeurt en wat er anders is.")

# Herkomst (ADR-001): elke meting legt vast met welke prompts ze gemaakt is.
PROMPT_VERSIE = hashlib.sha256("\n".join([LEESRONDE, DIRECT, WEGEN, INTRO, HERSTEL, GEHEEL]).encode()).hexdigest()[:12]

AFW = {"type": "object", "properties": {"afwijkingen": {"type": "array", "items": {"type": "object", "properties": {
    "soort": {"type": "string"}, "tolk_beurt": {"type": "integer"}, "uitleg": {"type": "string"}},
    "required": ["soort", "tolk_beurt", "uitleg"]}}}, "required": ["afwijkingen"]}
# De server biedt schema-velden alfabetisch aan: eerst redeneren (analyse, uitleg, toelichting), dan pas beslissen
# (meldingen, verschil, uitkomst).
VERSCHILLEN = {"type": "object", "properties": {
    "analyse": {"type": "string"},
    "meldingen": {"type": "array", "items": {"type": "object", "properties": {
        "citaat_spreker": {"type": "string"}, "citaat_tolk": {"type": "string"}, "uitleg": {"type": "string"},
        "verschil": {"type": "string", "enum": ["ja", "nee"]}},
        "required": ["citaat_spreker", "citaat_tolk", "uitleg", "verschil"]}}}, "required": ["analyse", "meldingen"]}
# Alfabetisch: beurt, oud, reden, vervang_door -> eerst de reden, dan pas de nieuwe tekst.
CORRECTIES = {"type": "object", "properties": {"correcties": {"type": "array", "items": {"type": "object", "properties": {
    "beurt": {"type": "integer"}, "oud": {"type": "string"}, "reden": {"type": "string"},
    "vervang_door": {"type": "string"}}, "required": ["beurt", "oud", "reden", "vervang_door"]}}},
    "required": ["correcties"]}
MELDINGEN = {"type": "object", "properties": {"meldingen": {"type": "array", "items": {"type": "object", "properties": {
    "spreker": {"type": "string"}, "tolk": {"type": "string"}, "tolk_beurt": {"type": "integer"},
    "verschil": {"type": "string"}}, "required": ["spreker", "tolk", "tolk_beurt", "verschil"]}}},
    "required": ["meldingen"]}
WEGING = {"type": "object", "properties": {"toelichting": {"type": "string"},
                                           "uitkomst": {"type": "string", "enum": ["terecht", "onterecht"]}},
          "required": ["toelichting", "uitkomst"]}


class Controle:
    # Eén vaste contextgrootte voor alle vragen: een andere num_ctx laat Ollama het hele model opnieuw laden.
    # 'parallel' vragen tegelijk; de Ollama-server moet minstens zoveel slots hebben (OLLAMA_NUM_PARALLEL).
    # api 'ollama' (/api/chat) of 'openai' (/v1/chat/completions, bijv. vLLM).
    def __init__(self, model, url="http://localhost:11434", ctx=16384, parallel=1, api="ollama"):
        self.model, self.url, self.ctx, self.parallel, self.api = model, url.rstrip("/"), ctx, parallel, api
        self.afgebroken = 0      # vragen die vastliepen (afgekapte uitvoer)
        self._lock = threading.Lock()

    def chat(self, system, user, fmt, max_tokens=2000):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        if self.api == "openai":
            # Zelfde veldvolgorde als Ollama (alfabetisch), anders verandert de redeneervolgorde van het model.
            body = {"model": self.model, "messages": messages, "temperature": 0, "seed": 1, "max_tokens": max_tokens,
                    "response_format": {"type": "json_schema",
                                        "json_schema": {"name": "antwoord", "schema": alfabetisch(fmt)}}}
            pad, uit = "/v1/chat/completions", lambda r: r["choices"][0]["message"]["content"]
        else:
            body = {"model": self.model, "stream": False, "think": False, "format": fmt, "messages": messages,
                    "options": {"temperature": 0, "num_ctx": self.ctx, "seed": 1, "num_predict": max_tokens}}
            pad, uit = "/api/chat", lambda r: r["message"]["content"]
        req = urllib.request.Request(self.url + pad, json.dumps(body).encode(), {"Content-Type": "application/json"})
        return json.loads(uit(json.load(urllib.request.urlopen(req, timeout=3600))))

    def leesronde(self, beurten):
        out = self.chat(LEESRONDE, INTRO + transcript(beurten), AFW)
        return [{"tolk_beurt": a["tolk_beurt"], "wat": f"{a['soort']}: {a['uitleg']}"} for a in out["afwijkingen"]]

    def herstel(self, beurten):
        """Verkeerd verstane woorden herstellen. Geeft (herstelde beurten, correcties). Een correctie waarvan de oude tekst
        niet letterlijk in de beurt staat, wordt niet toegepast (wel bewaard, met toegepast = False)."""
        try:
            out = self.chat(HERSTEL, transcript(beurten), CORRECTIES, max_tokens=6000)["correcties"]
        except json.JSONDecodeError:
            with self._lock:
                self.afgebroken += 1
            return beurten, []
        nieuw = {b["n"]: dict(b) for b in beurten}
        for c in out:
            b = nieuw.get(c["beurt"])
            c["toegepast"] = bool(b and c["oud"] and c["oud"] in b["text"])
            if c["toegepast"]:
                b["text"] = b["text"].replace(c["oud"], c["vervang_door"], 1)
        return [nieuw[b["n"]] for b in beurten], out

    def geheel(self, beurten):
        """Het hele gehoor in één vraag: elke tolkbeurt tegen de beurt die hij vertaalt."""
        try:
            out = self.chat(GEHEEL, transcript(beurten), MELDINGEN, max_tokens=6000)["meldingen"]
        except json.JSONDecodeError:
            with self._lock:
                self.afgebroken += 1
            return []
        tolk = {b["n"] for b in beurten if b["role"] == "tolk"}
        return [{"tolk_beurt": m["tolk_beurt"], "wat": f"{m['verschil']} [{m['spreker']} | {m['tolk']}]"}
                for m in out if m["tolk_beurt"] in tolk]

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
                uit += [f"{m['uitleg']} [{m['citaat_spreker']} | {m['citaat_tolk']}]" for m in r["meldingen"]
                        if m["verschil"] == "ja"]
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

    def _samen(self, fn, taken):
        """fn op elke taak, 'parallel' tegelijk; uitkomsten in de volgorde van de taken."""
        with ThreadPoolExecutor(self.parallel) as ex:
            return list(ex.map(fn, taken))


def alfabetisch(schema):
    """Schema met de velden van elk object in alfabetische volgorde (zoals Ollama ze aanbiedt)."""
    if isinstance(schema, dict):
        return {k: ({p: alfabetisch(schema[k][p]) for p in sorted(schema[k])} if k == "properties"
                    else alfabetisch(v)) for k, v in schema.items()}
    return schema


def getallen(x):
    """Getallen in cijfers, zonder duizendtalscheiding (1.000 = 1,000 = 1000). Uitgeschreven getallen tellen niet mee."""
    return set(re.findall(r"\d+", re.sub(r"(?<=\d)[.,](?=\d{3}(?!\d))", "", x)))


def transcript(beurten):
    return "\n".join(f"[beurt {b['n']}] {b['role']} ({LANG[b['lang']]}): {b['text']}" for b in beurten)
