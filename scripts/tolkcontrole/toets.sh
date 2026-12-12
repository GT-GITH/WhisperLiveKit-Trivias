#!/bin/sh
# Meet de tolkcontrole op Whisper-tekst (Qwen3-235B op vLLM, 2 GPU's).
# Gebruik: sh toets.sh klein      v1: kleine modellen, alleen stap 1 + live-regel (zie hieronder)
#          sh toets.sh b2         plan B stap 2: live + audiozeef op de bekende gehoren (zie audio_toets.py zeef)
#          sh toets.sh dev <run>   bekende gehoren, live, op Whisper- en Qwen3-ASR-tekst = 12 tegelijk (hierop mag nog
#                                  bijgesteld worden); samenvoegen met tweede_lezing.py
#          sh toets.sh herstel <run> bekende gehoren, achteraf op Whisper-tekst: eerst verkeerd verstaan herstellen, dan
#                                  controle (hele gehoor in één vraag)
#          sh toets.sh blind       pas als de methode vastligt: blind gehoor, 3 runs live (8 gehoren tegelijk), daarna
#                                  achteraf op Whisper- en scripttekst en 1x de toetsparen
# Vooraf: pod_setup.sh (model in /workspace/m235) en voor 'blind' /workspace/paren_tr.jsonl (paren_maken.py). De
# Whisper-tekst staat in asr_beurten.json (asr_naar_beurten.py). vLLM blijft na afloop draaien.
# Uitvoer: /workspace/toets/<fase>/run<N>, logboek toets.log, eind: KLAAR <fase>. Samenvatten: samenvatting.py.
FASE=$1; RUN=${2:-1}
REPO=/workspace/WhisperLiveKit-Trivias
M235=${M235:-/workspace/m235}  # modelmap; op een pod met grote containerschijf bijv. /root/m235
R=/workspace/toets
ARGS="--api openai --url http://localhost:8000 --parallel 16"
ASR="--tekst asr_beurten.json"
QWEN="--tekst qwen_beurten.json"   # tweede lezing (tweede_lezing_asr.py)
BEKEND="gehoor_tr_alevitisch gehoor_tr_ontslagen_leraar gehoor_tr_dienstweigeraar"
BLIND=gehoor_tr_bedreigde_vrouw
mkdir -p "$R"
cd $REPO/scripts/tolkcontrole || exit 1
log() { echo "$(date +%H:%M:%S) $*" >> "$R/toets.log"; }

if [ "$FASE" != klein ] && ! curl -sf localhost:8000/v1/models >/dev/null; then  # klein start zelf per model
  setsid nohup /root/vllm-venv/bin/vllm serve $M235 --served-model-name q235 --port 8000 \
    --max-model-len 16384 --enable-prefix-caching --max-num-seqs 64 --tensor-parallel-size 2 \
    --gpu-memory-utilization 0.92 > "$R/vllm.log" 2>&1 &
  VLLM=$!
  until curl -sf localhost:8000/v1/models >/dev/null; do
    kill -0 $VLLM 2>/dev/null || { log "MISLUKT vLLM gestopt, zie vllm.log"; exit 1; }
    sleep 10
  done
  log "vLLM klaar"
fi

P=""
g() {  # g <map> <recept> <variant> <opties>: op de achtergrond, pid in P (geen kale wait: die wacht ook op vLLM)
  uit=$R/$1; rec=$2; v=$3; shift 3
  mkdir -p "$uit"
  python3 meting_gehoor.py "$REPO/tests/e2e/recipes/$rec.json" q235 $ARGS --varianten $v --uit "$uit" "$@" \
    > "$uit/$rec.$v.out" 2>&1 || log "MISLUKT $uit $rec $v" &
  P="$P $!"
}

case $FASE in
dev)
  for rec in $BEKEND; do for v in fout schoon; do g dev_$v/run$RUN $rec $v --methoden live $ASR; g dev_$v/run$RUN $rec $v --methoden live $QWEN
  done; done; wait $P ;;
