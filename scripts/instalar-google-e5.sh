#!/usr/bin/env bash
# Instala na e5 o servidor MCP do Google (Gmail, Drive, Planilhas, Tarefas, Agenda). O DONO roda, na raiz do repo:
#   bash scripts/instalar-google-e5.sh
# Copia o token OAuth (~/.oci/keys/agenda_google.json -> e5 .env/agenda_google.json, chmod 600), cria os dois tokens
# do MCP se faltarem, instala a unidade `central-ia-mcp-google` (127.0.0.1:8712), acrescenta a entrada `google`
# ao mcp-servers.json da e5 (com backup) e reinicia o Chargar. Nada impresso: nenhum valor secreto sai na tela.
# Antes: `bash deploy/reimplantar-e5.sh` (leva o roteamento do servidor `google`).
# Depois: remover o Google do MCP do PC (ver o fim) e reiniciar a tarefa do MCP do PC como administrador.
set -euo pipefail

IP=$(grep -i 'E5' .env/hosts-tailscale.txt | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1)
[ -n "$IP" ] || { echo "IP da e5 não encontrado em .env/hosts-tailscale.txt" >&2; exit 1; }
KEY="$HOME/.ssh/oracle_vm_central_ia.key"
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes)
SCP=(scp -i "$KEY" -o IdentitiesOnly=yes)
TOKEN="$HOME/.oci/keys/agenda_google.json"
[ -f "$TOKEN" ] || { echo "token OAuth não encontrado" >&2; exit 1; }

"${SCP[@]}" -q "$TOKEN" "ubuntu@$IP:/home/ubuntu/central-ia/.env/agenda_google.json"
"${SCP[@]}" -q deploy/central-ia-mcp-google.service "ubuntu@$IP:/tmp/central-ia-mcp-google.service"
"${SSH[@]}" "ubuntu@$IP" 'bash -s' <<'REMOTE'
set -euo pipefail
cd /home/ubuntu/central-ia/.env
chmod 600 agenda_google.json
for f in mcp_google.key mcp_google_escrita.key; do
  [ -s "$f" ] || python3 -c "import secrets;print(secrets.token_urlsafe(48),end='')" > "$f"
  chmod 600 "$f"
done
sudo cp /tmp/central-ia-mcp-google.service /etc/systemd/system/central-ia-mcp-google.service
sudo systemctl daemon-reload && sudo systemctl enable --now central-ia-mcp-google
sleep 3
systemctl is-active central-ia-mcp-google
python3 - <<'PY'
import json, os, shutil, time
p = "/home/ubuntu/central-ia/.env/mcp-servers.json"
shutil.copy(p, p + ".bak-google-" + time.strftime("%Y%m%d%H%M"))
data = json.load(open(p))
if not any(item.get("name") == "google" for item in data):
    data.append({
        "name": "google",
        "url": "http://127.0.0.1:8712/mcp",
        "description": "Google (Gmail, Drive, Planilhas, Tarefas, Agenda) na e5; escrita só por cartão.",
        "token_file": "/home/ubuntu/central-ia/.env/mcp_google_escrita.key",
    })
    json.dump(data, open(p + ".new", "w"), indent=2, ensure_ascii=False)
    os.replace(p + ".new", p)
print("servidores:", [item["name"] for item in data])
PY
sudo systemctl restart central-ia-chargar
sleep 4
systemctl is-active central-ia-chargar
REMOTE

cat <<'FIM'
Pronto na e5. Falta, no PC (administrador): em scripts/iniciar-mcp-pc.ps1 apagar o bloco do
GOOGLE_CALENDAR_TOKEN_FILE e do MCP_WRITE_TOKEN_FILE e reiniciar a tarefa "Central IA - MCP do PC",
senão o `casa` continua anunciando as mesmas ferramentas do Google (e só com o PC ligado).
FIM
