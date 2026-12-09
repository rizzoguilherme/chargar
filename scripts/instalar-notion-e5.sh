#!/usr/bin/env bash
# Rode com bash na raiz do repo, no PC do dono. Nenhum segredo vira argumento SSH.
set +x +v
set -euo pipefail
umask 077

fail() { printf '%s\n' "$1" >&2; exit 1; }
[[ -f deploy/central-ia-mcp-notion.service && -f .env/hosts-tailscale.txt ]] ||
  fail 'Rode na raiz do repo com .env/hosts-tailscale.txt disponível.'
IP=$(grep -i 'E5' .env/hosts-tailscale.txt | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1) ||
  fail 'IP da e5 não encontrado.'
[[ "$IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail 'IP da e5 inválido.'
KEY="$HOME/.ssh/oracle_vm_central_ia.key"
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes)
SCP=(scp -i "$KEY" -o IdentitiesOnly=yes)

read -r -s -p 'Token da integração Notion: ' notion_token || fail 'Leitura cancelada.'
printf '\n'
read -r -s -p 'ID da página Notas do Chargar (32 hex ou UUID): ' notion_parent || fail 'Leitura cancelada.'
printf '\n'
[[ "$notion_token" =~ ^[a-zA-Z0-9_-]+$ && ${#notion_token} -ge 16 && ${#notion_token} -le 512 ]] ||
  fail 'Token com formato inválido.'
[[ "$notion_parent" =~ ^([a-fA-F0-9]{32}|[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12})$ ]] ||
  fail 'ID da página com formato inválido.'

# O deploy existente imprime journal; suprima sua saída para não coletar logs do dono.
bash deploy/reimplantar-e5.sh >/dev/null 2>&1 || fail 'Falha no deploy; instalação interrompida.'
"${SCP[@]}" deploy/central-ia-mcp-notion.service "ubuntu@$IP:/tmp/central-ia-mcp-notion.service" \
  >/dev/null 2>&1 || fail 'Falha ao copiar a unidade.'

# Só stdin carrega os dois valores; o código remoto é fixo e grava atomicamente com modo 600.
printf '%s\n%s\n' "$notion_token" "$notion_parent" |
  "${SSH[@]}" "ubuntu@$IP" 'python3 -c '\''
import os
import sys
import tempfile
from pathlib import Path

folder = Path("/home/ubuntu/central-ia/.env")
folder.mkdir(mode=0o700, exist_ok=True)
token, parent = sys.stdin.read().splitlines()
for name, content in (("notion.key", token), ("notion.env", "NOTION_DEFAULT_PARENT_ID=" + parent)):
    fd, temporary = tempfile.mkstemp(dir=folder)
    try:
        with os.fdopen(fd, "w") as stream:
            os.chmod(temporary, 0o600)
            stream.write(content + "\n")
        os.replace(temporary, folder / name)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
'\''' >/dev/null 2>&1 || fail 'Falha ao gravar credenciais na e5.'
unset notion_token notion_parent

"${SSH[@]}" "ubuntu@$IP" 'bash -s' <<'REMOTE' || fail 'Falha na configuração ou conferência da e5.'
set +x +v
set -euo pipefail
umask 077
cd "/home/ubuntu/central-ia"
python3 - <<'PY'
import json
import os
import secrets
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

folder = Path("/home/ubuntu/central-ia/.env")
config = folder / "mcp-servers.json"
try:
    entries = json.loads(config.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
        raise ValueError
except (OSError, ValueError):
    raise SystemExit("mcp-servers.json ausente ou inválido; configuração preservada.") from None

key = folder / "mcp_notion.key"
if not key.exists():
    with key.open("x", encoding="utf-8") as stream:
        stream.write(secrets.token_hex(32) + "\n")
if key.stat().st_size == 0:
    raise SystemExit("Chave MCP vazia; configuração preservada.")
for name in ("notion.key", "notion.env", "mcp_notion.key"):
    (folder / name).chmod(0o600)

if not any(entry.get("name") == "notion" for entry in entries):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = config.with_name(config.name + ".bak-" + stamp)
    shutil.copy2(config, backup)
    backup.chmod(0o600)
    entries.append({
        "name": "notion",
        "url": "http://127.0.0.1:8706/mcp",
        "description": "Páginas do Notion em Notas do Chargar (roda na e5, sem depender do PC).",
        "token_file": "/home/ubuntu/central-ia/.env/mcp_notion.key",
    })
    for entry in entries:
        if entry.get("name") == "casa":
            entry["description"] = "Obsidian, agenda, planilhas e hora do PC do operador."
    fd, temporary = tempfile.mkstemp(dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(entries, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, config)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
PY
sudo cp /tmp/central-ia-mcp-notion.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now central-ia-mcp-notion
# enable --now não recarrega ambiente/unidade de uma instalação anterior.
sudo systemctl restart central-ia-mcp-notion
systemctl is-active central-ia-mcp-notion
python3 - <<'PY'
import time
from central_ia.mcp_client import McpError, McpHttpClient, McpServer, read_token_file

expected = {"notion_" + name for name in (
    "buscar", "ler_pagina", "criar_pagina", "atualizar_titulo", "arquivar_pagina", "anexar_texto"
)}
for attempt in range(10):
    try:
        client = McpHttpClient(McpServer(
            name="notion", url="http://127.0.0.1:8706/mcp", description="Notion",
            token=read_token_file("/home/ubuntu/central-ia/.env/mcp_notion.key"),
        ), timeout=3)
        if {tool["name"] for tool in client.list_tools()} != expected:
            raise McpError("Ferramentas inesperadas")
        break
    except McpError:
        if attempt == 9:
            raise SystemExit("Teste MCP falhou; confira a unidade e os arquivos de configuração.") from None
        time.sleep(1)
print("Teste MCP autenticado OK: 6 ferramentas (sem ler nem escrever páginas).")
PY
sudo systemctl restart central-ia-chargar
systemctl is-active central-ia-chargar
REMOTE

printf '%s\n' \
  'Agora, como administrador no PC, reinicie a tarefa "Central IA - MCP do PC".' \
  'No Telegram: /ferramentas (notion com 6 ferramentas; casa sem notion_*).' \
  'Crie, renomeie e arquive uma página de teste, sempre com CONFIRMO ESCRITA.'