b2)  # plan B, stap 2: live (taalmodel met 'misschien'-velden), 3 gehoren x fout/schoon x 2 runs = 12 tegelijk; dan
     # vLLM stoppen en de audiozeef (Whisper large-v3, HF) over alle meldingen; samenvatten: samenvatting.py $R/b2_zeef
  for rec in $BEKEND; do for v in fout schoon; do for run in 1 2; do g b2/live_$v/run$run $rec $v --methoden live $ASR
  done; done; done; wait $P; log "b2 live klaar"
  pkill -f "vllm serve $M235"
  until [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | sort -n | tail -1)" -lt 2000 ]; do sleep 5; done
  # Whisper in de vLLM-venv (nieuwe torch, ook op Blackwell); soundfile erbij
  /root/vllm-venv/bin/pip install -q soundfile
  HF_HUB_ENABLE_HF_TRANSFER=0 HF_HOME=/workspace/.cache/huggingface /root/vllm-venv/bin/python audio_toets.py zeef "$R/b2" --uit "$R/b2_zeef" > "$R/b2_zeef.out" 2>&1 || log "MISLUKT zeef" ;;
klein)  # v1 (lichte hardware): alleen stap 1 + live-regel, per klein model; vLLM krijgt 28 GB (= 48 GB-kaart min
        # Whisper ~17 GB plus marge). Modellen in /root/<naam> (pod_setup.sh). Samenvatten per model:
        # samenvatting.py $R/klein/<naam> asr_beurten.json --duidelijk
  for M in q30b q14b q8b; do
    setsid nohup /root/vllm-venv/bin/vllm serve /root/$M --served-model-name $M --port 8000 --max-model-len 8192       --enable-prefix-caching --max-num-seqs 64 --gpu-memory-utilization 0.35 > "$R/vllm_$M.log" 2>&1 &
    V=$!
    until curl -sf localhost:8000/v1/models >/dev/null; do
      kill -0 $V 2>/dev/null || { log "MISLUKT vLLM $M, zie vllm_$M.log"; continue 2; }
      sleep 5
    done
    log "$M klaar, GPU $(nvidia-smi --query-gpu=memory.used --format=csv,noheader)"
    P=""
    for rec in $BEKEND; do for v in fout schoon; do for run in 1 2; do
      uit=$R/klein/$M/live_$v/run$run; mkdir -p "$uit"
      python3 meting_gehoor.py "$REPO/tests/e2e/recipes/$rec.json" $M --api openai --url http://localhost:8000         --parallel 16 --varianten $v --uit "$uit" --methoden live_stap1 $ASR > "$uit/$rec.$v.out" 2>&1         || log "MISLUKT $M $rec $v $run" &
      P="$P $!"
    done; done; done
    wait $P; log "$M meting klaar"
    kill $V; while kill -0 $V 2>/dev/null; do sleep 2; done
  done ;;
herstel)
  for rec in $BEKEND; do for v in fout schoon; do g herstel_$v/run$RUN $rec $v --methoden herstel $ASR
  done; done; wait $P ;;
blind)
  for v in fout schoon; do
    for run in 1 2 3; do g blind_$v/run$run $BLIND $v --methoden live $ASR; done
    g belasting_$v/run1 gehoor_tr_dienstweigeraar $v --methoden live $ASR
  done; wait $P; log "blind live klaar"
  P=""
  for run in 1 2 3; do for v in fout schoon; do
    g achteraf_$v/run$run $BLIND $v $ASR
    g script_$v/run$run $BLIND $v
  done; done; wait $P; log "blind achteraf klaar"
  mkdir -p "$R/paren/run1"
  python3 meting_paren.py /workspace/paren_tr.jsonl q235 $ARGS --deel toets --tegelijk 30 --uit "$R/paren/run1" \
    > "$R/paren/run1/paren.out" 2>&1 || log "MISLUKT paren" ;;
esac
log "KLAAR $FASE $RUN"
