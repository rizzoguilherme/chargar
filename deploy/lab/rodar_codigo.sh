#!/usr/bin/env bash
# Uso: rodar_codigo.sh <rotulo> <arquivo.gguf> <rodadas>  -> ~/codigo/<rotulo>/resultados.csv (bench-local)
set -uo pipefail
ROT="$1"; GGUF="$2"; RODADAS="$3"
"$HOME/subir_llama.sh" "$GGUF" -c 24576
for i in $(seq 1 120); do curl -sf http://127.0.0.1:8080/health >/dev/null && break; sleep 5; done
cd "$HOME/bench-local"
"$HOME/venv/bin/python" bench.py --base-url http://127.0.0.1:8080/v1 --modelos "$ROT" --rodadas "$RODADAS" \
  --max-tokens 4096 --temperatura 0 --timeout-modelo 1500 --saida "$HOME/codigo/$ROT" --sem-aquecer --retomar
sudo systemctl stop llama-lab; sleep 8
echo "FIM $ROT"
