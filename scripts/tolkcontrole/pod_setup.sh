#!/bin/sh
# Zet een verse GPU-pod klaar voor tolkcontrole-metingen: vLLM (eigen venv) + deze repo + modellen.
# Gebruik: sh pod_setup.sh repo=map [repo=map ...]
#   bijv. sh pod_setup.sh QuantTrio/Qwen3-235B-A22B-Instruct-2507-AWQ=/workspace/m235
# Start los van de sessie (setsid nohup sh pod_setup.sh ... &) en volg /workspace/tolk_setup.log tot KLAAR.
set -e
BRANCH=${BRANCH:-feature/gehoorscript-tts}
{
  [ -x /root/vllm-venv/bin/vllm ] || { python3 -m venv /root/vllm-venv && /root/vllm-venv/bin/pip install -q vllm hf_transfer; }
  [ -d /workspace/WhisperLiveKit-Trivias ] ||
    git clone -q -b "$BRANCH" https://github.com/GT-GITH/WhisperLiveKit-Trivias.git /workspace/WhisperLiveKit-Trivias
  for rm in "$@"; do
    HF_HUB_ENABLE_HF_TRANSFER=1 /root/vllm-venv/bin/hf download "${rm%%=*}" --local-dir "${rm#*=}" >/dev/null
    echo "model ${rm%%=*} -> ${rm#*=} $(du -sh "${rm#*=}" | cut -f1)"
  done
  echo KLAAR
} > /workspace/tolk_setup.log 2>&1
