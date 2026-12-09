# Ponte de agentes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O Chargar delega pesquisa e imagem a CLIs oficiais (Claude e Codex) no PC do operador e entrega imagens ao Telegram, ao Notion e ao Obsidian.

**Architecture:** Servidor HTTP no PC (`agent_bridge`) chama executores (`bridge_runners`); o Chargar na e5 usa a ferramenta local `delegar` (`agent_tools`) por um cliente HTTP (`bridge_client`). Contrato em `central_ia/bridge_types.py`.

**Tech Stack:** Python 3.11+, biblioteca padrão, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-11-03-ponte-de-agentes-design.md`

## Global Constraints

- `AGENTS.md`: type hints, docstrings, `logging`, sem `shell=True`, sem segredo nem dado pessoal em log ou teste, testes para tudo.
- Sem push, sem merge, sem ssh/scp. Cada agente trabalha só na worktree indicada na mensagem de delegação (faça `cd` para ela antes de tudo).
- Um commit por tarefa; `git add` só dos arquivos da tarefa; antes de encerrar: pytest dos seus testes, `ruff check central_ia tests`, `.venv/Scripts/pre-commit run --all-files` (via venv de `C:/dev/central-ia`).
- Testes nunca chamam Claude, Codex, Telegram ou rede reais: executáveis falsos e transportes injetados.
- Falhas conhecidas (13) em `docs/superpowers/plans/falhas-conhecidas-main.txt` não podem aumentar.
- Continuidade: ao fim de cada tarefa marque o checkbox no plano da SUA worktree e commite; se for reiniciado, leia `git log` e este plano e retome da primeira tarefa sem commit.

## Review Focus

- Prompt com aspas, quebras de linha, `--flag` no começo ou `$(...)`: vai ao CLI como um único argumento, nunca interpretado.
- Cliente da ponte que desconecta ou CLI que trava: vaga liberada, `BridgeError` sanitizado, sem processo órfão.
- Arquivo gerado fora de `out_dir`, link simbólico ou extensão diferente de imagem: recusado.
- `delegar` depois de ler Notion/Obsidian/memória no mesmo script: recusada.
- Caminho de imagem do Notion/Obsidian fora de `var/ponte/saida` (inclusive `..`): recusado.

---

## Frente LUNA (Codex) — branch `feat/ponte-luna`

### Task 1: Servidor da ponte

**Files:** Create `central_ia/agent_bridge.py`, `tests/test_agent_bridge.py`. Modelo de estilo: `central_ia/asr_server.py` e `tests/test_asr_server.py`.

**Interfaces:**
- Consumes: `central_ia.bridge_types` (`TaskRequest`, `TaskResult`, `Runner`, `BridgeError`, `TASK_KINDS`, `MAX_PROMPT_CHARS`, `MAX_FILE_BYTES`, `MAX_FILES`).
- Produces: `make_handler(run: Runner, token: str, out_root: Path, *, max_pending: int = 3, queue_wait_s: float = 120.0) -> type[BaseHTTPRequestHandler]`; `main() -> None` (env `BRIDGE_HOST` obrigatório, `BRIDGE_PORT=8082`, `BRIDGE_TOKEN_FILE`, `BRIDGE_OUT_DIR=var/ponte/saida`).
- Resposta 200: `{"text": str, "files": [{"name": str, "path": str, "b64": str | None}]}`; `b64` só se `size <= MAX_FILE_BYTES`.

- [x] Testes que falham: `test_sem_token_401_antes_do_corpo`, `test_kind_invalido_400`, `test_prompt_acima_do_limite_400`, `test_corpo_acima_de_64kib_413`, `test_ok_devolve_texto_e_arquivos_em_b64`, `test_quarta_requisicao_503`, `test_espera_acima_do_prazo_503`, `test_vaga_liberada_apos_erro`, `test_bridge_error_vira_500_sem_detalhe`, `test_log_nao_contem_prompt_nem_saida` (caplog).
- [x] Rodar: FALHAM. Implementar: `ThreadingHTTPServer`, uma execução por vez (Lock com timeout), `BoundedSemaphore`, pasta `out_root/<uuid>` criada por tarefa, no máximo `MAX_FILES` arquivos listados.
- [x] Rodar: PASSAM; ruff limpo. Commit `feat: servidor da ponte de agentes`.

### Task 4: Notion e Obsidian com imagem e página pai padrão

**Files:** Modify `central_ia/notion_tools.py` (≈linha 132), `central_ia/obsidian_tools.py`, `tests/test_notion_tools.py`, `tests/test_obsidian_tools.py`.

**Interfaces:**
- Produces: `notion_criar_pagina(pai="" | id, titulo, texto, imagem="" | caminho)`: `pai` vazio usa `NOTION_DEFAULT_PARENT_ID` (erro claro se ausente); `imagem` vira bloco `image` via upload de arquivo do Notion (`POST /v1/file_uploads`, envio do conteúdo, bloco `image` com `file_upload`). `obsidian_criar(..., imagem="" | caminho)`: copia para `Anexos/<nome>` e acrescenta `![[nome]]` à nota.
- Constante `IMAGE_ROOT = Path("var/ponte/saida")` resolvida em relação ao diretório do projeto; `resolve_image(path: str) -> Path` recusa fora da raiz, `..`, link simbólico e extensão fora de png/jpg/jpeg/webp.

- [x] Testes que falham: `test_pai_vazio_usa_padrao`, `test_pai_vazio_sem_padrao_erro_claro`, `test_imagem_fora_da_raiz_recusada` (inclui `../`), `test_extensao_invalida_recusada`, `test_notion_envia_upload_e_bloco_image` (transporte falso confere as chamadas), `test_obsidian_copia_para_anexos_e_linka`.
- [x] Implementar com a API de upload de arquivos do Notion; sem rede nos testes. Atualizar a revisão do portão de escrita para mostrar o nome do arquivo (arquivo do portão: `central_ia/write_gate.py`, só se necessário).
- [x] Rodar: PASSAM; ruff limpo. Commit `feat: Notion e Obsidian aceitam imagem; página pai padrão`.

---

## Frente SONNET (Claude) — branch `feat/ponte-sonnet`

### Task 2: Executores

**Files:** Create `central_ia/bridge_runners.py`, `tests/test_bridge_runners.py`.

**Interfaces:**
- Consumes: `central_ia.bridge_types`.
- Produces: `run_claude(request: TaskRequest, out_dir: Path, *, executable: str = "claude") -> TaskResult`; `run_codex_image(request: TaskRequest, out_dir: Path, *, executable: str = "codex") -> TaskResult`; `dispatch(request: TaskRequest, out_dir: Path) -> TaskResult` (`imagem` → Codex; `pesquisa`/`geral` → Claude) — este é o `Runner` usado por `agent_bridge.main`.

- [x] Testes que falham (com executável falso: script Python criado em `tmp_path` que registra os argumentos): `test_prompt_vai_como_um_unico_argumento` (prompt `--x $(rm -rf /)`), `test_claude_nega_ferramentas_de_arquivo_e_shell`, `test_claude_so_libera_mcp_permitidos`, `test_timeout_vira_bridge_error`, `test_exit_nonzero_vira_bridge_error_sem_saida`, `test_json_invalido_bridge_error`, `test_codex_arquivo_fora_de_out_dir_ignorado`, `test_codex_extensao_invalida_ignorada`, `test_codex_symlink_ignorado`, `test_cwd_e_pasta_temporaria_vazia`.
- [x] Implementar com `subprocess.run(list, shell=False, cwd=tmp, timeout=request.timeout_s, env=reduzido, capture_output=True)`; saída do CLI nunca vai a log nem a erro. Flags exatas do Claude e do Codex: confirme com `claude --help` e `codex exec --help` e registre no docstring.
- [x] Rodar: PASSAM; ruff limpo. Commit `feat: executores Claude e Codex da ponte`.

### Task 3: Cliente, ferramenta `delegar`, foto no Telegram, guarda de privacidade e prompts

**Files:** Create `central_ia/bridge_client.py`, `central_ia/agent_tools.py`, `tests/test_bridge_client.py`, `tests/test_agent_tools.py`. Modify `central_ia/telegram.py` (`send_photo`), `central_ia/telegram_runtime.py` (ligar a ferramenta, como `pc_wake`), `central_ia/code_mode.py` (guarda e prompts), `deploy/reimplantar-e5.sh` (copiar os módulos novos), `tests/test_telegram.py`, `tests/test_mcp_code_mode.py`, `tests/test_deploy_files.py`.

**Interfaces:**
- Produces: `BridgeClient(url: str, token: str, *, transport=None, timeout: float = 330.0)` com `submit(request: TaskRequest) -> TaskResult` (decodifica `b64`); `TelegramClient.send_photo(chat_id: str, name: str, data: bytes) -> int`; `load_agent_tools(environ) -> dict` ferramenta local `delegar(tipo: str, pedido: str) -> str`.
- Guarda: em `ServerCatalog`/execução de script, depois de uma chamada a servidor `casa` ou `memoria`, `delegar` levanta `CallRefused("delegar bloqueada depois de ler dados privados")`.

- [x] Testes que falham: `test_submit_decodifica_arquivos`, `test_ponte_fora_do_ar_pede_ligar`, `test_503_ocupado_mensagem_curta`, `test_send_photo_multipart_e_limite_5mib`, `test_delegar_envia_foto_ao_dono`, `test_delegar_recusada_depois_de_ler_casa`, `test_delegar_recusada_depois_de_memoria`, `test_prompt_manda_delegar_e_nao_perguntar_pai`, `test_deploy_copia_modulos_da_ponte`.
- [x] Implementar; prompts de `HYBRID_SYSTEM_PROMPT` e `CODE_MODE_SYSTEM_PROMPT`: usar `delegar` para web, documentação, pesquisa e imagem; não perguntar página pai (o MCP usa o padrão); ler `Perfil/Quem sou eu.md` em conversas pessoais; nunca pôr dado de notas ou pessoal no pedido do `delegar`.
- [x] Rodar: PASSAM (nas 10 falhas conhecidas de `test_mcp_code_mode` no PC, nada novo); ruff limpo. Commit `feat: ferramenta delegar, foto no Telegram e guarda de privacidade`.

---

## Frente AGY (Antigravity) — branch `feat/ponte-agy`

### Task 5: Scripts do PC e documentação

**Files:** Create `scripts/configurar-mcp-claude.ps1`, `scripts/iniciar-ponte-pc.ps1`, `docs/ponte-de-agentes.md`; Modify `docs/README.md`, `docs/visao-geral.md` (seção "Ponte de agentes").

- [x] `iniciar-ponte-pc.ps1`: cópia do padrão de `scripts/iniciar-asr-pc.ps1` (IP do `.env\hosts-tailscale.txt`, `BRIDGE_PORT=8082`, `BRIDGE_TOKEN_FILE=~\.oci\keys\bridge.key`, remove `.venv` do PATH, log em `var\ponte-pc.log`, executa `python -m central_ia.agent_bridge`).
- [x] `configurar-mcp-claude.ps1`: `claude mcp add` idempotente (checa `claude mcp list`) para tavily (`https://mcp.tavily.com/mcp/`), exa (`https://mcp.exa.ai/mcp`, `--header "x-api-key: <conteúdo de ~/.oci/keys/exa>"` sem ecoar), firecrawl (`https://mcp.firecrawl.dev/v2/mcp-oauth`), context7 e sequential-thinking (`npx -y @modelcontextprotocol/server-sequential-thinking`). Nunca imprime chave.
- [x] `docs/ponte-de-agentes.md`: diagrama, variáveis, como criar a tarefa agendada "Central IA - Ponte do PC" (comando para o operador), como gerar `bridge.key`, como testar; seção na visão geral.
- [x] Verificar: `pre-commit run --all-files` limpo (script sem segredo). Commit `feat: scripts e documentação da ponte`.

