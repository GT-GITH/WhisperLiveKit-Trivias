#!/bin/sh
# Proef: helpt Engels als tussentaal bij Turks -> Nederlands? Drie varianten (nee / naast / alleen, zie controle.py).
# Gebruik: sh proef_engels.sh dev                        start vLLM en meet de ontwikkelset (3 runs per variant)
#          sh proef_engels.sh toets <variant> [...]      pas als de keuze vastligt: toetsparen en blind gehoor
#          sh proef_engels.sh nltr <variant> [...]       controle andere richting (dev)
# Vooraf: pod_setup.sh (model in /workspace/m235) en paren_maken.py (/workspace/paren_tr.jsonl).
# vLLM blijft na afloop draaien. Uitvoer: /workspace/engels/<fase>/<variant>/run<N>, logboek engels.log.
FASE=$1; shift
T=/workspace/WhisperLiveKit-Trivias/scripts/tolkcontrole
REC=/workspace/WhisperLiveKit-Trivias/tests/e2e/recipes
R=/workspace/engels
ARGS="--api openai --url http://localhost:8000 --ctx 8192 --parallel 16"
mkdir -p "$R"
cd "$T" || exit 1
log() { echo "$(date +%H:%M:%S) $*" >> "$R/engels.log"; }

if ! curl -sf localhost:8000/v1/models >/dev/null; then
  setsid nohup /root/vllm-venv/bin/vllm serve /workspace/m235 --served-model-name q235 --port 8000 \
    --max-model-len 8192 --enable-prefix-caching --max-num-seqs 64 --tensor-parallel-size 2 \
    --gpu-memory-utilization 0.92 > "$R/vllm.log" 2>&1 &
  VLLM=$!
  until curl -sf localhost:8000/v1/models >/dev/null; do
    kill -0 $VLLM 2>/dev/null || { log "MISLUKT vLLM gestopt, zie vllm.log"; exit 1; }
    sleep 10
  done
  log "vLLM klaar"
fi

paren() {  # paren <fase> <variant> <run> <opties>
  uit=$R/$1/$2/run$3; v=$2; shift 3
  mkdir -p "$uit"
  python3 meting_paren.py /workspace/paren_tr.jsonl q235 $ARGS --engels "$v" --uit "$uit" "$@" > "$uit/paren.out" 2>&1 \
    || log "MISLUKT paren $uit"
}
gehoor() {  # gehoor <fase> <variant> <run> <recept>
  uit=$R/$1/$2/run$3; mkdir -p "$uit"
  python3 meting_gehoor.py "$REC/$4.json" q235 $ARGS --engels "$2" --uit "$uit" > "$uit/$4.out" 2>&1 \
    || log "MISLUKT gehoor $uit"
}

case $FASE in
dev)
  # Vertraging eerst, één paar tegelijk; daarna alles parallel (tijden daarvan zijn onder belasting).
  for v in nee naast alleen; do paren tijd $v 1 --richting 'tr>nl' --max 24 --tegelijk 1; done; log "tijd klaar"
  for run in 1 2 3; do
    P=""
    for v in nee naast alleen; do paren dev $v $run --richting 'tr>nl' --tegelijk 20 & P="$P $!"; done; wait $P
    log "dev run $run klaar"
  done ;;
nltr)
  for run in 1 2 3; do
    P=""
    for v in "$@"; do paren nltr $v $run --richting 'nl>tr' --max 120 --tegelijk 20 & P="$P $!"; done; wait $P
  done ;;
toets)
  for run in 1 2 3; do
    P=""
    for v in "$@"; do
      paren toets $v $run --deel toets --tegelijk 20 & P="$P $!"
      gehoor toets $v $run gehoor_tr_ontslagen_leraar & P="$P $!"
    done; wait $P
    log "toets run $run klaar"
  done ;;
esac
log "KLAAR $FASE"
