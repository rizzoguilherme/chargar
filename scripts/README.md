# Scripts

Comandos de benchmark e operação do repositório.

- `instalar-notion-e5.sh` — no Git Bash do PC, na raiz do repo, rode
  `bash scripts/instalar-notion-e5.sh`. Requer ssh/scp, a chave
  `~/.ssh/oracle_vm_central_ia.key` (nome antigo; vale para a e5 no GCP), `.env/hosts-tailscale.txt` com a linha E5 e sudo
  sem senha na e5. Pergunta token e ID da página pai sem eco, envia só por stdin SSH,
  reaproveita o deploy do Chargar e instala o MCP Notion. Repetir atualiza as credenciais
  digitadas e reinicia as unidades; preserva a chave MCP e uma entrada `notion` existente.
  Antes de acrescentar a entrada faz backup `mcp-servers.json.bak-<data UTC>`; não há
  rollback automático. O teste leve só autentica e lista as seis ferramentas, sem chamar
  a API do Notion. Depois reinicie como administrador a tarefa "Central IA - MCP do PC"
  e confira `/ferramentas` e escrita com `CONFIRMO ESCRITA` no Telegram.

- bench_f3.py — benchmark F3 dos modelos locais.
- bench_mcp_codemode.py — mede se o modelo usa `search_tools` e `execute_code` (rodar no WSL/Linux).
- bench_mcp_cross.py, bench_mcp_muitas.py, bench_mcp_notion.py — variações do benchmark do modo de código (vários servidores, muitas ferramentas, Notion).
- brief.py — verifica o brief de uma tarefa para o executor local.
- checar_proibidos.py — guarda de CI: nenhum PR pode tocar arquivo proibido (qualquer branch; roda a partir da base) (workflow `chamado-guarda.yml`).
- chamar_executor.py — envia spec e testes, salva resposta fora do Git e registra uso.
- graphify_post_commit.py — atualiza Graphify após commit.
- gerar_conjunto_ocr.py — gera o conjunto sintético de OCR.
- install_graphify_hook.py — instala o hook local do Graphify.
- medir_prompt.py — mede o custo fixo (em tokens estimados) que cada pergunta do Chargar paga antes do texto do operador.
- relatorio_uso.py — exibe e registra uso do executor local.
- tarefa.py — mede uso do coordenador e chamadas do executor.
- testar_executor.py — verifica qual modelo respondeu a uma chamada mínima.
- worktree_tarefa.py — cria e prepara a limpeza de worktrees de tarefas.

Os três `bench_mcp_*` (cross, muitas, notion) leem a URL do servidor MCP de `MCP_URL` e o arquivo do token de `MCP_TOKEN_FILE`.

Scripts do PC (PowerShell, `.ps1`):

- iniciar-mcp-pc.ps1 — sobe o MCP do PC (porta 8700); tarefa "Central IA - MCP do PC".
- iniciar-asr-pc.ps1 — sobe o Whisper (8081); tarefa "Central IA - ASR do PC".
- iniciar-ponte-pc.ps1 — sobe a ponte de agentes (8082); `subir-ponte-pc.ps1` registra a tarefa "Central IA - Ponte do PC" e a inicia.
- iniciar-tts-pc.ps1, registrar-tarefa-tts.ps1, tts-sapi.ps1 — TTS local do PC (porta 8083), sem uso desde a voz da ElevenLabs.
- registrar-tarefa-runner.ps1 — registra a tarefa "Central IA - Runner E2E" (`python -m central_ia.runner_e2e`: consulta o GitHub a cada 60 s e roda `/e2e` dos PRs `chamado/*` contra o Bot de teste; Interactive, logon, uma instância).
- registrar-tarefa-maestri.ps1 — registra a tarefa "Central IA - Maestri" (abre o Maestri no logon, sem elevação).
- sincronizar-cofre.ps1 — copia as notas `.md` do Obsidian para a e5 (tarefa agendada, a cada 5 min).
- sincronizar-documentos.ps1 — traz da e5 (`/home/ubuntu/central-ia/var/documentos`, onde o `/salvar` do Chargar grava) para `C:\dev\chargar-documentos` só os arquivos novos ou mais novos; nunca apaga. Tarefa "Central IA - Sincronizar documentos", a cada 10 min; os comandos para criá-la estão no cabeçalho do script.
- configurar-mcp-claude.ps1 — configura os conectores MCP do Claude Code do PC.
- ptt/Chargar-PTT.ahk — push-to-talk `F9` do microfone do tablet (AutoHotkey v2); sobe no logon pelo atalho `Chargar-PTT.lnk` da pasta Inicializar. Ver `ptt/context.md`.

Execute os comandos a partir da raiz; argumentos e requisitos variam por script.