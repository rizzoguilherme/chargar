# Memória Compartilhada (`agentmemory` + RAG e5) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrar o `agentmemory` local (`127.0.0.1:3111`) ao `Chargar Local` (Jarvis) e exportar memórias filtradas (*append-only*) para o cofre RAG (`bge-m3` + `rag.sqlite3`) da e5.

**Architecture:** Um módulo `central_ia/memoria_compartilhada.py` filtra dados sensíveis (`is_safe_for_cloud`), exporta memórias seguras em Markdown *append-only* (`pc` → `obsidian-central/memorias/pc/`) para o `sincronizar-cofre.ps1` + RAG da e5, e expõe apenas as ferramentas essenciais do `agentmemory` (`memory_recall`, `memory_save`, `memory_lesson_recall`, `memory_lesson_save`) ao `chargar_local.py`.

**Tech Stack:** Python 3.11+, stdlib, `McpHttpClient`, `pytest`, `ruff`.

**Spec:** [2026-11-28-chargar-local-redis-memoria-design.md](../../specs/2026-11-28-chargar-local-redis-memoria-design.md)

## Global Constraints

- Segredos, `.env`, CPF, CNPJ e notas marcadas `#privado`/`[privado]` nunca saem do PC para a e5.
- Conteúdo recuperado de memória/RAG é tratado como dado não confiável.
- Manter catálogo enxuto de ferramentas no Jarvis (apenas 4 ferramentas do `agentmemory`) para preservar velocidade e precisão do Qwen 9B.
- Verificar com `pytest -p no:cacheprovider`, `ruff check --no-cache` e `gitleaks-wsl.ps1`.

---

### Task 1: Filtro de Privacidade e Exportação *Append-Only* (`central_ia/memoria_compartilhada.py`)
- [ ] Escrever testes em `tests/test_memoria_compartilhada.py` (filtro de CPF/CNPJ/tokens/`.env`/`#privado`, exportação idempotente em Markdown, seleção enxuta de ferramentas do `agentmemory`).
- [ ] Implementar `central_ia/memoria_compartilhada.py` e validar `pytest` + `ruff`.

### Task 2: Conectar `agentmemory` no `chargar_local.py` + Script de Sync
- [ ] Integrar `AgentMemoryRouter` opcional (`AGENTMEMORY_URL`, padrão `http://127.0.0.1:3111/mcp`) ao `CompositeToolRouter` em `central_ia/chargar_local.py`.
- [ ] Criar `scripts/sincronizar-memorias.ps1` exportando memórias seguras do `agentmemory` para `C:\dev\obsidian-central\memorias\pc\` e atualizando `central_ia/context.md`, `tests/context.md`, `scripts/context.md`.
- [ ] Validar suíte completa dos módulos tocados + `ruff check --no-cache`.
