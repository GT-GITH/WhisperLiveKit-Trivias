"""Tolkcontrole: kern van de meetmethoden (geen productiecode; meetlat voor features/tolk-kwaliteit.md).

Een gehoor is een lijst beurten: {"n": nr, "role": hoormedewerker|vreemdeling|tolk, "lang": nl|tr|...,
"text": ..., "src": nr van de beurt die deze tolkbeurt vertaalt (alleen bij role == "tolk")}.

Methoden:
  leesronde  : het model leest het hele gehoor in één keer en noemt afwijkingen.
  verschillen: één vraag per tolkbeurt: dit zei de spreker, dit zei de tolk, wat klopt er niet? Plus getallen tellen.
  wegen      : elk verschil apart beoordelen met het gehoor als context: terecht, onterecht (valt weg) of herkenning
               (waarschijnlijk verkeerd verstaan door de spraakherkenning; blijft apart zichtbaar).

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
         "hetzelfde getal anders geschreven; of de melding steunt op eigen kennis in plaats van op de teksten. herkenning = beide "
         "teksten komen uit automatische spraakherkenning, en het verschil komt waarschijnlijk doordat die een woord verkeerd "
         "verstond: er staat een woord of naam die niet bestaat of hier nergens op slaat, en die klinkt als het woord dat je op "
         "deze plek verwacht. Een gewoon, passend woord met een ander feit (ander getal, andere plaats, zwakker of sterker) of "
         "een weggelaten of toegevoegd stuk is geen herkenningsfout maar terecht. Citeer in de toelichting eerst wat beide "
         "teksten over dit punt zeggen, zeg of het als een verkeerd verstaan woord klinkt, en geef dan de uitkomst.")

INTRO = ("Hieronder staat het volledige transcript van een gehoor, beurt voor beurt. Elke beurt van de hoormedewerker "
         "of vreemdeling wordt direct daarna door de tolk vertaald. Vergelijk elke tolkbeurt met de beurt die zij "
         "vertaalt en geef bij elke afwijking de tolk_beurt.\n\n")

# Herkomst (ADR-001): elke meting legt vast met welke prompts ze gemaakt is.
PROMPT_VERSIE = hashlib.sha256("\n".join([LEESRONDE, DIRECT, WEGEN, INTRO]).encode()).hexdigest()[:12]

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
WEGING = {"type": "object", "properties": {"toelichting": {"type": "string"},
                                           "uitkomst": {"type": "string", "enum": ["terecht", "onterecht", "herkenning"]}},
          "required": ["toelichting", "uitkomst"]}


class Controle:
    # Eén vaste contextgrootte voor alle vragen: een andere num_ctx laat Ollama het hele model opnieuw laden.
    # 'parallel' vragen tegelijk; de Ollama-server moet minstens zoveel slots hebben (OLLAMA_NUM_PARALLEL).
    # api 'ollama' (/api/chat) of 'openai' (/v1/chat/completions, bijv. vLLM).
    def __init__(self, model, url="http://localhost:11434", ctx=16384, parallel=1, api="ollama"):
        self.model, self.url, self.ctx, self.parallel, self.api = model, url.rstrip("/"), ctx, parallel, api
        self.afgebroken = 0      # vragen die vastliepen (afgekapte uitvoer)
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
                uit += [f"{m['uitleg']} [{m['citaat_spreker']} | {m['citaat_tolk']}]" for m in r["meldingen"]
                        if m["verschil"] == "ja"]
            except json.JSONDecodeError:
                with self._lock:
                    self.afgebroken += 1
            return [{"tolk_beurt": t["n"], "wat": w} for w in uit]

        taken = [t for t in beurten if t["role"] == "tolk" and t.get("src") in by]
        return [m for ms in self._samen(taak, taken) for m in ms]

    def wegen(self, beurten, verschillen):
        """Elk verschil apart wegen met het gesprek als context; de onterechte vallen weg. 'soort' scheidt een verschil
        van de tolk ("terecht") van een waarschijnlijke fout in de spraakherkenning ("herkenning")."""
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
            if r["uitkomst"] != "onterecht":
                return {"tolk_beurt": t["n"], "soort": r["uitkomst"], "wat": f"{v['wat']} -- {r['toelichting']}"}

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
