# Comandos do PC e Maestri pelo Chargar — plano de implementação

> **Para agentes:** use superpowers:executing-plans (tarefa a tarefa; checkboxes `- [x]`). Leia `AGENTS.md` antes de agir.

**Meta:** o bot chama as ferramentas em vez de perguntar; arquiva/apaga com confirmação; `/desligar`, `/maestri`; Maestri sobe no logon.

**Arquitetura:** ferramentas novas no MCP do PC (`pc_tools.py`, `notion_tools.py`, `obsidian_tools.py`), todas gravações passam pelo `write_gate` do Chargar (e5); comandos do dono em `telegram_runtime.py` seguem o padrão de `/ligar` e `/contexto`.

**Spec:** `docs/superpowers/specs/2026-11-03-pc-comandos-maestri-design.md` (leia primeiro).

## Restrições globais
- Python 3.11+, type hints e docstring em tudo que é público, `logging` (sem `print`), sem `shell=True`, sem segredos nem IPs no git.
- Argumentos do modelo nunca chegam a comando de sistema (comandos fixos).
- Todo código novo com teste; commits direto na `main`, `git add` só dos arquivos da tarefa, **sem push**.
- Antes de dar pronto: `python -m pytest tests -q --ignore=bench-local` (13 falhas conhecidas em `INDICE.md`), `ruff check .`, `.venv/Scripts/pre-commit run --all-files`.
- Código do MCP do PC **não** vai no deploy da e5 e só vale após reiniciar "Central IA - MCP do PC" (administrador): não faça isso; o operador faz.

## Foco da revisão (cada linha tem teste na tarefa dona)
1. `notion_arquivar_pagina` com página cujo pai não é `NOTION_DEFAULT_PARENT_ID` → recusa (Task 2).
2. `obsidian_apagar_nota` com `..`, caminho absoluto, link simbólico, arquivo que não é `.md` ou já dentro de `_lixeira` → recusa; nome repetido na lixeira não sobrescreve (Task 2).
3. `/desligar` repetido ou confirmação expirada não desliga duas vezes; cancelar sem desligamento pendente responde sem erro (Tasks 3 e 4).
4. `maestri_abrir` com o Maestri já aberto → "já aberto", sem segunda instância; rajada respeita o intervalo (Task 3).
5. Argumentos extras do modelo em `pc_desligar`/`maestri_abrir` são ignorados (Task 3).

---

### Task 1: Bot para de perguntar o que já sabe (F1)

**Files:**
- Modify: `central_ia/write_gate.py:31` (`_WRITE_NAME`), `central_ia/notion_tools.py:83-92`, o prompt do sistema do Chargar (achar com `grep -n "search_tools" central_ia/agent_chat.py`)
- Test: `tests/test_write_gate.py` (criar se não existir; senão o arquivo que já testa `_WRITE_NAME`), `tests/test_notion_tools.py`

**Interfaces:**
- Produces: `_WRITE_NAME` passa a casar `arquivar` e `desligar` (além de criar|anexar|escrever|editar|atualizar|apagar|excluir). Tasks 2–4 contam com isso.

- [x] **Step 1: testes que falham:** `test_write_name_matches_arquivar_and_desligar` (`notion_arquivar_pagina`, `obsidian_apagar_nota`, `pc_desligar` são escrita; `pc_cancelar_desligamento`, `maestri_abrir`, `notion_buscar` não); `test_notion_criar_pagina_description_does_not_ask_parent` (a descrição de `notion_criar_pagina` não contém "id do pai" e diz que o pai é fixo; `pai` fora de `required`).
- [x] **Step 2:** rode `pytest tests/test_write_gate.py tests/test_notion_tools.py -q`; esperado: FAIL.
- [x] **Step 3:** `_WRITE_NAME` ganha `arquivar|desligar`. Descrição de `notion_criar_pagina`: "Cria uma página nova em 'Notas do Chargar' (o local é fixo; não pergunte nem envie `pai`), com título e texto. O operador precisa confirmar antes de gravar." Uma linha no prompt do sistema: "Não peça ao dono o que `search_tools` descobre (aplicativo do Zapier, id de página do Notion); chame a ferramenta."
- [x] **Step 4:** testes verdes; `ruff check .`.
- [x] **Step 5:** commit `fix: bot chama a ferramenta em vez de perguntar o pai do Notion`.

### Task 2: Arquivar no Notion e apagar para a lixeira no Obsidian (F2)

**Files:**
- Modify: `central_ia/notion_tools.py`, `central_ia/obsidian_tools.py` (ver o padrão de `create_page` e de `obsidian_escrever`)
- Test: `tests/test_notion_tools.py`, `tests/test_obsidian_tools.py`

**Interfaces:**
- Produces: ferramentas `notion_arquivar_pagina` (`{"pagina": str}`) e `obsidian_apagar_nota` (`{"caminho": str}`); ambas retornam texto curto de confirmação; erro → `ValueError` com mensagem objetiva, sem dado pessoal.

