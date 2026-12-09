#!/usr/bin/env bash
# Reimplanta o Chargar na e5: copia o código e a unidade, faz backup e reinicia o serviço.
# Rode da raiz do repositório. O IP da e5 vem de .env/hosts-tailscale.txt (fora do git).
set -euo pipefail

IP=$(grep -i '^IP-E5=' .env/hosts-tailscale.txt | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)
[ -n "$IP" ] || IP=$(grep -i 'E5' .env/hosts-tailscale.txt | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1)
[ -n "$IP" ] || { echo "IP da e5 não encontrado em .env/hosts-tailscale.txt" >&2; exit 1; }
KEY="$HOME/.ssh/oracle_vm_central_ia.key"
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes)
SCP=(scp -i "$KEY" -o IdentitiesOnly=yes)

"${SCP[@]}" central_ia/agent_chat.py central_ia/agent_tools.py central_ia/arquivo_sessao.py central_ia/image_paths.py central_ia/bridge_client.py central_ia/bridge_types.py central_ia/code_mode.py central_ia/e2_restart.py central_ia/e2_tools.py \
  central_ia/pc_wake.py central_ia/chamado_redacao.py central_ia/chamados.py central_ia/chamado_tools.py central_ia/modo_nuvem.py central_ia/telegram.py central_ia/telegram_format.py central_ia/telegram_media.py central_ia/telegram_runtime.py central_ia/rotinas.py central_ia/rotina_tools.py central_ia/telegram_lote.py central_ia/segunda_opiniao.py central_ia/write_gate.py central_ia/mcp_http_server.py central_ia/mcp_client.py central_ia/mcp_budget.py \
  central_ia/notion_tools.py central_ia/obsidian_tools.py central_ia/tuya_tools.py central_ia/voz_http.py central_ia/search_dates.py central_ia/calendar_google_tools.py central_ia/google_common.py central_ia/gmail_google_tools.py central_ia/drive_google_tools.py central_ia/sheets_google_tools.py central_ia/tasks_google_tools.py central_ia/planilha_tools.py central_ia/web_tools.py central_ia/documentos_tools.py central_ia/openalex_tools.py \
  central_ia/memoria_tools.py central_ia/rag.py central_ia/tesouraria_rag.py central_ia/tesouraria_tools.py central_ia/tts_client.py central_ia/tts_server.py central_ia/elevenlabs_tts.py \
  central_ia/agente_sessoes.py central_ia/arquivos_tools.py central_ia/bridge_runners.py central_ia/claude_usage_store.py central_ia/openbot_tools.py central_ia/pc_tools.py central_ia/whatsapp_ponte_tools.py \
  central_ia/avatar_ws.py central_ia/avatar_client.html central_ia/janela_client.html central_ia/janela_canal.py "ubuntu@$IP:/home/ubuntu/central-ia/central_ia/"
"${SCP[@]}" -r assets/ "ubuntu@$IP:/home/ubuntu/central-ia/"
"${SCP[@]}" deploy/central-ia-chargar.service "ubuntu@$IP:/tmp/central-ia-chargar.service"
"${SSH[@]}" "ubuntu@$IP" '
  U=/etc/systemd/system/central-ia-chargar.service
  mkdir -p /home/ubuntu/central-ia/var/documentos &&
  sudo cp "$U" "$U.bak-$(date +%F-%H%M)" &&
  sudo cp /tmp/central-ia-chargar.service "$U" &&
  sudo systemctl daemon-reload && sudo systemctl restart central-ia-chargar &&
  sleep 4 && systemctl is-active central-ia-chargar &&
  journalctl -u central-ia-chargar -n 15 --no-pager'
