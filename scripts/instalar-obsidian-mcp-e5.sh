#!/usr/bin/env bash
# Passa o MCP do Obsidian para a e5 (cofre sincronizado pelo Syncthing). O DONO roda, na raiz do repo, DEPOIS de
# scripts\instalar-obsidian-sync.ps1 e de as duas pontas ficarem "Atualizado":  bash scripts/instalar-obsidian-mcp-e5.sh
# Instala a unidade `central-ia-mcp-obsidian` (127.0.0.1:8713), cria o token, acrescenta `obsidian` ao mcp-servers.json
# (com backup), aponta o RAG (central-ia-rag-refresh, central-ia-mcp-memoria) para o cofre vivo e reinicia o Chargar.
# Antes: `bash deploy/reimplantar-e5.sh` (leva o roteamento do servidor `obsidian`).
set -euo pipefail

IP=$(grep -i 'E5' .env/hosts-tailscale.txt | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1)
[ -n "$IP" ] || { echo "IP da e5 não encontrado em .env/hosts-tailscale.txt" >&2; exit 1; }
KEY="$HOME/.ssh/oracle_vm_central_ia.key"
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes)
SCP=(scp -i "$KEY" -o IdentitiesOnly=yes)

"${SCP[@]}" -q deploy/central-ia-mcp-obsidian.service deploy/central-ia-rag-refresh.service deploy/central-ia-mcp-memoria.service "ubuntu@$IP:/tmp/"
"${SSH[@]}" "ubuntu@$IP" 'bash -s' <<'REMOTE'
set -euo pipefail
cd /home/ubuntu/central-ia
[ -d /home/ubuntu/obsidian-central ] && [ -n "$(ls -A /home/ubuntu/obsidian-central | grep -v '^\.' | head -1)" ] \
  || { echo "cofre vazio na e5: espere o Syncthing terminar" >&2; exit 1; }
[ -s .env/mcp_obsidian.key ] || python3 -c "import secrets;print(secrets.token_urlsafe(48),end='')" > .env/mcp_obsidian.key
chmod 600 .env/mcp_obsidian.key
for u in central-ia-mcp-obsidian central-ia-rag-refresh central-ia-mcp-memoria; do
  [ -f "/etc/systemd/system/$u.service" ] && sudo cp "/etc/systemd/system/$u.service" "/etc/systemd/system/$u.service.bak-obsidian"
  sudo cp "/tmp/$u.service" "/etc/systemd/system/$u.service"
done
sudo systemctl daemon-reload
sudo systemctl enable --now central-ia-mcp-obsidian
sudo systemctl restart central-ia-mcp-memoria
sudo systemctl start central-ia-rag-refresh || true
sleep 3
systemctl is-active central-ia-mcp-obsidian central-ia-mcp-memoria
python3 - <<'PY'
import json, os, shutil, time
p = "/home/ubuntu/central-ia/.env/mcp-servers.json"
shutil.copy(p, p + ".bak-obsidian-" + time.strftime("%Y%m%d%H%M"))
data = json.load(open(p))
if not any(item.get("name") == "obsidian" for item in data):
    data.append({
        "name": "obsidian",
        "url": "http://127.0.0.1:8713/mcp",
        "description": "Cofre do Obsidian na e5 (sincronizado com o PC); escrita só por cartão.",
        "token_file": "/home/ubuntu/central-ia/.env/mcp_obsidian.key",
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
Pronto na e5. Falta, no PC:
  1. Desligar a tarefa antiga "CentralIA-SincronizarCofre" (cópia de mão única que agora é redundante).
  2. Em scripts/iniciar-mcp-pc.ps1 remover a linha OBSIDIAN_VAULT e reiniciar a tarefa "Central IA - MCP do PC"
     como administrador, senão o `casa` continua anunciando as ferramentas do Obsidian (cofre do PC).
FIM
