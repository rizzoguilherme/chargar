#!/usr/bin/env bash
# Fila de KV cache (q8_0 e q4_0) nos dois saltos a 32K (10 itens) para gemma e qwen36. Linha de base f16: dados/saltos_32000.jsonl.
set -uo pipefail
mkdir -p "$HOME/bench"
cd "$HOME/central-ia"
export PYTHONPATH=.:scripts
rodar() {  # rodar <rotulo-base> <gguf> <tipo-kv>
  local rot="$1-kv$3"
  "$HOME/subir_llama.sh" "$2" -c 24576 -ctk "$3" -ctv "$3"
  for i in $(seq 1 120); do curl -sf http://127.0.0.1:8080/health >/dev/null && break; sleep 5; done
  "$HOME/venv/bin/python" scripts/lab_bench.py --prova saltos --chars 32000 --n 10 --rotulo "$rot" --saida "$HOME/bench/kv_saltos_32000.jsonl"
  sudo systemctl stop llama-lab; sleep 8
  echo "FIM $rot"
}
rodar qwen36-35b Qwen3.6-35B-A3B-UD-Q4_K_M.gguf q8_0
rodar qwen36-35b Qwen3.6-35B-A3B-UD-Q4_K_M.gguf q4_0
rodar gemma4-26b gemma-4-26B-A4B-it-UD-Q4_K_M.gguf q8_0
rodar gemma4-26b gemma-4-26B-A4B-it-UD-Q4_K_M.gguf q4_0
echo "FIM KV"
