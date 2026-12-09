# Chargar completo no PC — Plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `POST /voz` em `127.0.0.1:8086` executa ações do PC com cartão na HUD, usando o pipeline do Chargar e o modelo local.

**Architecture:** Um processo `chargar_pc` monta `telegram_runtime.build_poller` com `window=AvatarHub()` e sem polling do Telegram, apontando para o `llama-server` local e para o MCP `casa` pela Tailscale. A HUD (Jarvis) conecta no canal local e cai para a e5.

**Tech Stack:** Python 3.11, `central_ia` existente, `llama-server` local, Redis, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-chargar-completo-no-pc-design.md`

## Global Constraints

- Nenhuma escrita sem cartão aprovado; o token do `casa` só por `token_file`, nunca lido nem logado.
- Um consumidor por token de bot do Telegram; o PC não faz polling.
- Sem dependência nova. Merge na `main` só do operador; sem push; deploy na e5 é do operador.
- Antes de terminar: testes, `ruff check`, `pre-commit run --all-files`, `scripts/gitleaks-wsl.ps1`.

## Review Focus

- Modelo local afirma ação sem ferramenta: a trava `_ACTION_CLAIMS` corrige e a ação não é dada como feita.
- Token do `casa` ausente ou URL errada: o `chargar_pc` recusa subir em vez de rodar sem ferramentas.
- Escrita pedida pela voz local: cartão na HUD; sem HUD aberta, nada é gravado.
- `AVATAR_DECISION_PEER` diferente de `127.0.0.1`: decisão recusada.
- Llama-server fora do ar: o receptor cai para a e5.

## Estrutura de arquivos

- `central_ia/chargar_pc.py` (novo): entrada do pipeline no PC.
- `tests/test_chargar_pc.py` (novo).
- `scripts/iniciar-chargar-pc.ps1` (novo): sobe Redis e o processo, substitui `iniciar-chargar-local.ps1`.
- `C:\dev\jarvis\palmas\receptor.py`, `palmas/aprovacao.py` (jarvis): caminho local e canal local do cartão.
- `docs/handoffs/HANDOFF-chargar-local.md`, `docs/seguranca-excecoes.md`, `HANDOFF-estado-atual.md`.

---

### Task 1: Spike do pipeline no PC

**Files:**
- Create: `scripts/spike_chargar_pc.py`
- Modify: `docs/superpowers/specs/2026-12-01-chargar-completo-no-pc-design.md` (números)

- [ ] **Step 1:** Rode `telegram_runtime.build_poller(environ, window=AvatarHub())` no PC com `.env` de teste (bot `telegram-teste.txt`, `OMNIROUTE_URL` do `llama-server` local, `mcp-servers.json` com o `casa` em `http://<IP-PC>:8700` e `token_file` para `~/.oci/keys/mcp_casa.key`), sem chamar `run_forever`, e imprima só o resultado de `POST /voz`.
- [ ] **Step 2:** Meça "abra o Google" (confira a tela), um texto trivial e uma escrita com cartão, 5 rodadas cada; compare com a e5 (2,48 s trivial, 10,9 s ação).
- [ ] **Step 3:** Registre no spec: tempos, se a ferramenta foi chamada, se o cartão chegou. Decisão: modelo local errar a escolha de ferramenta em mais de 1 de 5 → volte ao dono.
- [ ] **Step 4:** Commit `docs: spike do pipeline completo no PC`.

### Task 2: Entrada `chargar_pc`

**Files:**
- Create: `central_ia/chargar_pc.py`, `scripts/iniciar-chargar-pc.ps1`
- Test: `tests/test_chargar_pc.py`

**Interfaces:**
- Produces: `config_chargar_pc(values: Mapping[str, str]) -> ChargarPcConfig` (levanta `ValueError` se faltar `casa` ou o `token_file` não existir); `main(argv: list[str] | None = None) -> int`.

- [ ] **Step 1:** Testes `test_recusa_sem_token_do_casa` (`ValueError`), `test_recusa_decision_peer_fora_do_loopback`, `test_nao_faz_polling_do_telegram` (o `run_forever` do poller não é chamado), `test_voz_so_em_127_0_0_1`.
- [ ] **Step 2:** `py -3.11 -m pytest tests/test_chargar_pc.py -v`; Expected: FAIL.
- [ ] **Step 3:** Implemente `config_chargar_pc` e `main`: carrega `.env`, monta `build_poller(window=hub)`, sobe `/voz` e a janela em `127.0.0.1`, mantém o processo vivo sem polling.
- [ ] **Step 4:** Rode os testes e a prova real (Task 1 repetida pelo processo final); Expected: PASS e tela conferida.
- [ ] **Step 5:** Commit `feat: chargar_pc roda o pipeline do Chargar no PC com o modelo local`.

### Task 3: HUD e receptor usam o caminho local

**Files:**
- Modify: `C:\dev\jarvis\palmas\receptor.py` (`perguntar_chargar`), `C:\dev\jarvis\palmas\aprovacao.py` (`ler_config_janela`: tenta `127.0.0.1:8765` antes da e5)
- Test: `C:\dev\jarvis\palmas\test_receptor.py`, `palmas/test_aprovacao.py`

**Interfaces:**
- Consumes: `/voz` e janela locais da Task 2.
- Produces: `url_local() -> str`; `perguntar_chargar(texto: str) -> dict[str, object]` mantém assinatura.

- [ ] **Step 1:** Testes `test_perguntar_usa_local_quando_responde`, `test_perguntar_cai_para_e5_quando_local_falha`, `test_config_janela_prefere_local_quando_no_ar`.
- [ ] **Step 2:** Rode os testes; Expected: FAIL.
- [ ] **Step 3:** Implemente a ordem local → e5 com timeout curto e o canal local de cartões.
- [ ] **Step 4:** Rode os testes e a prova real: "abra o Google" e uma escrita com cartão, pelo Jarvis, com o `chargar_pc` no ar e depois parado (reserva na e5).
- [ ] **Step 5:** Commit em cada repositório.

### Task 4: Encerramento

**Files:**
- Modify: `docs/handoffs/HANDOFF-chargar-local.md`, `docs/seguranca-excecoes.md`, `HANDOFF-estado-atual.md`, `docs/handoffs/context.md`

- [ ] **Step 1:** Registre a exceção (pipeline completo no PC, token do `casa` por `token_file`, sem polling), os números e o que não foi provado.
- [ ] **Step 2:** Rode `ruff check`, `pre-commit run --all-files`, `scripts/gitleaks-wsl.ps1`; Expected: limpos (rc 0).
- [ ] **Step 3:** Commit `docs: handoff do Chargar completo no PC`.
