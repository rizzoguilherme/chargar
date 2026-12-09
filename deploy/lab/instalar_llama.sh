#!/usr/bin/env bash
# Compila llama.cpp só CPU (Zen 4, AVX-512) e prepara o venv de download. Sem segredos.
set -euo pipefail
cd "$HOME"
[ -d llama.cpp ] || git clone --depth 1 https://github.com/ggml-org/llama.cpp
cd llama.cpp
cmake -B build -DGGML_NATIVE=ON -DGGML_CUDA=OFF -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF
cmake --build build --config Release -j 10 --target llama-server llama-bench llama-cli llama-perplexity
git rev-parse HEAD > "$HOME/llama-cpp-commit.txt"
python3 -m venv "$HOME/venv-hf"
"$HOME/venv-hf/bin/pip" install --quiet huggingface_hub hf_transfer
echo BUILD_OK
