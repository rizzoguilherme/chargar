# Chargar: cursor próprio, ação fluida e aprovação sem Telegram — Plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O dono usa o PC vendo um cursor azul do Chargar agir na tela real, o pedido falado chega mais rápido, e a aprovação de ação perigosa se decide num cartão no topo, sem Telegram.

**Architecture:** O `receptor.py` do Jarvis (loopback `127.0.0.1:8790`) ganha rotas para o aviso de controle e o cartão, um vigia de mouse de baixo nível que separa clique físico de clique injetado, e a ordem local → e5 para o pedido falado. O cursor é o do `cua-driver`, só configurado. Cada parte depende do resultado da Tarefa 1.

**Tech Stack:** Python 3.11 stdlib (`ctypes`, `http.server`), `cua-driver.exe` 0.52.9, HTML/JS da HUD (`vivo/`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-chargar-hud-tela-cursor-design.md`

## Global Constraints

- Duas árvores: `central_ia`/`scripts`/`docs` neste repositório; `palmas/` e `vivo/` em `C:\dev\jarvis` (repositório à parte, commit lá).
- Decisões só em `127.0.0.1`; o vigia de mouse guarda só flag injetado e posição do clique, em memória, nunca teclas.
- Sem dependência nova. Sem segredo em log. Merge na `main` só do operador; sem push.
- Aprovação por voz proibida. Cartão perigoso continua pedindo aprovação do dono (`write_gate`).
- Antes de terminar: testes, `ruff check`, `pre-commit run --all-files`; gitleaks por `scripts/gitleaks-wsl.ps1`, commit com `SKIP=gitleaks`.
- Binário do driver: `%LOCALAPPDATA%\Programs\OpenBot\resources\cua-driver\win32\x64\cua-driver.exe`; protocolo do pipe: uma linha JSON `{"method":"call","name":...,"args":...}`.

## Review Focus

- HUD fechada durante uma tarefa do `pc_agente`: o aviso falha em silêncio e a tarefa segue.
- Dois cartões seguidos: o segundo não herda a decisão do primeiro.
- Clique injetado (`SendInput` do driver) no botão Aprovar: recusado, cartão continua pendente.
- Clique físico fora do botão ou depois dos 800 ms: recusado.
- Cartão sem ninguém para ver (HUD e cartão fechados): cai para o Telegram e não aprova sozinho.

## Estrutura de arquivos

- `scripts/spike_cua_hud.py`, `scripts/spike_gancho_mouse.py` (central-ia): verificações e medição.
- `palmas/receptor.py` (jarvis): ordem local → e5; rotas `POST /agente`, `POST /cartao`, `POST /decidir`; eventos SSE `agente` e `cartao`.
- `palmas/aprovacao.py` (jarvis, novo): `Cartoes` e `VigiaMouse`.
- `vivo/assets/aviso.js`, `vivo/cartao.html`, `vivo/index.html` (jarvis): aviso de controle e cartão.
- `central_ia/openbot_tools.py`, `central_ia/write_gate.py` (central-ia): aviso antes do `pc_agente`; canal HUD do cartão.
- `scripts/configurar-cursor-agente.ps1` (central-ia): tema e movimento do cursor.
- `docs/seguranca-excecoes.md`, `docs/handoffs/HANDOFF-chargar-hud.md`, `HANDOFF-estado-atual.md`.

---

### Task 1: Verificações e medição (decide o resto)

**Files:**
- Create: `scripts/spike_gancho_mouse.py`
- Modify: `scripts/spike_cua_hud.py`, `docs/superpowers/specs/2026-12-01-chargar-hud-tela-cursor-design.md` (tabela)

**Interfaces:**
- Produces: resultado das três verificações (a), (b), (c) no spec.

- [ ] **Step 1:** (c) `spike_gancho_mouse.py`: instale `WH_MOUSE_LL` por `ctypes` numa thread com laço de mensagens e imprima `flags & 0x01` (`LLMHF_INJECTED`) e a posição de cada clique por 20 s. Rode-o enquanto (1) você clica com o mouse físico e (2) o driver faz um `click` com `delivery_mode:"foreground"` na página de teste. Expected: físico → `injetado=False`; driver → `injetado=True`. Se o driver sair `False`, registre no spec e pare (Parte 5 sai do plano).
- [ ] **Step 2:** (a) mande ao agente `ChargarPC` uma tarefa inofensiva pelo `openbot-cli` (abrir a página `teste.html` local e clicar em "Clicar") e observe, com o dono olhando, se o cursor azul aparece. Registre sim/não e o tema.
- [ ] **Step 3:** (b) suba o `chargar_local` como o `HANDOFF-chargar-local.md` manda e rode `spike_cua_hud.py voz <url local> <token> 5`; compare com a mediana da e5 (2,48 s). Registre as duas.
- [ ] **Step 4:** Decisão no spec: ganho local menor que 0,5 s → pule a Tarefa 2; cursor já aparece → a Tarefa 3 vira só ajuste de tema.
- [ ] **Step 5:** Commit `docs: verificacoes do gancho de mouse, cursor do OpenBot e latencia local`.

### Task 2: Caminho rápido local (só se a Tarefa 1 mostrar ganho)

**Files:**
- Modify: `C:\dev\jarvis\palmas\receptor.py` (`perguntar_chargar`)
- Test: `C:\dev\jarvis\palmas\test_receptor.py`

**Interfaces:**
- Produces: `url_local() -> str` (`http://127.0.0.1:8086/voz`, ou `CHARGAR_LOCAL_URL`); `perguntar_chargar(texto: str) -> dict[str, object]` mantém assinatura e retorno.

- [ ] **Step 1:** Testes `test_perguntar_usa_local_quando_responde` (urlopen falso: local devolve `{"ok": true, "reply": "oi"}`; só uma URL chamada, a local) e `test_perguntar_cai_para_e5_quando_local_falha` (local levanta `URLError`; segunda chamada na URL da e5).
- [ ] **Step 2:** `py -3.11 -m pytest palmas/test_receptor.py -k perguntar -v`; Expected: FAIL.
- [ ] **Step 3:** Implemente `url_local` e a ordem: local com timeout de 3 s, depois o caminho atual da e5; o token do `chargar_local` vem de `.env/`, nunca em log.
- [ ] **Step 4:** Rode os testes; Expected: PASS.
- [ ] **Step 5:** Commit no Jarvis `feat(receptor): tenta o chargar_local antes da e5`.

### Task 3: Cursor do agente configurado

**Files:**
- Create: `scripts/configurar-cursor-agente.ps1`
- Modify: `docs/openbot-instrucoes-chargarpc.md` (se a Tarefa 1(a) pedir)

**Interfaces:**
- Consumes: resultado 1(a).

- [ ] **Step 1:** Script que aplica tema e movimento persistentes (`cua-driver call set_config` ou `cursor motion --style ... --glide-ms ...`, conforme o spike) e imprime o estado por `get_agent_cursor_state`.
- [ ] **Step 2:** Rode o script e repita a tarefa inofensiva da Tarefa 1(a). Verificação: o dono confirma, olhando a tela, que o cursor azul se move até o botão antes do clique e que o cursor dele não se mexe.
- [ ] **Step 3:** Commit `feat: cursor do agente configurado para as tarefas do Chargar`.

### Task 4: Aviso de controle

**Files:**
- Modify: `central_ia/openbot_tools.py` (`pc_agente`), `C:\dev\jarvis\palmas\receptor.py` (rota `POST /agente`, SSE `agente:inicio|fim`), `C:\dev\jarvis\vivo\index.html`
- Create: `C:\dev\jarvis\vivo\assets\aviso.js`
- Test: `tests/test_openbot_tools.py`, `C:\dev\jarvis\palmas\test_receptor.py`

**Interfaces:**
- Produces: `avisar_hud(estado: Literal["inicio", "fim"]) -> None` em `openbot_tools.py` (POST loopback com timeout de 0,5 s; nunca levanta); rota `POST /agente` aceita `{"estado": "inicio"|"fim"}` só de loopback.

- [ ] **Step 1:** Testes: `test_avisar_hud_nao_levanta_com_hud_fechada` (conexão recusada → retorna `None`), `test_pc_agente_avisa_inicio_e_fim` (HUD falsa recebe os dois estados na ordem), `test_agente_recusa_nao_loopback` e `test_agente_recusa_estado_invalido` (400) no receptor.
- [ ] **Step 2:** Rode os testes; Expected: FAIL.
- [ ] **Step 3:** Implemente `avisar_hud` e a rota; o `aviso.js` mostra "CHARGAR NO CONTROLE: solte mouse e teclado" enquanto o estado for `inicio`, com expiração de 60 s sem `fim`.
- [ ] **Step 4:** Rode os testes; Expected: PASS. Reinicie o MCP do PC (porta 8700, rito do `AGENTS.md`) e prove com uma tarefa real.
- [ ] **Step 5:** Commit em cada repositório.

### Task 5: Cartão de aprovação (só se a Tarefa 1(c) passar)

**Files:**
- Create: `C:\dev\jarvis\palmas\aprovacao.py`, `C:\dev\jarvis\vivo\cartao.html`
- Modify: `C:\dev\jarvis\palmas\receptor.py` (rotas `POST /cartao`, `POST /decidir`, SSE `cartao`, `abrir_cartao()`), `central_ia/write_gate.py` (canal HUD com reserva no Telegram), `docs/seguranca-excecoes.md`
- Test: `C:\dev\jarvis\palmas\test_aprovacao.py`, `tests/test_write_gate.py`

**Interfaces:**
- Produces: `class VigiaMouse` com `ultimo_clique() -> tuple[int, int, bool, float] | None` (x, y, injetado, instante monotônico); `class Cartoes` com `abrir(id: str, texto: str, botao: tuple[int, int, int, int]) -> None` e `decidir(id: str, aprovar: bool, clique: tuple[int, int, bool, float] | None) -> bool` (False se não há clique, se é injetado, se está fora do botão, se passou de 800 ms ou se o id não está pendente).

- [ ] **Step 1:** Testes: `test_decidir_recusa_clique_injetado`, `test_decidir_recusa_clique_fora_do_botao`, `test_decidir_recusa_clique_velho`, `test_decidir_aceita_clique_fisico_no_botao`, `test_segundo_cartao_nao_herda_decisao`, `test_id_desconhecido_recusado`; no `write_gate`: `test_cartao_vai_ao_telegram_sem_hud` (nenhuma aprovação automática).
- [ ] **Step 2:** Rode os testes; Expected: FAIL.
- [ ] **Step 3:** Implemente `Cartoes` e `VigiaMouse` (`WH_MOUSE_LL` em thread própria, como a Tarefa 1(c) provou); `abrir_cartao()` abre a janela pequena do Chrome (`--app`) e a põe no topo com `SetWindowPos(HWND_TOPMOST)` achada pelo título; `POST /decidir` só loopback.
- [ ] **Step 4:** Rode os testes e uma prova real: o agente tenta aprovar com `cua-driver call click ... delivery_mode:foreground` no botão; Expected: cartão segue pendente. Depois clique com o mouse físico; Expected: decidido. O PID do cartão entra como alvo proibido nas instruções do `ChargarPC`.
- [ ] **Step 5:** Registre a exceção em `docs/seguranca-excecoes.md` (cartão no topo, vigia de mouse, Telegram como reserva); commit em cada repositório.

### Task 6: Encerramento

**Files:**
- Create: `docs/handoffs/HANDOFF-chargar-hud.md`
- Modify: `HANDOFF-estado-atual.md`, `docs/handoffs/README.md`, `docs/superpowers/context.md`, `docs/debitos.md` (item 45)

- [ ] **Step 1:** Handoff com números, o que passou e o que não foi provado; atualize os índices.
- [ ] **Step 2:** Rode `ruff check`, `pre-commit run --all-files`, `scripts/gitleaks-wsl.ps1`; Expected: limpos (rc 0).
- [ ] **Step 3:** Commit `docs: handoff do cursor, aviso e cartao de aprovacao`.
