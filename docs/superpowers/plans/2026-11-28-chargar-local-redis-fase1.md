# Chargar Local no PC + Redis (Fase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Executar o fluxo de voz do Jarvis (`palmas/receptor.py`) 100% local no PC (`127.0.0.1`) com `llama-server`, `MCP casa` e cache Redis com invalidação em escrita, sem alterar o bot do Telegram na e5.

**Architecture:** Um servidor HTTP local (`central_ia/chargar_local.py`) reutiliza `ChatClient`, `Conversation`, `code_mode` e `voz_http.py` para atender `POST /voz` em `127.0.0.1:8086`, falando direto com `llama-server (:8080)` e `MCP casa (:8700)`. Um módulo fino de cache (`central_ia/tool_cache.py`) envolve leituras de ferramentas no Redis (`127.0.0.1:6379`) com TTL curto e invalidação automática ao chamar ferramentas de escrita.

**Tech Stack:** Python 3.11+, stdlib `http.server` / `redis` (ou cliente RESP mínimo stdlib para zero dependência pesada), Docker Compose para Redis local, `pytest`, `ruff`.

**Spec:** [2026-11-28-chargar-local-redis-memoria-design.md](../../specs/2026-11-28-chargar-local-redis-memoria-design.md)

## Global Constraints

- Python 3.11+ com type hints e docstrings em todo módulo, classe e função pública; `logging` em vez de `print`.
- Bind local restrito a `127.0.0.1` (nunca `0.0.0.0` aberto).
- Escritas sensíveis (`CONFIRMO ESCRITA`, `/desligar`, GRU) continuam bloqueadas no `/voz` (`_FORBIDDEN_VOICE_RE` em `central_ia/voz_http.py`).
- Dados pessoais (CPF, CNPJ, nomes) e segredos fora de logs, testes e cache compartilhado.
- Não tocar no consumidor do Telegram da e5 (risco de erro `409`).
- Verificar com `pytest -p no:cacheprovider`, `ruff check --no-cache` e `gitleaks-wsl.ps1`.

## Review Focus

- **Redis fora do ar:** se `127.0.0.1:6379` estiver indisponível ou der timeout, `ToolCache` deve fazer *graceful degradation* (ignorar cache e chamar a ferramenta normalmente, nunca quebrar o turno de voz).
- **Invalidação em escrita:** chamar `obsidian_atualizar`, `notion_atualizar`, `arquivo_atualizar` ou `tuya_controlar` deve invalidar as chaves de leitura do respectivo domínio no Redis para não devolver dado obsoleto no turno seguinte.
- **Vazamento de dado sensível em cache:** ferramentas marcadas como privadas ou resultados com erro não devem ser cacheados; TTL curto (padrão `120 s`).
- **Token inválido/ausente no `/voz`:** `chargar_local` deve exigir Bearer token (`>= 32` chars) via `create_voice_server`, rejeitando `401` antes de tocar no modelo.
- **Concorrência de turnos:** usar `threading.Lock` serializando turnos no `Conversation` para não corromper o histórico em memória se chegarem duas requisições simultâneas.

---

### Task 1: Infraestrutura Redis Local (`deploy/redis/docker-compose.yml`)

**Files:**
- Create: `deploy/redis/docker-compose.yml`
- Modify: `deploy/context.md`

**Interfaces:**
- Produces: serviço Redis escutando exclusivamente em `127.0.0.1:6379`.

- [ ] **Step 1: Criar `deploy/redis/docker-compose.yml`**

```yaml
services:
  redis:
    image: redis:7-alpine
    container_name: central-ia-redis
    restart: unless-stopped
    ports:
      - "127.0.0.1:6379:6379"
    command: ["redis-server", "--save", "", "--appendonly", "no", "--maxmemory", "128mb", "--maxmemory-policy", "allkeys-lru"]
```

- [ ] **Step 2: Validar sintaxe do Compose e subir o container**

Run: `docker compose -f deploy/redis/docker-compose.yml config`
Expected: YAML válido sem erros.

- [ ] **Step 3: Atualizar `deploy/context.md` registrando `redis/`**

---

### Task 2: Cache de Ferramentas com Invalidação (`central_ia/tool_cache.py`)

**Files:**
- Create: `central_ia/tool_cache.py`
- Test: `tests/test_tool_cache.py`

**Interfaces:**
- Consumes: backend Redis opcional (`redis.Redis` ou cliente RESP TCP mínimo com timeout `0.3s`).
- Produces: `ToolCache(backend, ttl_seconds: int = 120)` com método `call(name: str, args: dict[str, Any], fn: Callable[[str, dict[str, Any]], str]) -> str`.

