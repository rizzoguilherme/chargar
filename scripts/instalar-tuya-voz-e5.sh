#!/usr/bin/env bash
# Instala o servidor MCP da Tuya (porta 8715) e ativa o endpoint de voz HTTP (porta 8085) na e5.
# Rode com bash na raiz do repo, no PC do dono. Nenhum segredo vira argumento SSH.
set +x +v
set -euo pipefail
umask 077

fail() { printf '%s\n' "$1" >&2; exit 1; }
[[ -f deploy/central-ia-mcp-tuya.service && -f .env/hosts-tailscale.txt ]] ||
  fail 'Rode na raiz do repo com .env/hosts-tailscale.txt disponível.'
IP=$(grep -i '^IP-E5=' .env/hosts-tailscale.txt | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1) || true
if [[ -z "$IP" ]]; then
  IP=$(grep -i 'E5' .env/hosts-tailscale.txt | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1) ||
    fail 'IP da e5 não encontrado.'
fi
[[ "$IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail 'IP da e5 inválido.'
KEY="$HOME/.ssh/oracle_vm_central_ia.key"
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes)
SCP=(scp -i "$KEY" -o IdentitiesOnly=yes)

tuya_id=""
tuya_secret=""
tuya_home=""
tuya_a2a_url=""
tuya_a2a_token=""
if [[ "${1:-}" != "--so-voz" ]]; then
  read -r -s -p 'Access ID da Tuya IoT Platform (Enter para pular Tuya agora e só ativar voz): ' tuya_id || true
  tuya_id="${tuya_id//$'\r'/}"
  printf '\n'
  if [[ -n "$tuya_id" ]]; then
    read -r -s -p 'Access Secret da Tuya IoT Platform: ' tuya_secret || fail 'Leitura cancelada.'
    tuya_secret="${tuya_secret//$'\r'/}"
    printf '\n'
    read -r -p 'Home ID da Tuya (opcional, para cenas; Enter se não tiver): ' tuya_home || true
    tuya_home="${tuya_home//$'\r'/}"
    read -r -p 'URL HTTPS do Agente A2A Tuya (opcional; Enter se não tiver): ' tuya_a2a_url || true
    tuya_a2a_url="${tuya_a2a_url//$'\r'/}"
    if [[ -n "$tuya_a2a_url" ]]; then
      read -r -s -p 'Token Bearer do Agente A2A (opcional): ' tuya_a2a_token || true
      tuya_a2a_token="${tuya_a2a_token//$'\r'/}"
      printf '\n'
    fi
  fi
fi

bash deploy/reimplantar-e5.sh >/dev/null 2>&1 || fail 'Falha no deploy; instalação interrompida.'
"${SCP[@]}" deploy/central-ia-mcp-tuya.service "ubuntu@$IP:/tmp/central-ia-mcp-tuya.service" \
  >/dev/null 2>&1 || fail 'Falha ao copiar a unidade.'

printf '%s\n%s\n%s\n%s\n%s\n%s\n' \
  "$IP" "$tuya_id" "$tuya_secret" "$tuya_home" "$tuya_a2a_url" "$tuya_a2a_token" |
  "${SSH[@]}" "ubuntu@$IP" 'python3 -c '\''
import json
import os
import secrets
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

lines = sys.stdin.read().splitlines()
ip, tuya_id, tuya_secret, tuya_home, a2a_url, a2a_token = (lines + [""] * 6)[:6]

folder = Path("/home/ubuntu/central-ia/.env")
folder.mkdir(mode=0o700, exist_ok=True)

# 1. Token do servidor HTTP de voz (/voz na Tailscale, porta 8085)
voz_key = folder / "voz-token.txt"
if not voz_key.exists() or voz_key.stat().st_size < 32:
    voz_key.write_text(secrets.token_hex(32) + "\n", encoding="utf-8")
voz_key.chmod(0o600)

hosts_env = folder / "hosts.env"
hosts_text = hosts_env.read_text(encoding="utf-8") if hosts_env.exists() else ""
additions = []
if "CHARGAR_VOICE_TOKEN_FILE=" not in hosts_text:
    additions.append("CHARGAR_VOICE_TOKEN_FILE=/home/ubuntu/central-ia/.env/voz-token.txt")
if "CHARGAR_VOICE_HOST=" not in hosts_text:
    additions.append(f"CHARGAR_VOICE_HOST={ip}")
if "CHARGAR_VOICE_PORT=" not in hosts_text:
    additions.append("CHARGAR_VOICE_PORT=8085")
if additions:
    with hosts_env.open("a", encoding="utf-8") as stream:
        if hosts_text and not hosts_text.endswith("\n"):
            stream.write("\n")
        stream.write("\n".join(additions) + "\n")
    hosts_env.chmod(0o600)

# 2. Credenciais e MCP da Tuya (se informadas)
if tuya_id and tuya_secret:
    tuya_json = folder / "tuya.json"
    payload = {
        "access_id": tuya_id.strip(),
        "access_secret": tuya_secret.strip(),
        "endpoint": "https://openapi.tuyaus.com",
        "home_id": tuya_home.strip(),
        "a2a_url": a2a_url.strip(),
        "a2a_token": a2a_token.strip(),
    }
    fd, temporary = tempfile.mkstemp(dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.chmod(temporary, 0o600)
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, tuya_json)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

    mcp_key = folder / "mcp_tuya.key"
    if not mcp_key.exists() or mcp_key.stat().st_size == 0:
        mcp_key.write_text(secrets.token_hex(32) + "\n", encoding="utf-8")
    mcp_key.chmod(0o600)

    config = folder / "mcp-servers.json"
    entries = json.loads(config.read_text(encoding="utf-8"))
    if not any(isinstance(e, dict) and e.get("name") == "tuya" for e in entries):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = config.with_name(config.name + ".bak-" + stamp)
        shutil.copy2(config, backup)
        backup.chmod(0o600)
        entries.append({
            "name": "tuya",
            "url": "http://127.0.0.1:8715/mcp",
            "description": "Casa inteligente (Tuya e HomeGeonav): dispositivos, sensores, cenas e A2A.",
            "token_file": "/home/ubuntu/central-ia/.env/mcp_tuya.key",
        })
        fd, temporary = tempfile.mkstemp(dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                os.chmod(temporary, 0o600)
                json.dump(entries, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            os.replace(temporary, config)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
'\''' >/dev/null 2>&1 || fail 'Falha ao gravar configuração na e5.'
unset tuya_id tuya_secret tuya_home tuya_a2a_url tuya_a2a_token

"${SSH[@]}" "ubuntu@$IP" 'bash -s' <<'REMOTE' || fail 'Falha ao reiniciar serviços na e5.'
set +x +v
set -euo pipefail
sudo cp /tmp/central-ia-mcp-tuya.service /etc/systemd/system/
sudo systemctl daemon-reload
if [[ -f /home/ubuntu/central-ia/.env/tuya.json ]]; then
  sudo systemctl enable --now central-ia-mcp-tuya
  sudo systemctl restart central-ia-mcp-tuya
  systemctl is-active central-ia-mcp-tuya
fi
sudo systemctl restart central-ia-chargar
sleep 3
systemctl is-active central-ia-chargar
REMOTE

printf '%s\n' 'Serviços atualizados e ativos na e5.'
