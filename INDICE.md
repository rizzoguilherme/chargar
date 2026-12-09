# Índice da Central de IA

Ponto de entrada para quem chega agora (pessoa ou agente). Entrada e roteamento: `AGENTS.md`; regras de trabalho: `docs/regras-de-trabalho.md`; mapa do sistema: `map/AGENTS.md`. Estado e pendências: `HANDOFF-estado-atual.md`.

## Leia nesta ordem
1. `AGENTS.md` — entrada e roteamento; regras em `docs/regras-de-trabalho.md`; antes de mudar código, `map/AGENTS.md`.
2. `HANDOFF-estado-atual.md` — o que está no ar, o que falta e armadilhas já pagas (atualizado em 03/12/2026; histórico em `docs/historico/`).
3. `docs/operacao.md` e `docs/seguranca-excecoes.md` — frentes, serviços, portas, comandos do bot, modelos locais e exceções aprovadas pelo operador.
4. `docs/visao-geral.md` — como o projeto é, de ponta a ponta (versão visual: `docs/visao-geral.html`; `docs/relatorios/projeto-2026-11-03.html` é o retrato de 03/11).
5. `docs/historia.md` — de onde o projeto veio, o esquema original, como nasceu o Chargar e o que ele é hoje.
6. `docs/debitos.md` — dívidas e pendências abertas, numeradas.
7. A frente em que vai mexer (tabela abaixo; catálogo completo: handoffs).

## Por frente
| Frente | Onde está o código | Handoff / doc |
|---|---|---|
| **Chargar (e5 no GCP)** (bot Telegram, conversa, mídia) | `central_ia/{agent_chat,telegram,telegram_runtime,telegram_format,telegram_media,code_mode,mcp_*,agent_tools,write_gate}.py` | `docs/handoffs/HANDOFF-chargar.md`, `HANDOFF-chargar-midia.md`, `HANDOFF-migracao-gcp.md` |
| **Chargar no PC e Local** (pipeline completo na GPU, Redis WSL, memória compartilhada, `/trocar_modelo`) | `chargar_pc.py`, `chargar_local.py`, `tool_cache.py`, `memoria_compartilhada.py`, `scripts/iniciar-chargar-pc.ps1` | `docs/handoffs/HANDOFF-chargar-local.md`, `docs/benchmarks/candidatos-chargar-2026-11-28.md` |
| **Base RAG e MCP da Tesouraria/SEF** (no ar na e5 `:8716`, 49 cartilhas) | `tesouraria_rag.py`, `tesouraria_tools.py`, `scripts/ingerir_tesouraria.py`, `scripts/avaliar_tesouraria_piloto.py` | `docs/handoffs/HANDOFF-rag-tesouraria.md` |
| **OpenBot e HUD no PC** (`pc_agente` com faixas `CONFIRMAR`/`CONFIRMADO`, `pc_print` com visão, cursor/cartão na HUD) | `openbot_tools.py`, `pc_tools.py`, `tela.py`, `docs/openbot-instrucoes-chargarpc.md` | `docs/handoffs/HANDOFF-openbot.md`, `HANDOFF-chargar-hud.md` |
| **Autocorreção do Chargar** (Chamado → issue → agente de nuvem → PR → E2E) | `chamado_redacao.py`, `chamados.py`, `chamado_tools.py`, `runner_e2e.py`, `scripts/checar_proibidos.py` | `docs/handoffs/HANDOFF-autocorrecao.md`, `docs/adr/0001-merge-na-main-so-humano.md` |
| **Autonomia no PC** (Everything HTTP `:8714`, arquivos, apps `pc_abrir`, sessões Claude/Codex, trava `_ACTION_CLAIMS`) | `arquivos_tools.py`, `agente_sessoes.py`, `pc_abrir_fila.py`, `agent_chat.py` | `docs/handoffs/HANDOFF-autonomia-pc.md`, `docs/specs/2026-11-12-autonomia-pc-design.md` |
| **Tuya/HomeGeonav + Voz HTTP** (automação e `POST /voz` na e5 `:8085` para tablet/Jarvis) | `tuya_tools.py`, `voz_http.py`, `deploy/central-ia-mcp-tuya.service` | `docs/handoffs/HANDOFF-tuya-voz.md` |
| **WhatsApp via WAHA** (`whatsapp_enviar` com cartão no Telegram, `:8089` no PC) | `whatsapp_ponte_tools.py`, `deploy/waha/docker-compose.yml` | `HANDOFF-estado-atual.md` (seção 27/11) |
| **Modo de código MCP e nuvem** (`search_tools`, `execute_code`, prefixo estável, Google 6 escopos, Notion `:8706`, Obsidian, gateways) | `code_mode.py`, `mcp_*`, `notion_tools.py`, `obsidian_tools.py`, `*_google_tools.py`, `modo_nuvem.py`, `scripts/mcp_gateway_e5.py` | `docs/mcp-code-mode.md`, `docs/modo-nuvem.md`, `HANDOFF-google-ampliado.md`, `HANDOFF-mcp-gateways-e5.md`, `HANDOFF-prefixo-estavel.md` |
| **Ponte de agentes e Wire** (Codex/Claude no PC `:8082`, sessões Maestri/Wire) | `agent_bridge.py`, `bridge_*.py`, `image_paths.py`, `maestri_wire.py`, `wire_sessions.py` | `docs/handoffs/HANDOFF-ponte-de-agentes.md`, `HANDOFF-f3-wire.md`, `docs/ponte-de-agentes.md` |
| **Vídeo Instagram/YouTube** (`/video`, link + pedido) | `video_pipeline.py`, `video_downloader.py`, `agent_tools.py`, `telegram_runtime.py` | `HANDOFF-estado-atual.md`, `docs/superpowers/specs/2026-11-04-video-instagram-design.md` |
| **ESP32 Palmas v7 e Ligar PC** (`/ligar`, palmas, senha HID) | `firmware/palmas_esp32/palmas_esp32.ino`, `pc_wake.py` | `docs/handoffs/HANDOFF-esp32-visual.md`, `HANDOFF-pc-ligar.md` |
| **Comandos e tarefas do PC** (S4U headless, PTT F9) | `scripts/tarefas-pc-headless.ps1`, `scripts/iniciar-*.ps1`, `scripts/ptt/` | `docs/handoffs/HANDOFF-pc-comandos.md` |
| **Piloto GRU** (boletos na e2) | `gru_*.py`, `pilots/` | `docs/handoffs/HANDOFF-chargar.md`, `docs/historico/handoff-gateway-e2-2026-10-28.md` |
| **Modelos locais** (GPU, benchmarks, lab VMs) | `scripts/bench_*.py`, `deploy/lab/` | `docs/handoffs/HANDOFF-modelos-locais.md`, `docs/benchmarks/`, `docs/plano-gpu-por-situacao.md` |
| **SAG e Adiados** (WhatsApp Cloud API, avatar) | branch `feat/sag-coletor`; `whatsapp*.py`, `avatar_*`, `gateway.py` | `docs/handoffs/HANDOFF-sag.md`, `docs/adiados/ideias-adiadas-whatsapp-avatar.md` |

