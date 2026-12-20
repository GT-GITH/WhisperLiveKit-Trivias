#!/bin/bash
# Eenmalig op de pod: omgeving en modellen (vaste revisies).
set -e
cd /root/ctx; mkdir -p modellen uit
command -v uv >/dev/null || pip install -q --break-system-packages uv; uv venv -q --python 3.12 --seed /root/venv; uv pip install -q --python /root/venv/bin/python vllm "huggingface_hub[hf_xet]"
echo "vllm $(/root/venv/bin/python -c 'import importlib.metadata as m; print(m.version("vllm"))')"
grep '^zet ' draai_modellen.sh | while read -r _ n repo rev _; do
  /root/venv/bin/hf download "$repo" --revision "$(curl -s https://huggingface.co/api/models/$repo/revision/$rev | /root/venv/bin/python -c 'import json,sys; print(json.load(sys.stdin)["sha"])')" --local-dir "modellen/$n" > /dev/null && echo "$n $(du -sh modellen/$n | cut -f1)"
done
echo OPZET-KLAAR
