#!/bin/sh
# Fase A van het tolkcontrole-plan (features/tolk-kwaliteit.md) voor één model op vLLM, in één keten:
#   live1  : één gehoor tegelijk, beurt voor beurt (vertraging per tolkbeurt)
#   live4  : 4 gehoren tegelijk (dev/blind x fout/schoon), scripttekst
#   live8  : 8 tegelijk: 4 op Whisper-tekst + 4 herhaling op scripttekst
#   achteraf: 3 runs op scripttekst en 3 op Whisper-tekst, beide gehoren
#   paren  : 160 dev-paren, 3 runs
# Gebruik: sh fase_a.sh <naam> <modelmap> "<extra vllm-opties>"
#   Vooraf: pod_setup.sh, /workspace/paren_tr.jsonl (paren_maken.py); Whisper-tekst in /workspace/asr_beurten.json
#   (de keten wacht daarop vóór live8). Uitvoer: /workspace/fase_a/<naam>/, logboek fase_a.log, eind: KLAAR <naam>.
NAAM=$1; MAP=$2; OPTS=$3
T=/workspace/WhisperLiveKit-Trivias/scripts/tolkcontrole
REC=/workspace/WhisperLiveKit-Trivias/tests/e2e/recipes
R=/workspace/fase_a/$NAAM
PY=python3
ARGS="--api openai --url http://localhost:8000 --ctx 8192 --parallel 16"
mkdir -p "$R"
cd "$T" || exit 1
log() { echo "$(date +%H:%M:%S) $*" >> "$R/fase_a.log"; }

/root/vllm-venv/bin/vllm serve "$MAP" --served-model-name "$NAAM" --port 8000 --max-model-len 8192 \
  --enable-prefix-caching --max-num-seqs 32 $OPTS > "$R/vllm.log" 2>&1 &
VLLM=$!
until curl -sf localhost:8000/v1/models >/dev/null; do
  kill -0 $VLLM 2>/dev/null || { log "vLLM gestopt, zie vllm.log"; echo "MISLUKT $NAAM" >> "$R/fase_a.log"; exit 1; }
  sleep 10
done
log "vLLM klaar"

g() {  # g <uitmap> <recept> <methode> [opties]
  uit=$1; rec=$2; m=$3; shift 3
  mkdir -p "$R/$uit"
  $PY meting_gehoor.py "$REC/$rec.json" "$NAAM" $m $ARGS --uit "$R/$uit" "$@" >> "$R/$uit/$rec.out" 2>&1
}
D=gehoor_tr_alevitisch; B=gehoor_tr_ontslagen_leraar

g live1 $D live --varianten fout; log "live1 klaar"

# wacht alleen op de metingen: een kale 'wait' wacht ook op de vLLM-server en blijft dan eeuwig hangen
P=""
for rec in $D $B; do for v in fout schoon; do g live4_$v $rec live --varianten $v & P="$P $!"; done; done; wait $P
log "live4 klaar"

until [ -s /workspace/asr_beurten.json ]; do sleep 20; done
P=""
for rec in $D $B; do for v in fout schoon; do
  g live8_asr_$v $rec live --varianten $v --tekst /workspace/asr_beurten.json & P="$P $!"
  g live8_script_$v $rec live --varianten $v & P="$P $!"
done; done; wait $P
log "live8 klaar"

for run in 1 2 3; do for rec in $D $B; do
  g achteraf$run $rec "kandidaten oordeel"
  g achteraf$run $rec "kandidaten oordeel" --tekst /workspace/asr_beurten.json
done; done
log "achteraf klaar"

for run in 1 2 3; do
  mkdir -p "$R/paren$run"
  $PY meting_paren.py /workspace/paren_tr.jsonl "$NAAM" --deel dev --max 160 $ARGS --uit "$R/paren$run" \
    > "$R/paren$run/paren.out" 2>&1
done
log "paren klaar"

kill $VLLM; wait $VLLM 2>/dev/null
echo "KLAAR $NAAM" >> "$R/fase_a.log"
