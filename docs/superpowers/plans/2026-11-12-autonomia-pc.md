# Autonomia do Chargar no PC: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O Chargar busca, lê, abre, copia, move, renomeia e manda à Lixeira arquivos do PC, e conversa com sessões do Claude Code e do Codex, sempre com cartão para o que altera algo.

**Architecture:** Dois módulos novos no MCP `casa` do PC (`arquivos_tools.py`, `agente_sessoes.py`), registrados em `mcp_http_server._optional_modules` quando `sys.platform == "win32"`. Escrita é reconhecida pelo nome no `write_gate` (cartão). Abrir janela vai por fila + tarefa agendada Interactive (`pc_abrir_fila.py`), porque o MCP roda em S4U, sem área de trabalho. Sessões de agente rodam em segundo plano (o MCP corta chamadas em 45 s): `agente_enviar` devolve um id, `agente_resultado` lê a resposta.

**Tech Stack:** Python 3.11 stdlib (ctypes `SHFileOperationW`, `subprocess`, `threading`), `es.exe` (Everything) ou `rg --files` para busca, CLIs `claude` e `codex`.

**Spec:** `docs/specs/2026-11-12-autonomia-pc-design.md` (aprovada pelo dono em 12/11/2026).

## Global Constraints

- Lista de bloqueio em código; vale para leitura e escrita, por caminho resolvido (`Path.resolve()`).
- Copiar/mover/renomear nunca sobrescrevem; apagar só manda à Lixeira (`FOF_ALLOWUNDO`).
- `pc_abrir` recusa executáveis e scripts (`.exe .bat .cmd .ps1 .vbs .js .msi .lnk .scr .com .reg .hta`); URL só `https://`.
- Nomes de ferramenta de escrita precisam casar com `write_gate._WRITE_NAME` ou estar no conjunto exato de escrita.
- Ferramenta nova entra em `_TOOL_GROUPS` e `_GROUP_KEYWORDS` de `code_mode.py`, com teste de frase.
- `agy` responde "indisponível" até provar flags equivalentes (spec).
- Agente: pasta não pode ser raiz de disco, perfil do usuário, `C:/dev` nem bloqueada.
- Sem `shell=True`; argv fixo; ambiente reduzido (`bridge_runners._clean_env`).

## Review Focus

1. Junction/link dentro de pasta permitida apontando para pasta bloqueada: deve recusar (teste com `resolve` simulado).
2. `..` e caminhos relativos no argumento: recusa, só absoluto.
3. Destino de cópia já existente: recusa sem tocar em nada.
4. Busca sem `es.exe` nem `rg`: devolve aviso, não trava (prazo de 30 s).
5. `agente_resultado` de id desconhecido ou sessão ainda rodando: resposta clara, sem exceção.

---

### Task 1: caminhos e leitura (`arquivos_tools.py`)

**Files:** Create `central_ia/arquivos_tools.py`; Test `tests/test_arquivos_tools.py`

**Interfaces — Produces:**
- `checar_caminho(texto: str) -> Path` (levanta `ValueError` se relativo, bloqueado ou inexistente quando exigido)
- `class ArquivosTools(run=subprocess.run, which=shutil.which)`, `.tools() -> dict[str, Tool]` com `arquivos_buscar`, `arquivos_listar`, `arquivos_ler`

- [ ] Testes: bloqueio de `C:/Windows/x`, `~/.ssh/id`, `C:/dev/central-ia/.env/a`, `*.key`; recusa relativo e `..`; listar devolve nome/tamanho/data; ler recusa >200 KB e binário; buscar usa `es.exe` se houver, senão `rg --files --glob`, e filtra bloqueados do resultado.
- [ ] Implementar; rodar `pytest tests/test_arquivos_tools.py`.

### Task 2: escrita e abrir

**Files:** Modify `central_ia/arquivos_tools.py`; Create `central_ia/pc_abrir_fila.py`, `scripts/registrar-tarefa-abrir.ps1`; Test `tests/test_arquivos_tools.py`, `tests/test_pc_abrir_fila.py`

- `arquivos_copiar(origem, destino)`, `arquivos_mover(origem, destino)`, `arquivos_renomear(caminho, novo_nome)`, `arquivos_apagar(caminho)` (Lixeira), `pc_abrir(alvo)`.
- `pc_abrir` grava JSON em `%LOCALAPPDATA%/central-ia/abrir/` e roda `schtasks /run /tn "Central IA - Abrir"`; `pc_abrir_fila.main()` revalida e chama `os.startfile`.
- [ ] Testes: destino existente recusa; pasta dentro de si mesma recusa; renomear recusa `/` no nome; lixeira chama `SHFileOperationW` com `FO_DELETE|FOF_ALLOWUNDO` (injetado); abrir recusa `.exe` e `http://`.

### Task 3: sessões de agente (`agente_sessoes.py`)

**Files:** Create `central_ia/agente_sessoes.py`; Test `tests/test_agente_sessoes.py`

- `agente_enviar(agente, mensagem, pasta?, nivel=2, sessao?)` → `"Sessão <id> iniciada..."`; `agente_resultado(sessao?)` → estado ou resposta; `agente_listar()`.
- Claude: `claude -p --output-format json --permission-mode {plan|acceptEdits} [--allowedTools ...nível 3] [--resume <sid>]`, cwd = pasta, mensagem por stdin, teto diário de `bridge_runners`.
- Codex: `codex exec --json --skip-git-repo-check -s {read-only|workspace-write} -C <pasta> -o <arquivo> -` e `codex exec resume <id> ... -`.
- [ ] Testes com runner falso: argv por nível, retomada usa o `session_id` anterior, pasta proibida recusa, agy indisponível, resultado truncado a 3500 por bloco.

### Task 4: cartão, roteamento e registro

**Files:** Modify `central_ia/write_gate.py`, `central_ia/code_mode.py`, `central_ia/mcp_http_server.py`; Tests nos arquivos existentes.

- `_WRITE_NAME` ganha `copiar|mover|renomear`; `pc_abrir` vira escrita por conjunto exato; rótulos em `_TOOL_LABELS`.
- `_GROUP_KEYWORDS["casa"]` ganha arquivos, pastas, onedrive, disco, abrir, youtube, navegador, terminal, claude, codex, agente.
- [ ] Testes: `is_write_tool` dos novos nomes; frase "procure a versão v5 final em projects/renders e coloque no OneDrive" seleciona `casa`.

### Task 5: regras, docs, implantação

- `AGENTS.md`: exceção de 12/11 (sessões de agente com escrita; arquivos no disco inteiro).
- Handoff `docs/handoffs/HANDOFF-autonomia-pc.md`; `HANDOFF-estado-atual.md`.
- Deploy e5 (`write_gate.py`, `code_mode.py`); PC pega o código no próximo boot (MCP `casa`); registrar a tarefa "Central IA - Abrir".
