#!/usr/bin/env bash
# Uso: subir_llama.sh <arquivo.gguf> [args extras do llama-server]
# Sobe o llama-server só em 127.0.0.1:8080, com teto de 30 GB de RAM; preset gemma-64k (CPU).
set -euo pipefail
sudo systemctl stop llama-lab 2>/dev/null || true
GGUF="$HOME/models/$1"; shift
sudo systemd-run --unit llama-lab --uid "$(id -u)" --property=MemoryMax=30G --property=Restart=no \
  "$HOME/llama.cpp/build/bin/llama-server" -m "$GGUF" --host 127.0.0.1 --port 8080 \
  -c 65536 -np 1 -t 10 --flash-attn on --jinja -ctk f16 -ctv f16 \
  --chat-template-kwargs '{"enable_thinking":false}' "$@"
