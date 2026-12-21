#!/bin/bash
# Draait op de pod: per configuratie vLLM starten, dezelfde 552 vragen stellen, versie/geheugen/tijd vastleggen, stoppen.
#   bash draai_modellen.sh <configuratie> [<configuratie> ...]      ZADEN="1" DENK="nee ja" MAX=1000000
# Configuratie = naam uit de tabel hieronder. Uitvoer: /root/ctx/uit/<naam>/
set -u
cd /root/ctx
declare -A REPO REV SOORT
zet() { REPO[$1]=$2; REV[$1]=$3; SOORT[$1]=$4; }
zet g31-4bit  google/gemma-4-31B-it-qat-w4a16-ct        52f3f65b gemma
zet q27-8bit  Qwen/Qwen3.8-27B-FP8                      c3a462cc qwen
zet g26-8bit  RedHatAI/gemma-4-26B-A4B-it-FP8-dynamic   24225d6f gemma
zet g26-4bit  cyankiwi/gemma-4-26B-A4B-it-qat-AWQ-INT4  76373001 gemma
zet q27-4bit  RedHatAI/Qwen3.8-27B-INT4                 23af0959 qwen
zet g12-4bit  google/gemma-4-12B-it-qat-w4a16-ct        1d2c2d7f gemma
ZADEN=${ZADEN:-1}; DENK=${DENK:-"nee ja"}; MAX=${MAX:-1000000}; MEM=${MEM:-0.90}; EXTRA=${EXTRA:-}; LABEL=${LABEL:-}
BIN=/root/venv/bin
for n in "$@"; do
  u=uit/$n$LABEL; mkdir -p "$u"
  [ "${SOORT[$n]}" = gemma ] && parser=gemma4 || parser=qwen3
  $BIN/vllm serve "modellen/$n" --served-model-name "$n" --port 18011 --max-model-len 8192 --gpu-memory-utilization "$MEM" \
    --max-num-seqs 32 --reasoning-parser $parser --limit-mm-per-prompt '{"image":0,"video":0,"audio":0}' $EXTRA > "$u/vllm.log" 2>&1 &
  pid=$!
  t0=$(date +%s)
  until curl -sf localhost:18011/health >/dev/null; do
    kill -0 $pid 2>/dev/null || { echo "$n: vLLM gestopt"; tail -5 "$u/vllm.log"; continue 2; }
    [ $(($(date +%s) - t0)) -gt 900 ] && { echo "$n: start duurt te lang"; kill $pid; wait $pid; continue 2; }
    sleep 3
  done
  echo "$n klaar na $(($(date +%s) - t0))s"
  { echo "repo=${REPO[$n]} revisie=${REV[$n]}"; $BIN/python -V; $BIN/pip list 2>/dev/null | grep -iE '^(vllm|torch|transformers|compressed-tensors) '
    nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used --format=csv; tr '\0' ' ' < /proc/$pid/cmdline
    grep -E 'Model loading took|KV cache|Maximum concurrency' "$u/vllm.log"; sha256sum vragen.json modellen/$n/config.json; } > "$u/omgeving.txt" 2>&1
  for z in $ZADEN; do for d in $DENK; do
    case ${SOORT[$n]}-$d in
      gemma-*)  inst='{"temperature":1.0,"top_p":0.95,"top_k":64}' ;;
      qwen-ja)  inst='{"temperature":1.0,"top_p":0.95,"top_k":20}' ;;
      qwen-nee) inst='{"temperature":0.7,"top_p":0.8,"top_k":20,"presence_penalty":1.5}' ;;
    esac
    [ $d = ja ] && vlag=--denk || vlag=
    $BIN/python context_lokaal.py draai --url http://localhost:18011 vragen.json "$u/denk-$d-r$z.jsonl" --model "$n" --zaad "$z" --max "$MAX" --instelling "$inst" $vlag 2>&1 | tail -1 | tee -a "$u/tijden.jsonl"
  done; done
  kill $pid; wait $pid 2>/dev/null; sleep 3
done
echo KLAAR