---

## Orquestrador (Regente)

- [ ] Entrevista do perfil com o operador → `Perfil/Quem sou eu.md` no cofre.
- [ ] Revisão da Lince por frente; correções P1/P2; merge com permissão; suíte; pre-commit.
- [ ] Testador (Sonnet, `claude-in-chrome`): bot de teste no PC + Telegram Web; roteiro sem digitar confirmações; iterar com os implementadores.
- [ ] HTML final do que foi feito e testado.

---

# ADENDO (03/11/2026): MCPs direto no Chargar; ponte só para imagem

Decisão do operador: Tavily, Exa, Firecrawl, Context7 e Zapier são usados **pelo Chargar (Gemma)**, como o Notion; a ponte fica só para
**imagem** (Codex `image_gen`). Teste de viabilidade: Tavily e Exa respondem `initialize` em SSE (`text/event-stream`); a Exa devolve
`mcp-session-id`; Tavily usa `Authorization: Bearer`, Exa usa `x-api-key`; Zapier usa `Authorization: Bearer <token>` em
`https://mcp.zapier.com/api/v1/connect`. Chaves na e5 em `~/central-ia/.env/{tavily,exa,firecrawl,context7,zapier}.key` (modo 600).

Cotas (grátis): Tavily 1500 créditos/mês; Firecrawl 1000 créditos; Exa US$ 10; Context7 1000 chamadas/mês; Zapier 100 tasks/mês
(chamada de ação pode contar mais de uma task). Perfil do operador: nunca gastar cota sem avisar.

