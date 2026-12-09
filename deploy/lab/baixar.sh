#!/usr/bin/env bash
# Uso: baixar.sh <repo-HF> <arquivo-GGUF>  -> ~/models/ (sem trust_remote_code; só GGUF)
set -euo pipefail
mkdir -p "$HOME/models"
HF_HUB_ENABLE_HF_TRANSFER=1 "$HOME/venv-hf/bin/hf" download "$1" "$2" --local-dir "$HOME/models"
sha256sum "$HOME/models/$2" | tee -a "$HOME/models/SHA256.txt"
