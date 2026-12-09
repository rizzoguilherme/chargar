#!/usr/bin/env bash
# Executar no PC, na raiz do repo. Só arquivos desta frente; não reinicia Chargar.
set +x +v
set -euo pipefail
umask 077
fail() { printf '%s\n' "$1" >&2; exit 1; }
[[ -f deploy/central-ia-mcp-headroom.service && -f .env/hosts-tailscale.txt ]] ||
  fail 'Rode na raiz do repo com hosts privados disponíveis.'
IP=$(grep -i 'E5' .env/hosts-tailscale.txt | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1) ||
  fail 'Destino da e5 não encontrado.'
[[ "$IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail 'Destino inválido.'
KEY="$HOME/.ssh/oracle_vm_central_ia.key"
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes)
SCP=(scp -i "$KEY" -o IdentitiesOnly=yes)

# Aceita arquivo só com a chave ou o .env existente do hub; nunca exporta o valor.
source_file="${BRAVE_API_KEY_FILE:-C:/dev/meu-agente-skills/.env}"
brave_key=$(python3 - "$source_file" <<'PY'
import sys
from pathlib import Path
try:
    text = Path(sys.argv[1]).read_text(encoding="utf-8-sig").strip()
    if "BRAVE_API_KEY=" in text:
        text = next(line.partition("=")[2].strip().strip("\"'")
                    for line in text.splitlines() if line.startswith("BRAVE_API_KEY="))
    if not 16 <= len(text) <= 512 or any(not 33 <= ord(c) <= 126 for c in text):
        raise ValueError
    sys.stdout.write(text)
except Exception:
    raise SystemExit("Arquivo privado Brave ausente ou inválido.") from None
PY
) || fail 'Falha ao ler a referência privada Brave.'

"${SCP[@]}" scripts/mcp_gateway_e5.py scripts/configurar_mcp_gateways_e5.py \
  "ubuntu@$IP:/home/ubuntu/central-ia/scripts/" >/dev/null 2>&1 || fail 'Falha ao copiar scripts.'
"${SCP[@]}" deploy/requirements-mcp-gateways.txt deploy/mcp-gateways-e5.example.json \
  deploy/central-ia-mcp-headroom.service deploy/central-ia-mcp-brave.service \
  "ubuntu@$IP:/home/ubuntu/central-ia/deploy/" >/dev/null 2>&1 || fail 'Falha ao copiar arquivos de implantação.'

"${SSH[@]}" "ubuntu@$IP" 'bash -s' >/dev/null 2>&1 <<'REMOTE' || fail 'Falha ao instalar dependências; nenhum serviço reiniciado.'
set +x +v
set -euo pipefail
umask 077
cd /home/ubuntu/central-ia
python3 -c 'import sys; assert sys.version_info >= (3, 11)'
/usr/bin/node -e 'if (+process.versions.node.split(".")[0] < 20) process.exit(1)'
python3 -m venv .venv-gateways
.venv-gateways/bin/python -m pip install -r deploy/requirements-mcp-gateways.txt
npm install --prefix .mcp-brave --save-exact --no-audit --no-fund @brave/brave-search-mcp-server@2.1.4
REMOTE

printf '%s' "$brave_key" | "${SSH[@]}" "ubuntu@$IP" \
  'cd /home/ubuntu/central-ia && .venv-gateways/bin/python -m scripts.configurar_mcp_gateways_e5' \
  >/dev/null 2>&1 || fail 'Falha ao provisionar; confira configuração sem expor a chave.'
unset brave_key

"${SSH[@]}" "ubuntu@$IP" 'bash -s' <<'REMOTE' || fail 'Falha ao iniciar/conferir gateways; não reinicie Chargar.'
set +x +v
set -euo pipefail
cd /home/ubuntu/central-ia
sudo cp deploy/central-ia-mcp-headroom.service deploy/central-ia-mcp-brave.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable central-ia-mcp-headroom central-ia-mcp-brave
sudo systemctl restart central-ia-mcp-headroom central-ia-mcp-brave
.venv-gateways/bin/python - <<'PY'
import http.client
import time
from central_ia.mcp_client import McpHttpClient, McpServer, read_token_file
for name, port, count in (("headroom", 8710, 3), ("brave", 8711, 1)):
    for attempt in range(30):
        try:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            connection.request("POST", "/mcp", "{}")
            response = connection.getresponse()
            assert response.status == 401
            response.read()
            connection.close()
            client = McpHttpClient(McpServer(name, f"http://127.0.0.1:{port}/mcp", "",
                read_token_file(f".env/mcp_{name}.key")), timeout=3)
            assert len(client.list_tools()) == count
            break
        except Exception:
            if attempt == 29:
                raise SystemExit("Conferência MCP falhou; consulte estado das unidades sem expor tokens.") from None
            time.sleep(2)
print("Gateways: Bearer obrigatório e catálogos OK; nenhuma busca Brave cobrada.")
PY
systemctl is-active central-ia-mcp-headroom central-ia-mcp-brave
REMOTE
printf '%s\n' 'Chargar preservado. Antes de integrar Brave, inclua seu limite no orçamento do bot (frente Martelo).' \
  'Depois confira /ferramentas no Telegram; recarga do catálogo leva até 300 segundos.'
