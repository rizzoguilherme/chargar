# Pacote Python (plano)

Um pacote plano; o prefixo do módulo diz a frente. Os nomes são contrato: systemd (`python -m central_ia.<módulo>`), tarefas do Windows e `deploy/reimplantar-e5.sh` os chamam pelo caminho. Renomear exige atualizar os três e os testes no mesmo commit.

| Prefixo | Frente |
|---|---|
| `telegram_*`, `agent_chat`, `code_mode`, `write_gate`, `reply_rules`, `router` | Chargar: bot, conversa, ferramentas, cartão de aprovação |
| `mcp_*` | servidor, cliente e cota MCP |
| `*_tools`, `*_google_*`, `google_common` | ferramentas (arquivos, PC, Notion, Obsidian, Google, web, memória, Tesouraria/SEF) |
| `tesouraria_rag`, `tesouraria_tools` | base RAG dedicada da Tesouraria (SEF): índice SQLite Parent-Child, referências cruzadas e MCP `tesouraria_*` (HTTP + stdio) |
| `gru_*`, `whatsapp_gru` | piloto GRU (o PDF sai do `gru_worker` na e2) |
| `openbot_tools` (`pc_agente`: agentes do OpenBot no PC, cartão após leitura privada/externa), `whatsapp_ponte_tools` (`whatsapp_enviar` via WAHA local em `127.0.0.1:8089`, sempre com cartão), `bridge_*`, `agente_sessoes`, `agent_bridge`, `*_transport`, `cli_agents` | ponte para OpenBot/WhatsApp/Claude/Codex no PC |
| `asr_server`, `tts_*`, `elevenlabs_tts`, `video_*`, `tela`, `chargar_pc` (pipeline completo no PC) e `chargar_local` (só conversa), `tool_cache`, `memoria_compartilhada` | voz, vídeo, captura de tela, Chargar Local no PC, cache Redis e memória compartilhada |
| `pc_*`, `windows_process`, `wire_sessions`, `maestri_wire` | comandos e sessões no PC |
| `chamado_*`, `chamados` | Chamados de autocorreção: redator, cliente de issues do GitHub e ferramentas `chamado_criar`/`chamado_status` |
| `rotinas`, `rotina_tools` | Heartbeat: rotinas recorrentes (`var/rotinas.json`, relido a cada 30 s) e ferramentas `rotina_criar`/`rotina_apagar` (cartão) e `rotina_listar` |
| `runner_e2e` | Runner de E2E no PC: `/e2e` em PR `chamado/*` roda contra o Bot de teste no Telegram Web e comenta o resultado |
| `janela_*`, `avatar_*` | janela do Chargar e avatar |
| `whatsapp*`, `gateway` | adiados (não implantados) |

Maiores arquivos (dívida de divisão): `code_mode.py`, `telegram_runtime.py`. Mapa completo: `README.md` desta pasta.

---
Mudou, criou ou moveu arquivo aqui? Atualize este `context.md` no mesmo commit.