## Task 6 — Cliente MCP v2 (Ourives, branch `feat/mcp-sonnet`)
**Files:** Modify `central_ia/mcp_client.py`, `tests/test_mcp_client.py`.
**Interfaces:** `McpServer` ganha `header: str = "Authorization"` e `scheme: str = "Bearer"` (valor enviado: `"<scheme> <token>"` ou só `<token>` se
`scheme == ""`); `McpHttpClient` faz `initialize` + `notifications/initialized` uma vez por cliente, guarda `Mcp-Session-Id` quando vier e o reenvia,
manda `Accept: application/json, text/event-stream`, e lê resposta JSON ou SSE (`data:` com o JSON-RPC cujo `id` bate). Falha de sessão (404/400
com sessão) refaz o `initialize` uma vez. Mensagens de erro continuam fixas, sem corpo da resposta.
- [x] Testes: `test_sse_resposta_lida`, `test_session_id_reenviado`, `test_header_x_api_key_sem_scheme`, `test_initialize_uma_vez`, `test_sessao_expirada_reinicia_uma_vez`, `test_erro_sem_corpo_da_resposta`, `test_token_nao_aparece_em_repr_nem_erro`.
- [x] Implementar, ruff, pre-commit, commit `feat: cliente MCP com sessão, SSE e cabeçalho configurável`.

