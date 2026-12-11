#!/bin/sh
# Meet de driestapscontrole (met controle door code) zonder en met Engelse hulpvertaling (nee / naast, zie controle.py).
# Gebruik: sh proef_engels.sh dev <variant> [...]     start vLLM; ontwikkelparen tr>nl + dev-gehoor, 3 runs
#          sh proef_engels.sh tijd <variant> [...]    vertraging, één paar tegelijk (server verder leeg)
#          sh proef_engels.sh tweestaps                één vraag + wegen, op de ontwikkelset: paren tr>nl 1x, gehoor 3x
#          sh proef_engels.sh toets                    pas als de methode vastligt: blinde gehoren live (3 runs; eerst 4, dan
#                                                      8 tegelijk), daarna achteraf + toetsparen (3 runs), dan dev nl>tr
# Vooraf: pod_setup.sh (model in /workspace/m235) en paren_maken.py (/workspace/paren_tr.jsonl).
# vLLM blijft na afloop draaien. Uitvoer: /workspace/engels/<fase>/<variant>/run<N>, logboek engels.log.
FASE=$1; shift
REPO=${REPO:-/workspace/WhisperLiveKit-Trivias}
T=$REPO/scripts/tolkcontrole
REC=$REPO/tests/e2e/recipes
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
gehoor() {  # gehoor <fase> <variant> <run> <recept> [methode]
  uit=$R/$1/$2/run$3; mkdir -p "$uit"
  python3 meting_gehoor.py "$REC/$4.json" q235 ${5:-} $ARGS --engels "$2" --uit "$uit" > "$uit/$4.out" 2>&1 \
    || log "MISLUKT gehoor $uit"
}

case $FASE in
tijd)
  for v in "$@"; do paren tijd $v 1 --richting 'tr>nl' --max 24 --tegelijk 1; done ;;
dev)
  for run in 1 2 3; do
    P=""
    for v in "$@"; do
      paren dev $v $run --methode driestaps --richting 'tr>nl' --tegelijk 25 & P="$P $!"
      gehoor dev $v $run gehoor_tr_alevitisch "kandidaten oordeel" & P="$P $!"
    done; wait $P
    log "dev run $run klaar"
  done ;;
tweestaps)
  P=""
  for run in 1 2 3; do gehoor tweestaps nee $run gehoor_tr_alevitisch & P="$P $!"; done; wait $P
  paren tweestaps nee 1 --richting 'tr>nl' --tegelijk 30 ;;
toets)
  B="gehoor_tr_ontslagen_leraar gehoor_tr_dienstweigeraar"
  live() {  # live <run>: 2 gehoren x fout/schoon = 4 tegelijk
    for rec in $B; do for v in fout schoon; do
      (uit=$R/live_$v/nee/run$1; mkdir -p "$uit"
       python3 meting_gehoor.py "$REC/$rec.json" q235 live $ARGS --varianten $v --uit "$uit" > "$uit/$rec.out" 2>&1 \
         || log "MISLUKT live $uit") & P="$P $!"
    done; done
  }
  P=""; live 1; wait $P; log "live, 4 tegelijk klaar"
  P=""; live 2; live 3; wait $P; log "live, 8 tegelijk klaar"
  for run in 1 2 3; do
    P=""; for rec in $B; do gehoor toets nee $run $rec & P="$P $!"; done
    paren toets nee $run --deel toets --tegelijk 30; wait $P
    log "toets run $run klaar"
  done
  paren dev_nltr nee 1 --richting 'nl>tr' --tegelijk 30 ;;
esac
log "KLAAR $FASE"
