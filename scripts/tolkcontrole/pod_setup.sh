#!/bin/sh
# Zet een verse GPU-pod klaar voor tolkcontrole-metingen: Ollama + modellen + deze repo.
# Gebruik: sh pod_setup.sh [model ...]   (standaard qwen3:30b-a3b-instruct-2507-q4_K_M)
# Modellen komen in $OLLAMA_MODELS (standaard /workspace/.ollama-models: blijft op een netwerkvolume bewaard).
# Start los van de sessie (setsid nohup sh pod_setup.sh ... &) en volg /workspace/tolk_setup.log tot KLAAR.
set -e
MODELS=${*:-qwen3:30b-a3b-instruct-2507-q4_K_M}
BRANCH=${BRANCH:-feature/gehoorscript-tts}
export OLLAMA_MODELS=${OLLAMA_MODELS:-/workspace/.ollama-models}
{
  command -v zstd >/dev/null || (apt-get update -qq && apt-get install -y -qq zstd >/dev/null)
  command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
  pgrep -x ollama >/dev/null || (nohup ollama serve > /workspace/ollama.log 2>&1 &)
  sleep 5
  [ -d /workspace/WhisperLiveKit-Trivias ] ||
    git clone -q -b "$BRANCH" https://github.com/GT-GITH/WhisperLiveKit-Trivias.git /workspace/WhisperLiveKit-Trivias
  for m in $MODELS; do ollama pull "$m"; done
  echo KLAAR
} > /workspace/tolk_setup.log 2>&1
