# Chargar: cache de ferramentas, cache de prompt e 30 turnos — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Respostas mais rápidas do Chargar e memória curta de 30 turnos, sem trocar o modelo.

**Architecture:** Histórico cortado em blocos em `Conversation` (`agent_chat.py`); cache de resultado de leitura
dentro de `_guarded_call` (`code_mode.py`), por mensagem e entre mensagens com TTL, limpo por escrita e
`/zerar`; lista de ferramentas estável só depois de medir o cache de prompt do `llama-server`.

**Tech Stack:** Python 3.11+, biblioteca padrão, pytest/unittest, ruff.

**Spec:** `docs/superpowers/specs/2026-11-13-chargar-cache-turnos-design.md`

## Global Constraints

- Sem dependência nova. Type hints e docstring em toda função pública; `logging`, nunca `print`.
- `_MAX_TURNS = 30`; `CHARGAR_MAX_TURNS` (inteiro positivo; inválido usa 30 e avisa no log).
- Corte em blocos: só quando passar de `max_turns + 10` turnos, volta para `max_turns`.
- TTL entre mensagens: 120 s. Limite: 64 entradas e 200 KB (soma de `len` dos resultados).
- Lista branca entre mensagens: `memoria_buscar`, `arquivos_buscar`, `obsidian_listar`, `obsidian_buscar`,
  `notion_buscar`, `notion_ler_pagina` e as leituras de agenda e tarefas do Google (nomes conferidos em
  `GOOGLE_TOOLS`, só as que não são `is_write_tool`).
- Nunca entre mensagens: `agora`, `pc_print`, `pc_abrir`, `e2_*`, `PUBLIC_WEB_TOOLS`, qualquer `is_write_tool`.
- Prefixo da repetição no mesmo pedido: `"Já consultado neste pedido; não repita: responda com isto.\n"`.
- Log da chamada em cache: `ferramenta servidor=<s> nome=<t> ms=0 resultado=cache`, sem argumentos.
- Commit: `git add` só dos arquivos da tarefa; gitleaks por `powershell -File scripts/gitleaks-wsl.ps1`
  (rc 0), depois `SKIP=gitleaks git commit`. Sem push.

## Review Focus

- Leitura em cache precisa marcar `state.read_private`/`read_external` como a real: senão a web pública
  passa depois de um dado privado servido do cache (teste na Tarefa 2).
- A trava de alegação (`executed_tools`) tem de ver a ferramenta servida do cache como executada
  (teste na Tarefa 2).
- Escrita confirmada pelo cartão em outra thread tem de limpar o cache antes da próxima leitura
  (teste na Tarefa 2).
- `pc_print`/`pc_abrir` repetidos no mesmo pedido não podem reexecutar, mas a primeira chamada sempre roda
  (teste na Tarefa 2).
- `inject` (foto, vídeo) e `reply` usam o mesmo corte em blocos (teste na Tarefa 1).

---

### Task 1: Histórico de 30 turnos cortado em blocos

**Files:**
- Modify: `central_ia/agent_chat.py:113` (`_MAX_TURNS`), `:443-444` (`reply`), `:602` (`inject`)
- Modify: `central_ia/telegram_runtime.py:1128-1139` (`_build_conversation`)
- Test: `tests/test_agent_chat.py`, `tests/test_telegram_runtime.py`

**Interfaces:**
- Produces: `Conversation._trim() -> None` (privado, usado por `reply` e `inject`);
  `max_turns_from_env(values: Mapping[str, str]) -> int` em `telegram_runtime.py`.

- [ ] **Step 1: Testes que falham**