- [x] **Step 1: testes que falham** (um por linha do foco 1 e 2, mais o caminho feliz): `test_arquivar_pagina_ok` (PATCH `archived: true` na página cujo pai é o padrão), `test_arquivar_pagina_outro_pai_recusa`, `test_apagar_nota_move_para_lixeira_datada`, `test_apagar_nota_recusa_traversal_absoluto_symlink_nao_md_e_ja_na_lixeira`, `test_apagar_nota_nome_repetido_nao_sobrescreve`.
- [x] **Step 2:** rode os dois arquivos de teste; FAIL.
- [x] **Step 3: `notion_tools.py`:** `NotionTools.archive_page(arguments: dict[str, Any]) -> str`: valida o id com `_PAGE_ID`, faz GET da página, compara `parent.page_id` com `NOTION_DEFAULT_PARENT_ID` (obrigatório; ausente → `ValueError`), então `PATCH /v1/pages/{id}` com `{"archived": true}`. **`obsidian_tools.py`:** `ObsidianTools.delete_note(arguments: dict[str, Any]) -> str`: resolve o caminho dentro do cofre (mesma validação das outras ferramentas), só `.md`, move para `_lixeira/AAAA-MM-DD/<relativo>`, sufixo numérico se o nome já existir. Registre as duas no catálogo com descrição que diz "vai para a lixeira / é reversível".
- [x] **Step 4:** testes verdes.
- [x] **Step 5:** commit `feat: arquivar página no Notion e apagar nota para a lixeira do Obsidian`.

### Task 3: Ferramentas do PC: desligar, cancelar, abrir o Maestri (F3, lado PC)

**Files:**
- Create: `central_ia/pc_tools.py`, `tests/test_pc_tools.py`
- Modify: `central_ia/mcp_http_server.py` (registrar como as outras ferramentas)

**Interfaces:**
- Produces: `PcTools(run: Runner = subprocess.run, is_maestri_running: Callable[[], bool] = ..., clock=..., ...)` com `.tools()` expondo `pc_desligar`, `pc_cancelar_desligamento`, `maestri_abrir` (todas sem parâmetros; o que o modelo mandar é ignorado). Comandos fixos: `shutdown /s /t 60 /c "Desligar pedido pelo Chargar"`, `shutdown /a`, `schtasks /run /tn "Central IA - Maestri"`. Retornos são texto curto em português.

- [x] **Step 1: testes que falham** (runner falso): `test_desligar_roda_comando_fixo`, `test_desligar_ignora_argumentos_do_modelo`, `test_cancelar_sem_desligamento_pendente_nao_levanta`, `test_maestri_ja_aberto_nao_roda_schtasks`, `test_maestri_rajada_respeita_intervalo`, `test_maestri_tarefa_inexistente_responde_sem_detalhes`.
- [x] **Step 2:** `pytest tests/test_pc_tools.py -q`; FAIL.
- [x] **Step 3:** implemente `PcTools` seguindo o estilo de `pc_wake.py` (runner injetável, sem shell, intervalo de 120 s no `maestri_abrir`). `is_maestri_running` procura o processo `Maestri.exe`.
- [x] **Step 4:** testes verdes; registre no `mcp_http_server.py` e rode `tests/test_mcp_http_server*.py`.
- [x] **Step 5:** commit `feat: ferramentas do PC para desligar e abrir o Maestri`.

### Task 4: Comandos do dono no Chargar (F3, lado e5)

**Files:**
- Modify: `central_ia/telegram_runtime.py` (padrão de `/contexto`/`/ligar`, linhas ~81-120 e ~211), o texto de `/start`
- Test: `tests/test_telegram_runtime.py`

**Interfaces:**
- Consumes: Task 1 (`_WRITE_NAME`) e Task 3 (nomes das ferramentas).
- Produces: `/desligar` (cria pedido pelo `write_gate` para `pc_desligar`; a mensagem de confirmação avisa que agentes em andamento no Maestri morrem; só roda após `CONFIRMO ESCRITA`), `/cancelar_desligar` (chama `pc_cancelar_desligamento`, sem confirmação), `/maestri` (chama `maestri_abrir`, sem confirmação). Só `owner_id`; sem passar pelo modelo.

- [x] **Step 1: testes que falham:** `test_desligar_pede_confirmacao_e_nao_roda_antes`, `test_desligar_roda_so_apos_confirmo`, `test_desligar_repetido_nao_gera_dois_pedidos`, `test_cancelar_desligar_chama_ferramenta`, `test_maestri_chama_ferramenta`, `test_comandos_so_para_o_dono`.
- [x] **Step 2:** `pytest tests/test_telegram_runtime.py -q`; FAIL.
- [x] **Step 3:** implemente reaproveitando o `write_gate` e o caminho literal de confirmação (`send_plain_message`); adicione os três comandos ao `/start`.
- [x] **Step 4:** suíte inteira verde (fora as 13 conhecidas), `ruff`, `pre-commit`.
- [x] **Step 5:** commit `feat: /desligar, /cancelar_desligar e /maestri no Chargar`.

### Task 5: Maestri no logon com os três agentes (F4) e documentação

**Files:**
- Create: `scripts/registrar-tarefa-maestri.ps1`, `HANDOFF-pc-comandos.md`
- Modify: `AGENTS.md` (frente Chargar), `INDICE.md`

- [x] **Step 1: pesquisa (sem alterar nada):** abrir o Maestri restaura sozinho o workspace e os terminais? Registre a resposta no handoff. Se sim, nenhuma partitura; se não, descreva o mínimo (`maestri partitura insert`) e avise a Regente.
- [x] **Step 2:** `registrar-tarefa-maestri.ps1`: tarefa "Central IA - Maestri", gatilho logon + 45 s, nível **limitado** (não elevado), executa `C:\Program Files\Maestri\Maestri.exe`, executável também sob demanda por `schtasks /run`. O operador roda o script (o classificador bloqueia o registro); não rode.
- [x] **Step 3:** `HANDOFF-pc-comandos.md` com o que foi feito, os três comandos para o operador colar (reiniciar o MCP do PC como administrador, `reimplantar-e5.sh`, registrar a tarefa) e o roteiro do teste ao vivo do spec; `AGENTS.md` e `INDICE.md` apontam para ele.
- [x] **Step 4:** `pre-commit run --all-files`; commit `docs: handoff dos comandos do PC e do Maestri no logon`.
