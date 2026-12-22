#!/bin/bash
# Proef automatische contextcorrectie in de ECHTE app, zonder mens (2026-12-23).
# Op één L40S: Gemma 4 31B (nadenken, profiel gemma-4-31b-nadenken) via vLLM naast de Trivias-server,
# modus automatisch. De drie testgehoren (Piper-stemmen, opnieuw gebouwd uit de recepten) gaan zoals de
# browser door de server: Stop -> automatische Ververs -> contextcontrole; daarna een handmatige Ververs
# (hergebruik van antwoorden), Vaststellen + verify, verslag, praktijkrapport. Alles naar $UIT.
#
#   bash scripts/context/proef_automatisch.sh <stap>      stappen: vllm | gehoren | server | draai | alles
# Vooraf: init.sh --setup (REMOTE_BRANCH/LOCAL_BRANCH=feature/status-scheiding). Lange stappen detached starten.
set -u
APP=/workspace/WhisperLiveKit-Trivias
UIT=/workspace/proef
PY=$APP/.venv/bin/python
E2E=/workspace/e2e-venv/bin/python
MODEL=google/gemma-4-31B-it-qat-w4a16-ct
REV=52f3f65b
PORT_LLM=18011
GEHOREN="gehoor_tr_alevitisch gehoor_tr_dienstweigeraar gehoor_tr_ontslagen_leraar"
mkdir -p $UIT
log() { echo "[proef $(date +%H:%M:%S)] $*" | tee -a $UIT/verloop.log; }

stap_vllm() {
  command -v uv >/dev/null || pip install -q --break-system-packages uv
  [ -x /root/venv/bin/vllm ] || { uv venv -q --python 3.12 --seed /root/venv && uv pip install -q --python /root/venv/bin/python vllm "huggingface_hub[hf_xet]"; }
  sha=$(curl -s https://huggingface.co/api/models/$MODEL/revision/$REV | /root/venv/bin/python -c 'import json,sys; print(json.load(sys.stdin)["sha"])')
  /root/venv/bin/hf download $MODEL --revision "$sha" --local-dir /root/g31 > /dev/null
  log "vllm $(/root/venv/bin/python -c 'import importlib.metadata as m; print(m.version("vllm"))'), model $sha $(du -sh /root/g31 | cut -f1)"
  echo VLLM-KLAAR
}

stap_gehoren() {
  [ -x $E2E ] || { uv venv -q --python 3.12 --seed /workspace/e2e-venv && uv pip install -q --python $E2E soundfile librosa piper-tts websockets numpy; }
  cd $APP && $E2E tests/e2e/build_scenarios.py $GEHOREN 2>&1 | tail -5
  for g in $GEHOREN; do ls $APP/tests/e2e/scenarios/$g/reference.json >/dev/null || { log "gehoor $g ontbreekt"; exit 1; }; done
  log "gehoren gebouwd"
  echo GEHOREN-KLAAR
}

stap_server() {
  # vLLM: 0.62 van 48 GB, zodat Whisper ernaast past (gemeten in asr_meet.sh: piek app 16,8 GB)
  nohup /root/venv/bin/vllm serve /root/g31 --served-model-name $MODEL --port $PORT_LLM --max-model-len 8192 \
    --gpu-memory-utilization 0.62 --max-num-seqs 32 --reasoning-parser gemma4 \
    --limit-mm-per-prompt '{"image":0,"video":0,"audio":0}' > $UIT/vllm.log 2>&1 &
  echo $! > $UIT/vllm.pid
  until curl -sf localhost:$PORT_LLM/health >/dev/null; do kill -0 "$(cat $UIT/vllm.pid)" || { log "vLLM gestopt"; tail -5 $UIT/vllm.log; exit 1; }; sleep 5; done
  log "vLLM klaar"
  cd $APP
  # testaccount voor de runner: wachtwoord alleen in een bestand op de pod, nooit in de uitvoer
  if [ ! -f /root/.proef_e2e ]; then
    pw=$(openssl rand -hex 16); printf "%s" "$pw" | .venv/bin/wlk-user add proef --role admin --role user --password-stdin > /dev/null  # user = opnemen
    printf 'export TRIVIAS_E2E_USER=proef TRIVIAS_E2E_PASSWORD=%s\n' "$pw" > /root/.proef_e2e; chmod 600 /root/.proef_e2e
  fi
  CONTEXT_LLM_URL=http://127.0.0.1:$PORT_LLM/v1 CONTEXT_MODUS=automatisch LLM_ENABLED=0 NLLB_ENABLED=0 \
    REMOTE_BRANCH=feature/status-scheiding LOCAL_BRANCH=feature/status-scheiding bash scripts/init.sh --start > $UIT/init_start.log 2>&1 &
  until curl -s -o /dev/null -w "%{http_code}" localhost:8000/ | grep -qE "^(200|30.|401)$"; do sleep 5; done  # / staat achter inloggen
  grep -h "CONTEXT" /workspace/trivias.log | tail -3 | tee -a $UIT/verloop.log
  echo SERVER-KLAAR
}

geheugen() { while true; do nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits >> $UIT/gpu.txt; sleep 2; done; }

stap_draai() {
  source /root/.proef_e2e
  cd $APP
  geheugen & g=$!
  for gh in $GEHOREN; do
    log "start $gh"
    $E2E tests/e2e/run_e2e.py $gh --speed 1 > $UIT/e2e_$gh.log 2>&1
    sid=$(grep -o "session=[0-9a-f-]*" $UIT/e2e_$gh.log | head -1 | cut -d= -f2)
    echo "$gh $sid" >> $UIT/sessies.txt
    log "$gh klaar: sessie $sid"
  done
  # wachten tot elke contextcontrole klaar is, dan alles vastleggen (proef_verzamel.py)
  $E2E tests/e2e/proef_verzamel.py $UIT 2>&1 | tee -a $UIT/verloop.log
  kill $g
  log "GPU-piek $(sort -n $UIT/gpu.txt | tail -1) MiB"
  grep -cE "Traceback|\[BATCH\]\[FAILED\]|CUDA out of memory" /workspace/trivias.log | sed 's/^/serverlog-fouten: /' | tee -a $UIT/verloop.log
  echo DRAAI-KLAAR
}

case "${1:-}" in
  vllm) stap_vllm ;; gehoren) stap_gehoren ;; server) stap_server ;; draai) stap_draai ;;
  alles) stap_vllm && stap_gehoren && stap_server && stap_draai ;;
  *) echo "stap: vllm | gehoren | server | draai | alles"; exit 2 ;;
esac