## Task 7 — Configuração, deploy e orçamento (Ferreiro ou Cinzel, branch `feat/mcp-config`)
**Files:** Modify `deploy/chargar-mcp-servers.example.json`, `deploy/reimplantar-e5.sh`, `central_ia/code_mode.py` (`load_servers`), `tests/test_mcp_code_mode.py`, `tests/test_deploy_files.py`; Create `central_ia/mcp_budget.py`, `tests/test_mcp_budget.py`; `docs/mcp-code-mode.md`.
**Interfaces:** entradas `tavily` (`https://mcp.tavily.com/mcp/`), `exa` (`https://mcp.exa.ai/mcp`, `header: "x-api-key"`, `scheme: ""`), `firecrawl`, `context7`, `zapier`, todas com `token_file` (`~/central-ia/.env/<nome>.key`) e `cloud: true`. `MonthlyBudget(path: Path, limits: Mapping[str, int], clock=...)` com `charge(server: str) -> None` (levanta `BudgetExceeded` ao passar do limite) e `remaining(server) -> int`; contagem em `var/mcp-budget.json`, reinício no mês novo; aviso ao operador ao cruzar 80%.
Limites padrão por mês: tavily 1400, firecrawl 900, context7 900, exa 500, zapier 40 (margem de segurança). Recusa clara: "cota do mês de <servidor> esgotada".
- [x] Orçamento (`central_ia/mcp_budget.py`): testes de limite, mês novo, aviso 80% persistente, arquivo corrompido (falha fechada) e limites padrão; implementar contagem JSON e relógio injetável.
- [ ] Configuração/deploy: `test_load_servers_le_header_scheme_cloud`, `test_deploy_nao_copia_chaves`.
- [ ] Commit de configuração/deploy: `feat: MCPs de nuvem configurados com orçamento mensal`.
- [x] Commit do orçamento: `feat: orçamento mensal de MCPs`.

