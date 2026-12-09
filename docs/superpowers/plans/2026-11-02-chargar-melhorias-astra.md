# Melhorias do Chargar (Astra) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar as melhorias 1–5 da Astra no Chargar (formatação, cache de falhas MCP, fila do ASR, diagnóstico, reação de recebido).

**Architecture:** Mudanças pequenas e isoladas nos módulos existentes; a formatação vira um módulo novo e puro (`telegram_format.py`) chamado por `TelegramClient.send_message`. Duas frentes em worktrees separadas, integradas por mim (orquestrador) e revisadas pela Lince.

**Tech Stack:** Python 3.11+, pytest, ruff, biblioteca padrão.

**Spec:** `docs/superpowers/specs/2026-11-02-chargar-melhorias-astra-design.md`

## Global Constraints

- Regras de `AGENTS.md`: type hints, docstrings em módulo/classe/função pública, `logging` (nada de `print`), sem `shell=True`, sem segredos, sem dado pessoal em log ou erro.
- Sem push, sem merge, sem ssh/scp, sem tocar a e5/e2/PC além de rodar testes locais.
- `git add` só dos arquivos da tarefa; um commit por tarefa; mensagem em português no estilo `feat:`/`fix:`/`docs:`.
- Antes de encerrar cada tarefa: `python -m pytest <testes da tarefa> -q`, `ruff check central_ia tests`, e no fim `pre-commit run --all-files`. Falhas conhecidas (13, `docs/superpowers/plans/falhas-conhecidas-main.txt`) não podem aumentar.
- Teste que usa HTTP real do Telegram é proibido: injete transporte/falso.

## Review Focus