```python
def test_history_keeps_between_30_and_40_turns():
    conv = Conversation(FakeClient(), max_turns=30)
    for i in range(40):
        conv.reply(f"p{i}")
    assert len(conv._history) == 80          # ainda não cortou
    conv.reply("p40")
    assert len(conv._history) == 60          # cortou em bloco para 30
    assert conv._history[0]["content"] == "p11"

def test_inject_uses_block_trim():  # 41 injeções -> 30 turnos
def test_default_max_turns_is_30():  # Conversation(FakeClient())._max_turns == 30
def test_max_turns_env(): # "45" -> 45; "abc", "0", "-3", "" -> 30 (assertLogs WARNING nos inválidos não vazios)
def test_contexto_shows_limit_30():  # "limite: 30 turnos" in describe_context()
```

- [ ] **Step 2:** `python -m pytest tests/test_agent_chat.py tests/test_telegram_runtime.py -q -k "turns or contexto"` → FAIL.
- [ ] **Step 3:** `_MAX_TURNS = 30` (atualizar o comentário da medição); `_trim` corta para `2*max_turns`
  só quando `len(_history) > 2*(max_turns+10)`; `reply` e `inject` chamam `_trim`.
  `max_turns_from_env` lê `CHARGAR_MAX_TURNS`; `_build_conversation` passa `max_turns=` às duas `Conversation(...)`.
- [ ] **Step 4:** mesmo comando → PASS; `python -m pytest tests -q --ignore=bench-local --ignore=tests/test_planilha_tools.py` sem falha nova.
- [ ] **Step 5:** commit `feat(chargar): 30 turnos e corte do historico em blocos`.

### Task 2: Cache de leitura por mensagem e entre mensagens

**Files:**
- Modify: `central_ia/code_mode.py` (`_RunState`, `_guarded_call:1013`, `ServerCatalog._invoke_logged:557`, `HybridTools.clear_session_privacy:1399`)
- Test: `tests/test_mcp_code_mode.py`

**Interfaces:**
- Produces: classe `ReadCache` em `code_mode.py`:
  `get(key: str, now: float) -> str | None`, `put(key: str, value: str, now: float) -> None`, `clear() -> None`;
  `ServerCatalog.read_cache: ReadCache` (um por catálogo; relógio injetável `clock: Callable[[], float]`);
  `ServerCatalog.mark_executed(tool: str) -> None`; constante `CACHEABLE_READS: frozenset[str]`.
- `_RunState.read_results` passa a valer para toda leitura (não só Zapier); o Zapier mantém `_slim_read_result`.

- [ ] **Step 1: Testes que falham**

```python
def test_same_call_twice_in_message_runs_once_and_warns():
    # catálogo dublê conta chamadas; 2x memoria_buscar {"q":"x"} -> 1 chamada real
    assert second.startswith("Já consultado neste pedido; não repita: responda com isto.\n")
def test_pc_print_repeated_does_not_rerun():          # 1 execução real, 2ª com o prefixo
def test_cacheable_read_reused_across_messages_within_120s():  # begin_message entre as duas; clock +119 -> 1 chamada
def test_cache_expires_after_120s():                  # clock +121 -> 2 chamadas
def test_agora_never_cached_across_messages():        # 2 mensagens -> 2 chamadas
def test_write_clears_cache():                        # leitura, escrita confirmada (WriteGate real), leitura -> 2 leituras reais
def test_zerar_clears_cache():                        # clear_session_privacy() -> nova chamada real
def test_cached_read_marks_private_and_blocks_public_web():  # 2ª mensagem servida do cache; depois web pública -> CallRefused
def test_cached_read_counts_as_executed():             # executed_tools contém a ferramenta servida do cache
def test_cache_respects_64_entries_and_200kb():        # 65ª entrada derruba a mais antiga; valor > 200 KB não entra
def test_cache_hit_logs_resultado_cache():            # assertLogs contém "resultado=cache" e não contém o argumento
```