## Para operar (comandos do dia a dia)
- **Testes e lint** (antes de dizer que terminou): `.\.venv\Scripts\python.exe -m pytest -q`, `.\.venv\Scripts\ruff.exe check .`, `powershell -File scripts/gitleaks-wsl.ps1` (depois `SKIP=gitleaks git commit`).
- **e5 (VM `vm-servidor` no GCP):** "e5" é o papel do servidor do Chargar desde 21/11/2026 (`docs/handoffs/HANDOFF-migracao-gcp.md`).
- **Deploy do Chargar na e5:** `& "C:\Program Files\Git\bin\bash.exe" deploy/reimplantar-e5.sh` (copia lista fixa da árvore de trabalho e reinicia `central-ia-chargar`). Não copia `.env` nem reinicia os MCPs separados (`central-ia-mcp-web`, `-mcp-notion`, `-mcp-tesouraria`, `-mcp-google`, `-mcp-obsidian`, `-mcp-memoria`, `-mcp-e2`, `-mcp-tuya`).
- **PC (tarefas agendadas):** `Central IA - MCP do PC` (`:8700`), `Central IA - Ponte do PC` (`:8082`), `Central IA - llama-server` (`:8080`), `Central IA - Receptor Jarvis` (`:8790`), `Central IA - Cursor do Chargar`. Reiniciar porta `8700`/`8082`: PowerShell como **administrador**, parar o PID da porta, esperar **5 s**, iniciar a tarefa (`WinError 10049` sem a espera).
- **Portas na e5:** OmniRoute `20128`, `voz_http` `8085`, `asr` `8081`, MCP e2 `8701`, `web_ler` `8702`, memória `8703`, embedding `8704`, Notion `8706`, Tuya `8715`, Tesouraria `8716`. Na e2: `gru_worker` `8710`.
- **Segredos e bot:** `~/.oci/keys/` e `.env/` (fora do git). Bot `@SeuBot` aceita apenas 1 consumidor (erro 409). IPs nos docs como `<IP-PC>`, `<IP-E5>`, `<IP-E2>`.

## Onde achar cada assunto
| Assunto | Arquivo |
|---|---|
| Missão, arquitetura e história | `docs/missao.md`, `docs/visao-geral.md`, `docs/visao-geral.html`, `docs/historia.md` |
| Operação e exceções de segurança | `docs/operacao.md`, `docs/seguranca-excecoes.md`, `docs/debitos.md` |
| Benchmarks e cache | `docs/benchmarks/candidatos-chargar-2026-11-28.md`, `cache-prompt-2026-11.md`, `modelos-locais.md`, `busca-rag.md` |
| Decisões de arquitetura (ADR) | `docs/adr/0001-merge-na-main-so-humano.md` |
| Planos, specs e histórico | `docs/specs/`, `docs/superpowers/`, `docs/historico/README.md`, `docs/README.md` |

## Skills do projeto (`skills/`)
`secure-coding`, `code-review`, `task-handoff`, `token-guard`, `executor-local`, `brief-local`, `worktree-tarefa`, `refresh-sessao`, `ciclo-autocorrecao`, `esp32-montagem`, `esp32-reparo`. Fora dessa pasta: `.agents/skills/` e `.claude/skills/` (`escolher-agente`, `graphify`, `maestri*`).