- Texto do modelo com `<`, `>`, `&` e `<script>`: deve sair escapado, nunca como tag.
- `**` sem fechamento, `` ` `` sem fechamento e blocos de código sem fim: viram texto literal, nunca tag aberta.
- Texto de exatamente 4096 e 4097 caracteres, e um único parágrafo sem espaços acima de 4096: divide sem perder caractere.
- Servidor MCP que falha e volta a funcionar depois de 30 s: deve ser tentado de novo e limpar a falha.
- Cliente do ASR que desconecta enquanto espera na fila: a vaga tem de ser liberada.

---

## Frente CODEX — branch `feat/melhorias-codex` (tarefas 1 e 3)

### Task 1: Formatação e divisão das mensagens

**Files:**
- Create: `central_ia/telegram_format.py`, `tests/test_telegram_format.py`
- Modify: `central_ia/telegram.py` (`TelegramClient.send_message`, constante `_MAX_TEXT_CHARS`), `tests/test_telegram.py`

**Interfaces:**
- Produces: `render_html(text: str) -> str` (escapa e converte as marcações permitidas); `split_message(text: str, limit: int = 4096) -> list[str]` (blocos já em HTML, cada um com `len(bloco) <= limit` e tags balanceadas).
- `TelegramClient.send_message(chat_id: str, text: str) -> int` mantém a assinatura; envia cada bloco com `parse_mode="HTML"` e devolve o `message_id` do **último** bloco. Texto vazio continua levantando `TelegramError("Texto vazio")`. O erro "Texto acima do limite" deixa de existir.

- [ ] **Step 1: Testes que falham** em `tests/test_telegram_format.py`: `test_escapa_html` (`"a < b & <script>"` não contém `<script>` cru), `test_converte_negrito_italico_codigo` (`"**oi** _x_ \`c\`"` → `<b>oi</b> <i>x</i> <code>c</code>`), `test_bloco_de_codigo_vira_pre`, `test_marcacao_sem_fechar_fica_literal`, `test_split_exato_4096_e_4097`, `test_split_sem_espacos_nao_perde_caracter` (junta os blocos sem tags e compara com o original escapado), `test_split_nao_atravessa_tag` (cada bloco tem tags balanceadas).
- [ ] **Step 2: Rodar** `python -m pytest tests/test_telegram_format.py -q` → FALHA (módulo ausente).
- [ ] **Step 3: Implementar** `render_html` e `split_message` em `central_ia/telegram_format.py`. Abordagem: tokenizar o texto original em pedaços (texto, negrito, itálico, código, bloco) ANTES de escapar; divisão feita sobre o texto-fonte em pontos seguros (parágrafo > linha > espaço > corte duro), renderizando cada fatia e reduzindo-a se o HTML passar do limite.
- [ ] **Step 4: Atualizar** `send_message` em `central_ia/telegram.py` para usar `split_message`, enviar `parse_mode="HTML"` por bloco, e atualizar `tests/test_telegram.py` (teste novo: texto de 9000 caracteres gera 3 chamadas `sendMessage`, todas com `parse_mode == "HTML"`; teste existente de "acima do limite" vira o de divisão). Conferir também `telegram.py:278` (`extract_owner_messages` usa `_MAX_TEXT_CHARS` para entrada: NÃO mudar o limite de entrada).
- [ ] **Step 5: Rodar** `python -m pytest tests/test_telegram_format.py tests/test_telegram.py tests/test_telegram_runtime.py -q` → PASSA; `ruff check central_ia tests` limpo.
- [ ] **Step 6: Commit** `git add central_ia/telegram_format.py central_ia/telegram.py tests/test_telegram_format.py tests/test_telegram.py && git commit -m "feat: formatação HTML e divisão das mensagens do Telegram"`

### Task 3: Admissão e espera limitadas no ASR

**Files:**
- Modify: `central_ia/asr_server.py` (`make_handler`), `tests/test_asr_server.py`

**Interfaces:**
- Produces: constantes `MAX_PENDING = 4` e `QUEUE_WAIT_S = 120.0` em `central_ia/asr_server.py`; `make_handler(transcribe, token, *, max_pending: int = MAX_PENDING, queue_wait_s: float = QUEUE_WAIT_S)`.

- [ ] **Step 1: Testes que falham**: `test_quinta_requisicao_recebe_503_sem_ler_corpo` (transcritor bloqueado por evento; com `max_pending=2`, a 3ª recebe 503 `{"error": "ocupado"}`), `test_espera_acima_do_prazo_recebe_503` (`queue_wait_s=0.2`), `test_vaga_liberada_apos_erro_e_apos_desconexao` (depois de uma falha 500/400 uma nova requisição é aceita).
- [ ] **Step 2: Rodar** `python -m pytest tests/test_asr_server.py -q` → os 3 novos FALHAM.
- [ ] **Step 3: Implementar**: um `threading.BoundedSemaphore(max_pending)` adquirido sem bloqueio logo após a autenticação e a checagem de rota (antes de ler o corpo), liberado em `finally`; o `busy` Lock passa a ser adquirido com `timeout=queue_wait_s` (falha → 503). Resposta 503 em `{"error": "ocupado"}`.
- [ ] **Step 4: Rodar** `python -m pytest tests/test_asr_server.py -q` → PASSA, incluindo os 16 testes antigos; `ruff check` limpo.
- [ ] **Step 5: Commit** `git add central_ia/asr_server.py tests/test_asr_server.py && git commit -m "feat: ASR com admissão e espera limitadas (503 quando ocupado)"`

---

## Frente CLAUDE — branch `feat/melhorias-claude` (tarefas 2, 4 e 5)

### Task 2: Cache curto de falhas dos servidores MCP

**Files:**
- Modify: `central_ia/code_mode.py` (onde `list_tools` e `call_tool` dos clientes são usados, linhas ~160–265 e ~450), `tests/test_code_mode.py`

**Interfaces:**
- Produces: `FAILURE_TTL_S = 30.0` em `central_ia/code_mode.py`; o objeto que guarda `_clients` ganha um parâmetro `clock: Callable[[], float] = time.monotonic` e o método privado `_is_down(server: str) -> bool`.

- [ ] **Step 1: Testes que falham**: `test_servidor_que_falhou_nao_e_chamado_por_30s` (transporte falso conta chamadas; após `McpError`, a 2ª chamada em +10 s não toca o transporte e devolve a mensagem de indisponível), `test_tenta_de_novo_depois_do_prazo` (+31 s volta a chamar), `test_sucesso_limpa_a_falha`.
- [ ] **Step 2: Rodar** `python -m pytest tests/test_code_mode.py -q -k "falhou or prazo or limpa"` → FALHA.
- [ ] **Step 3: Implementar** o cache `dict[str, float]` (servidor → instante da falha) com relógio injetável; registrar a falha onde `McpError` é capturado hoje, consultar antes de chamar.
- [ ] **Step 4: Rodar** `python -m pytest tests/test_code_mode.py tests/test_mcp_client.py -q` → PASSA (no PC, as 10 falhas conhecidas de `test_mcp_code_mode` não contam; não as mexer).
- [ ] **Step 5: Commit** `git add central_ia/code_mode.py tests/test_code_mode.py && git commit -m "feat: cache de 30 s das falhas dos servidores MCP"`

### Task 4: Diagnóstico sanitizado por ferramenta

**Files:**
- Modify: `central_ia/code_mode.py` (chamada de ferramenta MCP e local, ~linhas 245 e 660–680), `docs/visao-geral.md`, `tests/test_code_mode.py`

**Interfaces:**
- Produces: função privada `_log_call(server: str, tool: str, started: float, outcome: str) -> None` em `central_ia/code_mode.py`; linha de log `ferramenta servidor=<s> nome=<t> ms=<n> resultado=<ok|erro|recusada>`.

- [ ] **Step 1: Teste que falha**: `test_log_de_chamada_sem_argumentos_nem_resposta` (usa `caplog`; chama a ferramenta com argumento `"cpf 123.456.789-00"` e resposta com o mesmo texto; a linha contém servidor, nome, `ms=` e `resultado=ok`, e NÃO contém o argumento nem a resposta; falha de `McpError` gera `resultado=erro` sem a mensagem da exceção).
- [ ] **Step 2: Rodar** o teste → FALHA.
- [ ] **Step 3: Implementar** `_log_call` e chamá-la nos pontos de despacho (MCP e ferramentas locais), medindo com `time.perf_counter`.
- [ ] **Step 4: Documentar** em `docs/visao-geral.md` uma seção "Diagnóstico" (5–8 linhas): formato da linha, onde ler (`journalctl -u central-ia-chargar`), o que nunca é registrado.
- [ ] **Step 5: Rodar** `python -m pytest tests/test_code_mode.py -q` e `ruff check` → PASSA.
- [ ] **Step 6: Commit** `git add central_ia/code_mode.py docs/visao-geral.md tests/test_code_mode.py && git commit -m "feat: log sanitizado por chamada de ferramenta"`

### Task 5: Reação de recebido

**Files:**
- Modify: `central_ia/telegram.py` (novo `TelegramClient.set_reaction`), `central_ia/telegram_runtime.py` (chamada ao receber mensagem do dono), `tests/test_telegram.py`, `tests/test_telegram_runtime.py`

**Interfaces:**
- Produces: `TelegramClient.set_reaction(chat_id: str, message_id: int, emoji: str = "👀") -> None` (POST `setMessageReaction` com `reaction=[{"type": "emoji", "emoji": emoji}]`).
- Consumes: `message_id` já presente nas atualizações de `extract_owner_messages`/`extract_owner_media` (se hoje só vem o `update_id`, ler `message["message_id"]` e propagar sem mudar a assinatura pública usada pelos testes atuais — decidir o menor desvio e registrar no commit).

- [ ] **Step 1: Testes que falham**: `test_set_reaction_envia_emoji` (transporte falso confere método e payload), `test_falha_da_reacao_nao_derruba_a_conversa` (reação levanta `TelegramError`; a resposta ao dono ainda é enviada), `test_reacao_nao_confirma_escrita` (mensagem com reação 👍 simulada no texto não satisfaz `CONFIRMO ESCRITA`).
- [ ] **Step 2: Rodar** → FALHA.
- [ ] **Step 3: Implementar** `set_reaction` e a chamada em `telegram_runtime.py`, dentro de `try/except Exception` com log `type(error).__name__`.
- [ ] **Step 4: Rodar** `python -m pytest tests/test_telegram.py tests/test_telegram_runtime.py -q` e `ruff check` → PASSA.
- [ ] **Step 5: Commit** `git add central_ia/telegram.py central_ia/telegram_runtime.py tests/test_telegram.py tests/test_telegram_runtime.py && git commit -m "feat: bot reage 👀 ao receber mensagem do dono"`

---

## Integração (orquestrador)

- [ ] Revisar cada branch (Lince, `maestri ask`), corrigir achados P1/P2.
- [ ] `git merge --no-ff` de `feat/melhorias-codex` e depois `feat/melhorias-claude` em `main` (conflito esperado em `central_ia/telegram.py`: resolver mantendo `set_reaction` e o novo `send_message`). **Só com permissão do operador.**
- [ ] Rodar a suíte inteira: falhas = as 13 conhecidas, nada além. `pre-commit run --all-files`.
- [ ] Atualizar `docs/visao-geral.md/.html` (ideias 1–5 implementadas) e `HANDOFF-chargar.md`; apagar worktrees e branches.
- [ ] Deploy na e5 e teste real no bot: **operador roda** `bash deploy/reimplantar-e5.sh` (o classificador bloqueia deploy); `deploy/reimplantar-e5.sh` já copia `telegram.py`; incluir `telegram_format.py` na lista de arquivos copiados (tarefa do orquestrador).
