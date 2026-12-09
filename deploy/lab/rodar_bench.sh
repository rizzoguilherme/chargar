#!/usr/bin/env bash
# Uso: rodar_bench.sh <rotulo> <arquivo.gguf> [args extras do llama-server]
# Sobe o modelo (ctx 24576), roda raciocinio, saltos 8K/32K chars e llama-bench; grava em ~/bench/.
set -uo pipefail
ROT="$1"; GGUF="$2"; shift 2
mkdir -p "$HOME/bench"
"$HOME/subir_llama.sh" "$GGUF" -c 24576 "$@"
for i in $(seq 1 120); do curl -sf http://127.0.0.1:8080/health >/dev/null && break; sleep 5; done
cd "$HOME/central-ia"
PYTHONPATH=.:scripts "$HOME/venv/bin/python" scripts/lab_bench.py --prova raciocinio --rotulo "$ROT" --saida "$HOME/bench/raciocinio.jsonl"
for CH in 8000 32000; do
  PYTHONPATH=.:scripts "$HOME/venv/bin/python" scripts/lab_bench.py --prova saltos --chars "$CH" --n "$([ "$CH" = 32000 ] && echo 10 || echo 0)" --rotulo "$ROT" --saida "$HOME/bench/saltos_$CH.jsonl"
done
sudo systemctl stop llama-lab; sleep 8
"$HOME/llama.cpp/build/bin/llama-bench" -m "$HOME/models/$GGUF" -t 10 -p 512 -n 128 -o csv > "$HOME/bench/speed_$ROT.csv" 2>> "$HOME/bench/speed_err.log"
echo "FIM $ROT"