- [ ] **Step 1: Escrever testes falhando em `tests/test_tool_cache.py`**

Cobrir:
1. Hit em leitura (`obsidian_buscar`, `notion_buscar`, `tuya_listar`, `planilha_ler`) não chama `fn` na 2ª vez.
2. Invalidação em escrita (`obsidian_atualizar` invalida cache de `obsidian_*`; `tuya_controlar` invalida `tuya_*`).
3. Degradação graciosa: se backend levantar `OSError`/`TimeoutError`, chama `fn` normalmente sem propagar erro.
4. Resultados com prefixo `"Erro:"` não são cacheados.

- [ ] **Step 2: Rodar `pytest` para confirmar falha**

Run: `python -m pytest -p no:cacheprovider tests/test_tool_cache.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'central_ia.tool_cache'`).

- [ ] **Step 3: Implementar `central_ia/tool_cache.py`**

Usar cliente RESP mínimo sobre `socket.create_connection(("127.0.0.1", 6379), timeout=0.3)` (ou injeção de backend nos testes) para não exigir dependência externa nova no projeto, respeitando `AGENTS.md`. Mapear domínios (`obsidian_`, `notion_`, `tuya_`, `pc_`, `planilha_`) para invalidar apenas o prefixo correspondente em escrita.

- [ ] **Step 4: Rodar `pytest` e `ruff`**

Run: `python -m pytest -p no:cacheprovider tests/test_tool_cache.py -v; ruff check --no-cache central_ia/tool_cache.py tests/test_tool_cache.py`
Expected: PASS e zero violações Ruff.

---

### Task 3: Servidor Local do Chargar para o Jarvis (`central_ia/chargar_local.py`)

**Files:**
- Create: `central_ia/chargar_local.py`
- Test: `tests/test_chargar_local.py`

**Interfaces:**
- Consumes: `central_ia.agent_chat.ChatClient`, `ChatConfig`, `Conversation`, `central_ia.voz_http.create_voice_server`, `central_ia.tool_cache.ToolCache`.
- Produces: CLI `python -m central_ia.chargar_local` escutando em `127.0.0.1:8086` (`POST /voz`).

- [ ] **Step 1: Escrever testes falhando em `tests/test_chargar_local.py`**

Cobrir:
1. `POST /voz` autorizado encaminha ao `Conversation` com lock de concorrência e retorna `{"ok": True, "reply": ...}`.
2. `POST /voz` sem token retorna `401`; comando proibido (`CONFIRMO ESCRITA`) é recusado por `voz_http`.
3. Falha no Redis não impede resposta do turno de voz.

- [ ] **Step 2: Rodar `pytest` para confirmar falha**

Run: `python -m pytest -p no:cacheprovider tests/test_chargar_local.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implementar `central_ia/chargar_local.py`**

Configurar `ChatConfig` apontando por padrão para `http://127.0.0.1:8080`, modelo `qwen3.5-9b-abliterated` (configurável por env `CHARGAR_LOCAL_MODEL`), token em `.env/voz-token.txt`, e bind estrito em `127.0.0.1:8086`.

- [ ] **Step 4: Rodar testes, `ruff` e atualizar `central_ia/context.md` e `tests/context.md`**

Run: `python -m pytest -p no:cacheprovider tests/test_chargar_local.py tests/test_tool_cache.py -v; ruff check --no-cache central_ia/chargar_local.py central_ia/tool_cache.py tests/test_chargar_local.py tests/test_tool_cache.py`
Expected: PASS.

---

### Task 4: Apontar `palmas/receptor.py` (Jarvis) para `127.0.0.1:8086` + Script de Startup

**Files:**
- Create: `scripts/iniciar-chargar-local.ps1`
- Modify: `scripts/context.md`
- Note: ajuste no repo `C:\dev\jarvis` (`palmas/receptor.py`) para aceitar `CHARGAR_VOZ_URL=http://127.0.0.1:8086/voz` com fallback para a e5.

- [ ] **Step 1: Criar `scripts/iniciar-chargar-local.ps1` e validar com `python -m central_ia.chargar_local --help`**
- [ ] **Step 2: Testar ponta a ponta `POST http://127.0.0.1:8086/voz` com Redis ligado e `llama-server` ativo**
- [ ] **Step 3: Rodar `scripts/gitleaks-wsl.ps1` antes de commitar**
