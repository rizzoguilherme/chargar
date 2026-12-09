#!/bin/bash
# Prepara a e5 para o Chargar: Docker, imagem do sandbox e unidade systemd (sem iniciar).
# Rodar na e5, na pasta do código: sudo bash deploy/chargar-e5.sh
# Não toca no OmniRoute nem no wa-receiver, e não cria nem lê segredos.
set -euo pipefail

cd "$(dirname "$0")/.."
apt-get update -qq
apt-get install -y -qq docker.io
usermod -aG docker ubuntu
systemctl enable --now docker
docker pull -q python:3.12-slim
install -m 644 deploy/central-ia-chargar.service /etc/systemd/system/
systemctl daemon-reload
echo "Pronto. Falta: .env/telegram.txt (bot de TESTE), .env/omniroute_chargar.key,"
echo ".env/mcp_casa.key, .env/gru_worker.key, .env/hosts.env (GRU_WORKER_URL=http://<IP-E2>:8710)"
echo "e .env/mcp-servers.json (copie deploy/chargar-mcp-servers.example.json trocando <IP-PC>); depois:"
echo "sudo systemctl enable --now central-ia-chargar"
