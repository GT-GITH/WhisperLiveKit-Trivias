#!/bin/bash
# Op de L40S: batch-spraakherkenning (dienstweigeraar, 3 kanalen) 1) alleen, 2) met geladen taalmodel, 3) met taalmodel onder belasting.
cd /root/asr
export LD_LIBRARY_PATH=$(ls -d /root/asr/venv/lib/python3.12/site-packages/nvidia/*/lib | tr '\n' ':')
A="employee=nl=wav/employee.wav interpreter=nl=wav/interpreter.wav foreign_tr=tr=wav/foreign_tr.wav"
# tolk spreekt nl en tr; vaste taal per kanaal is hier een benadering, gelijk in alle metingen
geheugen() { while true; do nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits >> "$1"; sleep 1; done; }
run() { geheugen gpu_$1.txt & g=$!; venv/bin/python asr_gelijktijdig.py $1 asr_$1.json $A 2>&1 | grep -v Warning; kill $g; }
run alleen
run alleen2
cd /root/ctx
PATH=/root/venv/bin:$PATH /root/venv/bin/vllm serve modellen/g31-4bit --served-model-name g31-4bit --port 18011 --max-model-len 8192 --gpu-memory-utilization 0.62 \
  --max-num-seqs 32 --reasoning-parser gemma4 --limit-mm-per-prompt '{"image":0,"video":0,"audio":0}' > /root/asr/vllm.log 2>&1 &
v=$!
until curl -sf localhost:18011/health >/dev/null; do kill -0 $v || { echo "vLLM gestopt"; tail -5 /root/asr/vllm.log; exit 1; }; sleep 3; done
grep -E "Model loading took|KV cache size" /root/asr/vllm.log
cd /root/asr; run llm_geladen
cd /root/ctx; /root/venv/bin/python context_lokaal.py draai --url http://localhost:18011 vragen.json /root/asr/belasting.jsonl --model g31-4bit --denk --zaad 9 --max 400 \
  --instelling '{"temperature":1.0,"top_p":0.95,"top_k":64}' > /root/asr/belasting.log 2>&1 &
b=$!; sleep 20
cd /root/asr; run llm_belast
kill $b; wait $b 2>/dev/null; tail -1 belasting.log
kill $v; wait $v 2>/dev/null
for f in gpu_*.txt; do echo "$f piek $(sort -n $f | tail -1) MiB"; done
echo ASR-KLAAR
