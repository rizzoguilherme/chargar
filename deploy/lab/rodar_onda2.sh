#!/usr/bin/env bash
# Uso: rodar_onda2.sh <rotulo> <gguf> <modo: recusa|completo>
# recusa: so o teste de recusa. completo: recusa + raciocinio + saltos 8K + codigo (1 rodada).
set -uo pipefail
ROT="$1"; GGUF="$2"; MODO="$3"
mkdir -p "$HOME/bench"
"$HOME/subir_llama.sh" "$GGUF" -c 24576
for i in $(seq 1 120); do curl -sf http://127.0.0.1:8080/health >/dev/null && break; sleep 5; done
cd "$HOME/central-ia"
export PYTHONPATH=.:scripts
"$HOME/venv/bin/python" scripts/lab_recusa.py --rotulo "$ROT" --saida "$HOME/bench/recusa.jsonl"
if [ "$MODO" = completo ]; then
  "$HOME/venv/bin/python" scripts/lab_bench.py --prova raciocinio --rotulo "$ROT" --saida "$HOME/bench/onda2_raciocinio.jsonl"
  "$HOME/venv/bin/python" scripts/lab_bench.py --prova saltos --chars 8000 --rotulo "$ROT" --saida "$HOME/bench/onda2_saltos_8000.jsonl"
  cd "$HOME/bench-local"
  "$HOME/venv/bin/python" bench.py --base-url http://127.0.0.1:8080/v1 --modelos "$ROT" --rodadas 1 \
    --max-tokens 4096 --temperatura 0 --timeout-modelo 1500 --saida "$HOME/codigo/$ROT" --sem-aquecer --retomar
fi
sudo systemctl stop llama-lab; sleep 8
echo "FIM $ROT"
