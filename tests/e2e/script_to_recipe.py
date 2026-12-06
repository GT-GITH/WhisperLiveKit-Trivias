"""Zet een gehoorscript (Markdown, tests/e2e/scripts/<naam>.md) om naar een
recept voor build_scenarios.py met TTS-bronnen.

Het script is de bron van waarheid: pas de tekst daar aan en draai dit opnieuw.

    python tests/e2e/script_to_recipe.py                          # alle scripts
    python tests/e2e/script_to_recipe.py gehoor_tr_dienstweigeraar

Scriptformaat (zie scripts/gehoor_tr_dienstweigeraar.md):
    ## Sectiekop                         -> langere pauze vóór de eerste beurt
    12. **T (nl):** tekst                -> beurt 12, rol T, taal nl
        ⚠ **F2 — getal.** Correct: ...   -> geplante tolkfout op de beurt erboven
        vervolgregel                     -> hoort bij de toelichting van de fout

Elke uiting in reference.json krijgt `meta`: beurtnummer, rol, taal, welke
beurt ze vertaalt (tolk) en eventueel het label van de geplante tolkfout. Daarmee
is een tolk-inconsistentiecheck later meetbaar tegen bekende fouten.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE / "scripts"
RECIPES = HERE / "recipes"

# Rol -> kanaal. De tolk spreekt beide talen op één kanaal (lang + lang2).
ROLE_CHANNEL = {"H": "employee", "T": "interpreter", "V": "foreign_tr"}
ROLE_NAME = {"H": "hoormedewerker", "T": "tolk", "V": "vreemdeling"}

# Stem per (rol, taal). Piper heeft maar één Turkse stem (tr_TR-dfki); de tolk
# krijgt die iets hoger en sneller, zodat tolk en vreemdeling verschillend klinken.
VOICES = {
    ("H", "nl"): {"tts": "nl_NL-ronnie-medium"},
    ("T", "nl"): {"tts": "nl_NL-pim-medium"},
    ("T", "tr"): {"tts": "tr_TR-dfki-medium", "pitch_steps": 2.0, "length_scale": 0.92},
    ("V", "tr"): {"tts": "tr_TR-dfki-medium"},
}

SECTION_GAP_MS = 2500
# Reactietijd per beurtwissel, met een kleine deterministische variatie.
BASE_GAP_MS = {"H": 900, "T": 700, "V": 1100}

TURN_RE = re.compile(r"^(\d+)\.\s+\*\*([HTV])\s+\((\w+)\):\*\*\s+(.+?)\s*$")
ERROR_RE = re.compile(r"^\s+⚠\s+\*\*(F\d+)\s+[—-]\s+(.+?)\.\*\*\s*(.*?)\s*$")


def _plain(s: str) -> str:
    return s.replace("**", "").strip()


def parse(md: str) -> list[dict]:
    turns: list[dict] = []
    section_break = False
    last_error = None
    for line in md.splitlines():
        if line.startswith("## "):
            section_break = True
            last_error = None
            continue
        if line.startswith("---") or line.startswith("| "):
            last_error = None
        m = TURN_RE.match(line)
        if m:
            n, role, lang, text = int(m.group(1)), m.group(2), m.group(3), m.group(4)
            turns.append({"turn": n, "role": role, "lang": lang, "text": _plain(text),
                          "section_start": section_break})
            section_break = False
            last_error = None
            continue
        m = ERROR_RE.match(line)
        if m and turns:
            last_error = {"id": m.group(1), "type": m.group(2), "note": _plain(m.group(3))}
            turns[-1]["interp_error"] = last_error
            continue
        if last_error is not None and line.startswith("    ") and line.strip():
            last_error["note"] = (last_error["note"] + " " + _plain(line)).strip()
            continue
        if not line.strip():
            last_error = None
    nums = [t["turn"] for t in turns]
    if nums != list(range(1, len(nums) + 1)):
        raise ValueError(f"beurtnummers niet doorlopend: {nums}")
    return turns


def to_recipe(name: str, turns: list[dict], description: str) -> dict:
    timeline = []
    for i, t in enumerate(turns):
        voice = VOICES.get((t["role"], t["lang"]))
        if voice is None:
            raise ValueError(f"beurt {t['turn']}: geen stem voor rol {t['role']} in taal {t['lang']}")
        gap = SECTION_GAP_MS if t["section_start"] and i else BASE_GAP_MS[t["role"]] + (t["turn"] * 137) % 400
        meta = {"turn": t["turn"], "role": ROLE_NAME[t["role"]], "lang": t["lang"]}
        if t["role"] == "T" and i:
            meta["translates_turn"] = turns[i - 1]["turn"]
        if "interp_error" in t:
            meta["interp_error"] = t["interp_error"]
        timeline.append({"channel": ROLE_CHANNEL[t["role"]],
                         "source": {**voice, "text": t["text"]},
                         "gap_before_ms": gap, "meta": meta})
    return {
        "name": name,
        "description": description,
        "generated_from": f"tests/e2e/scripts/{name}.md (niet met de hand bewerken; draai script_to_recipe.py)",
        "channels": {
            "employee": {"lang": "nl"},
            "interpreter": {"lang": "nl", "lang2": "tr"},
            "foreign_tr": {"lang": "tr"},
        },
        "timeline": timeline,
    }


def main() -> None:
    wanted = set(sys.argv[1:])
    for path in sorted(SCRIPTS.glob("*.md")):
        if wanted and path.stem not in wanted:
            continue
        md = path.read_text(encoding="utf-8")
        turns = parse(md)
        title = next((l[2:].strip() for l in md.splitlines() if l.startswith("# ")), path.stem)
        errors = [t["interp_error"]["id"] for t in turns if "interp_error" in t]
        recipe = to_recipe(path.stem, turns, f"{title} -- TTS (Piper), {len(turns)} beurten, "
                                             f"geplante tolkfouten: {', '.join(errors) or 'geen'}.")
        out = RECIPES / f"{path.stem}.json"
        out.write_text(json.dumps(recipe, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{path.name}: {len(turns)} beurten, fouten {errors} -> {out.relative_to(HERE)}")


if __name__ == "__main__":
    main()
