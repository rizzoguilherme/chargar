#!/usr/bin/env bash
# Move o ASR (Whisper) do PC para a e5. O DONO roda, na raiz do repo: bash scripts/instalar-asr-e5.sh
# Cria .venv-asr (faster-whisper + av==18.1.0, a versao do PC; av 19 quebra o faster-whisper 1.2.1), instala a
# unidade `central-ia-asr` (127.0.0.1:8081), cria .env/asr.key se faltar e aponta CHARGAR_ASR_URL/CHARGAR_ASR_TOKEN_FILE
# em .env/hosts.env para ela (com backup; so essas duas linhas mudam). Reinicia o Chargar. O ASR do PC fica como esta.
set -euo pipefail

IP=$(grep -i 'E5' .env/hosts-tailscale.txt | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1)
[ -n "$IP" ] || { echo "IP da e5 não encontrado em .env/hosts-tailscale.txt" >&2; exit 1; }
KEY="$HOME/.ssh/oracle_vm_central_ia.key"
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes)
SCP=(scp -i "$KEY" -o IdentitiesOnly=yes)

"${SCP[@]}" -q central_ia/asr_server.py "ubuntu@$IP:/home/ubuntu/central-ia/central_ia/"
"${SCP[@]}" -q deploy/central-ia-asr.service "ubuntu@$IP:/tmp/central-ia-asr.service"
"${SSH[@]}" "ubuntu@$IP" 'bash -s' <<'REMOTE'
set -euo pipefail
cd /home/ubuntu/central-ia
[ -d .venv-asr ] || python3 -m venv .venv-asr
.venv-asr/bin/pip install -q faster-whisper "av==18.1.0"
[ -s .env/asr.key ] || python3 -c "import secrets;print(secrets.token_urlsafe(48),end='')" > .env/asr.key
chmod 600 .env/asr.key
# Baixa o modelo uma vez (a unidade roda com local_files_only).
.venv-asr/bin/python -c "from faster_whisper import WhisperModel; WhisperModel('large-v3-turbo', device='cpu', compute_type='int8')"
sudo cp /tmp/central-ia-asr.service /etc/systemd/system/central-ia-asr.service
sudo systemctl daemon-reload && sudo systemctl enable --now central-ia-asr
sleep 5; systemctl is-active central-ia-asr
cp .env/hosts.env ".env/hosts.env.bak-asr-$(date +%Y%m%d%H%M)"
sed -i -E 's|^(CHARGAR_ASR_URL=).*|\1http://127.0.0.1:8081|; s|^(CHARGAR_ASR_TOKEN_FILE=).*|\1/home/ubuntu/central-ia/.env/asr.key|' .env/hosts.env
grep -c -E '^CHARGAR_ASR_(URL|TOKEN_FILE)=' .env/hosts.env || true
sudo systemctl restart central-ia-chargar; sleep 4; systemctl is-active central-ia-chargar
REMOTE
echo "ASR na e5. Teste: mande um áudio ao bot. O ASR do PC (tarefa 'Central IA - ASR') pode ser desligado depois."
