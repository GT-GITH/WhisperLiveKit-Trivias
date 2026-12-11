#!/bin/sh
# Waarom vindt Qwen3-30B via Ollama 8/8 en onder vLLM 1/8? Eén keten op één GPU, motor voor motor:
#   ollama (q4_K_M), vllm-awq, vllm-bf16 (ongecomprimeerd), vllm-bf16 met een andere JSON-dwang (STRUCT_OPT).
# Per motor: stap2.py (dezelfde vragen, uit stap 1 van Ollama) + achteraf dev-gehoor 3x fout, 1x schoon.
# Gebruik: sh verschil_30b.sh "<vllm-optie voor andere structured-output-backend>"
#   Vooraf: pod_setup.sh met AWQ=/workspace/m30awq en BF16=/workspace/m30bf16; ollama geïnstalleerd met het model.
# Uitvoer: /workspace/v30/, logboek v30.log, eind: KLAAR.
STRUCT_OPT=$1
T=/workspace/WhisperLiveKit-Trivias/scripts/tolkcontrole
DEV=/workspace/WhisperLiveKit-Trivias/tests/e2e/recipes/gehoor_tr_alevitisch.json
R=/workspace/v30
OLM=qwen3:30b-a3b-instruct-2507-q4_K_M
mkdir -p "$R"
cd "$T" || exit 1
log() { echo "$(date +%H:%M:%S) $*" >> "$R/v30.log"; }

meet() {  # meet <naam> <model> <api-opties>
  naam=$1; model=$2; shift 2
  [ -s "$R/vragen.json" ] || python3 stap2.py vragen "$DEV" "$model" "$@" --uit "$R/vragen.json" >> "$R/$naam.out" 2>&1
  [ -s "$R/antw_$naam.json" ] || python3 stap2.py antwoord "$R/vragen.json" "$model" "$@" --uit "$R/antw_$naam.json" >> "$R/$naam.out" 2>&1
  log "$naam stap2 klaar"
  for run in 1 2 3; do
    v="fout"; [ $run = 1 ] && v="fout schoon"
    mkdir -p "$R/$naam/run$run"
    python3 meting_gehoor.py "$DEV" "$model" kandidaten oordeel --varianten $v "$@" --uit "$R/$naam/run$run" \
      >> "$R/$naam.out" 2>&1
  done
  log "$naam gehoor klaar"
}

vllm() {  # vllm <naam> <map> <opties>; start de server en meet
  naam=$1; map=$2; opts=$3
  /root/vllm-venv/bin/vllm serve "$map" --served-model-name "$naam" --port 8000 --max-model-len 16384 \
    --enable-prefix-caching --max-num-seqs 32 $opts > "$R/vllm_$naam.log" 2>&1 &
  pid=$!
  until curl -sf localhost:8000/v1/models >/dev/null; do
    kill -0 $pid 2>/dev/null || { log "vLLM $naam gestopt, zie vllm_$naam.log"; return; }
    sleep 10
  done
  log "vLLM $naam klaar"
  meet "$naam" "$naam" --api openai --url http://localhost:8000 --ctx 16384 --parallel 8
  kill $pid; wait $pid 2>/dev/null
}

OLLAMA_MODELS=/root/ollama OLLAMA_NUM_PARALLEL=8 ollama serve > "$R/ollama.log" 2>&1 &
pid=$!
until curl -sf localhost:11434/api/tags >/dev/null; do sleep 2; done
log "ollama klaar"
meet ollama "$OLM" --api ollama --url http://localhost:11434 --ctx 16384 --parallel 8
kill $pid; wait $pid 2>/dev/null

until grep -q KLAAR /workspace/tolk_setup.log; do sleep 20; done  # beide vLLM-modellen binnen
vllm awq /workspace/m30awq "--gpu-memory-utilization 0.9"
vllm bf16 /workspace/m30bf16 "--gpu-memory-utilization 0.92"
vllm bf16-json /workspace/m30bf16 "--gpu-memory-utilization 0.92 $STRUCT_OPT"

python3 stap2.py vergelijk "$R/vragen.json" "$R"/antw_ollama.json "$R"/antw_awq.json "$R"/antw_bf16.json \
  "$R"/antw_bf16-json.json > "$R/vergelijk.txt" 2>&1
echo KLAAR >> "$R/v30.log"