- [ ] **Step 2:** `python -m pytest tests/test_mcp_code_mode.py -q -k cache` → FAIL.
- [ ] **Step 3:** Em `_guarded_call`, depois das marcas de privacidade: chave
  `f"{server}|{tool}|{json.dumps(arguments, sort_keys=True, default=str)}"`; achou em `state.read_results`
  → prefixo + resultado; senão, se `tool in CACHEABLE_READS`, tenta `catalog.read_cache`; senão chama.
  Toda resposta servida de cache chama `catalog.mark_executed(tool)` e loga `resultado=cache`.
  `_invoke_logged` limpa `read_cache` quando `is_write_tool(tool)` e o resultado foi `ok`.
  `clear_session_privacy` limpa `read_cache`. Política de saída do cache: ordem de inserção (FIFO).
- [ ] **Step 4:** mesmo comando → PASS; suíte de `test_mcp_code_mode.py` inteira no WSL
  (`python3 -m pytest tests/test_mcp_code_mode.py -q`, precisa de `resource`) sem falha nova.
- [ ] **Step 5:** commit `feat(chargar): cache de leitura de ferramentas por pedido e por 120 s`.

### Task 3: Medir o cache de prompt (decide a Tarefa 4)

**Files:**
- Create: `docs/benchmarks/cache-prompt-2026-11.md`

- [ ] **Step 1:** Com o dono, depois do deploy das Tarefas 1–2 (`bash deploy/reimplantar-e5.sh`, rodado pelo
  dono com `!`): mandar ~20 mensagens pelo bot de teste em três grupos: mesmo assunto (grupos iguais),
  assuntos alternados (grupos diferentes), conversa com histórico cheio.
- [ ] **Step 2:** No WSL do PC, ler o log do `llama-server` por mensagem: tokens de prompt avaliados contra
  tokens reaproveitados do cache (`n_past`/`cache_n`, conforme a versão). Conferir se o OmniRoute repassa
  `cache_prompt`.
- [ ] **Step 3:** Registrar a tabela (grupo, tokens avaliados, reaproveitados, `modelo=` do log da e5) e a
  conclusão: a troca de grupos anula o cache? Sim → Tarefa 4. Não → Tarefa 4 é cancelada e anotada no doc.
- [ ] **Step 4:** commit `docs: medicao do cache de prompt do Chargar`.

### Task 4 (condicional): Lista de ferramentas estável na sessão

**Files:**
- Modify: `central_ia/code_mode.py` (`HybridTools.select_for_message:1376`, `definitions:1444`)
- Test: `tests/test_mcp_code_mode.py`

**Interfaces:**
- Produces: `HybridTools(..., clock: Callable[[], float] = time.monotonic)`; grupos acumulados por 600 s.

- [ ] **Step 1: Testes que falham**

```python
def test_groups_accumulate_for_10_minutes():   # "notas" e depois "pesquise" -> obsidian e web anunciados; +601 s -> só web
def test_definitions_order_is_stable():        # mesmas ferramentas em ordem (servidor, nome) independente da ordem de seleção
def test_zerar_resets_groups():                # clear_session_privacy() volta a {"notion"}
```

- [ ] **Step 2:** `python -m pytest tests/test_mcp_code_mode.py -q -k "groups or order"` → FAIL.
- [ ] **Step 3:** `select_for_message` soma os grupos com o carimbo de tempo da última menção; descarta os de
  mais de 600 s; `definitions` ordena por `(servidor, nome)`; locais e `execute_code` ficam no fim, como hoje.
- [ ] **Step 4:** PASS; repetir a medição da Tarefa 3 e anexar o antes/depois ao mesmo documento.
- [ ] **Step 5:** commit `perf(chargar): lista de ferramentas estavel para o cache de prompt`.

### Task 5: Fechamento

- [ ] **Step 1:** `ruff check .`; `pre-commit run --files <arquivos tocados>`; suíte inteira sem falha nova.
- [ ] **Step 2:** Deploy pelo dono; comparar `conversa respondida em` (mediana e p90 de `gemma-64k`) com a
  linha de base do spec (7,4 s / 28,3 s) depois de ~50 respostas.
- [ ] **Step 3:** Revisão por modelo diferente do autor; handoff da frente e `HANDOFF-estado-atual.md`.