## Task 8 — Guarda de nuvem e Zapier (Ourives, após Task 6)
**Files:** Modify `central_ia/code_mode.py`, `central_ia/write_gate.py` se preciso, `tests/test_mcp_code_mode.py`, `tests/test_write_gate.py`.
- [ ] Servidor com `cloud: true` entra na regra por mensagem do dono: depois de ler dado privado (casa/memória/Notion/Obsidian) a ferramenta de nuvem é recusada até a próxima mensagem; e o inverso NÃO se aplica (ler a web e depois o Notion é permitido).
- [ ] Ferramentas de escrita do Zapier (`execute_zapier_write_action`) só pelo `CONFIRMO ESCRITA` (argumentos congelados na revisão); `execute_zapier_read_action` livre mas cobrada no orçamento; descoberta/habilitação de ações do Zapier (`enable_zapier_action`, `create_zapier_skill`, `write_code_action`, `manage_zapier_connections`, `auto_provision_mcp`) RECUSADAS (lista de permitidas explícita, não de negadas).
- [ ] Prompt: usar Zapier só a pedido explícito (cota de 100 tasks/mês); `sequential-thinking` NÃO é servidor: implementado como ferramenta local `pensar(passos)` sem rede (devolve os passos numerados para o modelo organizar), no `agent_tools.py`.
- [ ] Testes: `test_nuvem_recusada_depois_de_ler_privado`, `test_ler_web_depois_notion_ok`, `test_zapier_write_exige_confirmo`, `test_zapier_lista_permitida`, `test_pensar_local_sem_rede`.
- [ ] Commit `feat: guarda de nuvem, Zapier com confirmação e ferramenta pensar`.

## Task 9 — `delegar` só imagem (Cinzel ou Ferreiro, após o merge da ponte)
- [x] `agent_tools.delegar(tipo, pedido)` aceita só `imagem`; `pesquisa`/`geral` recusadas com mensagem curta; remover `run_claude` do `dispatch` (código do runner Claude fica fora do caminho, apague se não houver uso); prompts e docs atualizados (`docs/ponte-de-agentes.md`, `docs/visao-geral.md`); `scripts/configurar-mcp-claude.ps1` deixa de ser necessário: documentar como opcional.
- [x] Testes ajustados; commit `refactor: ponte só gera imagem`.

## Teste de ponta a ponta (Regente + testador Sonnet)
Bot de teste no PC, Telegram Web no Chrome: busca na web (Tavily/Exa), documentação (Context7), página (Firecrawl), imagem (Codex) enviada ao Telegram,
nota Notion com imagem (parar antes do CONFIRMO: o operador confirma), Zapier só leitura. Sem digitar confirmações.
