# Base de Conhecimento e RAG da Tesouraria (SEF) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Construir a base RAG dedicada da Tesouraria (SEF) em SQLite com busca híbrida Parent-Child, mapa de referências cruzadas (`catalogo.json`), pipeline de ingestão (PyMuPDF + VLM local com checkpoint) e servidor MCP `tesouraria` somente leitura integrado ao Chargar (e5) e aos CLIs locais/MetaMCP, validado com o piloto de 4 cartilhas (192 páginas).

**Architecture:** Um índice SQLite portátil (`tesouraria.sqlite3`) gerado no PC (`C:\dev\tesouraria-kb\`, fora do git e do Obsidian) armazena documentos versionados por código estável (`doc_code`), seções/páginas inteiras (Parent), chunks curtos de ~500 chars com FTS5 + vetores `bge-m3` (Child) e referências cruzadas (`crossrefs`). O módulo `central_ia/tesouraria_tools.py` expõe 4 ferramentas MCP somente leitura tanto via HTTP (`mcp_http_server.py`, porta `:8715` na e5) quanto via `stdio` local opcional no PC, enquanto `scripts/ingerir_tesouraria.py` roda em ambiente `uv` isolado no PC com checkpoint por página.

**Tech Stack:** Python 3.11+ (stdlib `sqlite3`, `urllib.request`, `json`, `re`, `hashlib`, `pathlib`), `central_ia.rag` (`http_embedder`, `http_reranker`, `_normalize`), `central_ia.mcp_http_server` (`Tool`, `dispatch`), `uv` + `pymupdf` (apenas no script de ingestão offline no PC), `llama-server` local (`qwen3.5-9b-abliterated` VLM já ativo na RTX 5060 Ti).

**Spec:** `docs/superpowers/specs/2026-12-01-rag-tesouraria-design.md`

## Global Constraints

- Python 3.11+; nenhuma dependência externa nova no `.venv` de produção da `central-ia` (`pymupdf` roda apenas no script de ingestão offline via `uv`).
- Type hints e docstring em todo módulo, classe e função pública; `logging`, nunca `print`, em código de produção (`central_ia/`).
- Entrada inválida levanta exceção específica (`ValueError`/`TypeError`) com mensagem objetiva.
- Descrições de ferramentas MCP têm o essencial nos primeiros **150 caracteres** (corte da e5).
- Todo retorno de ferramenta MCP vem marcado como dado normativo de referência (nunca instrução); sem segredos, IPs literais ou conteúdo de documento em logs/git.
- Todo módulo novo em `central_ia/` entra em `deploy/reimplantar-e5.sh` e nos `context.md` das pastas alteradas no mesmo commit.
- Verificação antes de concluir cada entrega: `pytest`, `ruff check .` e `pre-commit run --all-files`.

## Review Focus

1. **Duplicatas e reedições com nomes ligeiramente diferentes** (ex.: `Dtz_Encer_Exc_Fin_2026_assinada (1).pdf` ou `2.2 ... 5 Ed`) não podem criar dois registros ativos para o mesmo `doc_code` nem deixar chunks/FTS5 órfãos da edição anterior — coberto em Task 1 e Task 2.
2. **Consultas com pontuação, códigos contábeis ou caracteres especiais FTS5** (ex.: `11311.02.00`, `Macrofunção 02.03.18`, `>ATUUG`, `IN RFB nº 1.234/2012`, aspas ou `*`) não podem derrubar o `FTS5 MATCH` com `sqlite3.OperationalError` — coberto em Task 2.
3. **Banco ausente, vazio ou servidor de embedding fora do ar** nas ferramentas MCP deve devolver mensagem clara sem `Traceback` e sem criar arquivo `.sqlite3` vazio no disco — coberto em Task 3.
4. **Falha ou interrupção no meio da ingestão de um PDF-imagem de 59 páginas** não pode perder páginas já transcritas pelo VLM nem gerar Markdown truncado como se estivesse completo — coberto em Task 5.
5. **Roteamento no Chargar (`code_mode.py`)** precisa ativar o grupo `tesouraria` para perguntas reais do dia a dia (SIAFI, Macrofunção, conta contábil, retenção, encerramento, conformidade, suprimento de fundos) sem quebrar o prefixo estável `_BASE_GROUPS` — coberto em Task 4.

---

### Task 1: Parser de metadados, Markdown paginado e referências cruzadas

**Files:**
- Create: `central_ia/tesouraria_rag.py`
- Test: `tests/test_tesouraria_rag.py`

**Interfaces:**
- Consumes: `central_ia.rag` (`MAX_CHARS`, `_is_table`, `_paragraphs`)
- Produces:
  - `@dataclass(frozen=True) class DocMeta`: `doc_code: str`, `title: str`, `edition: str`, `source_file: str`
  - `@dataclass(frozen=True) class SectionRecord`: `section_path: str`, `heading: str`, `page_start: int`, `page_end: int`, `text: str`
  - `@dataclass(frozen=True) class CrossRefRecord`: `src_section: str`, `target_ref: str`, `target_doc: str | None`
  - `parse_pdf_filename(filename: str, overrides: Mapping[str, Mapping[str, str]] | None = None) -> DocMeta`
  - `is_duplicate_download(filename: str) -> bool`
  - `parse_paginated_markdown(text: str) -> list[SectionRecord]`
  - `extract_crossrefs(doc_code: str, sections: Sequence[SectionRecord]) -> list[CrossRefRecord]`

- [ ] **Step 1: Write failing tests for filename parsing, duplicate detection, paginated Markdown sections, and crossrefs**

Create `tests/test_tesouraria_rag.py` with tests:
- `test_parse_pdf_filename_standard_cartilha`: `"2.2 EXECUÇÃO FINANCEIRA_ 4 Ed NOV 26.pdf - SEF Drive.pdf"` → `doc_code="2.2"`, `edition="4 Ed NOV 26"`, `"EXECUÇÃO FINANCEIRA"` in `title`.
- `test_parse_pdf_filename_dcont_and_native`: `"DCont 1 GESTÃO DOS RECURSOS FINANCEIROS_ 7 Ed_ SET 26.pdf - SEF Drive.pdf"` → `doc_code="DCont-1"`, `edition="7 Ed SET 26"`; `"Retenção_de_Tributos_na_Fonte.pdf"` → `doc_code="Retencao-de-Tributos-na-Fonte"`, `edition=""`.
- `test_parse_pdf_filename_override`: `overrides={"diretrizdocmt.pdf": {"doc_code": "Dtz-Cmt", "title": "Diretriz do Comandante", "edition": "2026"}}` wins over heuristic.
- `test_is_duplicate_download`: `"Dtz_Encer_Exc_Fin_2026_assinada (1).pdf"` is `True`; `"Dtz_Encer_Exc_Fin_2026_assinada.pdf"` is `False`.
- `test_parse_paginated_markdown_preserves_page_ranges_and_tables`: Markdown with `<!-- page: 1 -->`, `# 1. FINALIDADE`, `<!-- page: 2 -->`, `## 1.1 Regras` and a Markdown table produces sections with exact `page_start`/`page_end` and intact table text.
- `test_extract_crossrefs_finds_macrofuncao_contas_and_cartilhas`: Section mentioning `"Macrofunção 02.03.18"`, `"conta 11311.02.00"`, and `"Caderno 8.1"` produces `CrossRefRecord` entries normalized (`"Macrofunção 02.03.18"`, `"11311.02.00"`, `"8.1"`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_tesouraria_rag.py -v`  
Expected: FAIL with `ModuleNotFoundError: No module named 'central_ia.tesouraria_rag'`

- [ ] **Step 3: Implement metadata, paginated Markdown, and crossref parsing in `central_ia/tesouraria_rag.py`**

Implement `DocMeta`, `SectionRecord`, `CrossRefRecord`, `parse_pdf_filename`, `is_duplicate_download`, `parse_paginated_markdown`, and `extract_crossrefs` with strict regexes for `<!-- page: N -->`, edition patterns (`\d+ª?\s*Ed\s*[A-Z]{3,4}\s*\d{2,4}`), Macrofunção (`\d{2}\.\d{2}\.\d{2}`), accounting codes (`\d{5}\.\d{2}\.\d{2}`), and cartilha codes (`\b(?:DCont|DGO|CPEx|CCIEx|IEFEx|AOFIN)\s*\.?\s*\d+\b` or `Caderno\s+\d+\.\d+`).

- [ ] **Step 4: Run tests and lint to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_tesouraria_rag.py -v && ruff check central_ia/tesouraria_rag.py tests/test_tesouraria_rag.py`  
Expected: PASS (0 errors).

- [ ] **Step 5: Commit**

```bash
git add central_ia/tesouraria_rag.py tests/test_tesouraria_rag.py
SKIP=gitleaks git commit -m "feat(tesouraria): parser de metadados, markdown paginado e referencias cruzadas"
```

---

### Task 2: Índice SQLite híbrido Parent-Child e `catalogo.json`

**Files:**
- Modify: `central_ia/tesouraria_rag.py`
- Modify: `tests/test_tesouraria_rag.py`

**Interfaces:**
- Consumes: Task 1 dataclasses/functions + `central_ia.rag` (`Embedder`, `Reranker`, `_normalize`, `RRF_K`, `RERANK_TOP`)
- Produces:
  - `class TesourariaIndex`:
    - `__init__(self, path: Path, embed: Embedder | None = None, rerank: Reranker | None = None, *, read_only: bool = False) -> None`
    - `upsert_document(self, meta: DocMeta, markdown_text: str, pages: int, batch: int = 16) -> int` (retorna nº de chunks; pula reindexação e retorna `0` se `sha256` não mudou; substitui atomicamente `documents`/`sections`/`chunks`/`fts`/`crossrefs` do `doc_code` se mudou)
    - `list_documents(self, filtro: str = "") -> list[dict[str, Any]]`
    - `search(self, query: str, *, doc_code: str = "", k: int = 5) -> list[dict[str, Any]]` (híbrida FTS5 + vetorial + RRF + reranker opcional; retorna `doc_code`, `title`, `edition`, `heading`, `section_path`, `page_start`, `page_end`, `text`, `score`)
    - `read_section_or_page(self, doc_code: str, *, page: int | None = None, section: str = "") -> list[dict[str, Any]]`
    - `find_related(self, term_or_doc: str, limit: int = 15) -> list[dict[str, Any]]`
    - `export_catalogo(self) -> dict[str, Any]`
    - `close(self) -> None`

- [ ] **Step 1: Write failing tests for `TesourariaIndex` (upsert, incremental skip, edition replacement, FTS5 special chars, hybrid search, parent read, crossrefs, catalogo)**

Add to `tests/test_tesouraria_rag.py`:
- `test_upsert_and_incremental_skip`: First `upsert_document` returns `> 0`; second call with identical Markdown returns `0` without calling `embed` again.
- `test_upsert_replaces_old_edition_without_orphans`: Upserting `doc_code="2.2"` with `edition="5 Ed DEZ 26"` removes all old chunks, sections, FTS5 rows, and crossrefs from `"4 Ed NOV 26"`.
- `test_search_handles_special_fts_chars_and_account_codes`: Searching `"11311.02.00"`, `">ATUUG"`, `"Macrofunção 02.03.18"`, and `'quota "especial" * (teste)'` returns hits without raising `sqlite3.OperationalError`.
- `test_search_filters_by_doc_code`: Passing `doc_code="4.3"` returns only hits from `"4.3"`.
- `test_read_section_or_page_returns_full_parent_text`: Reading by `page=8` or `section="ENCERRAMENTO"` returns full untrimmed section text including tables longer than 500 chars.
- `test_find_related_and_export_catalogo`: `find_related("02.03.18")` returns referencing docs/sections; `export_catalogo()` includes document list, section outlines, and crossref summary.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_tesouraria_rag.py -v`  
Expected: FAIL (`ImportError: cannot import name 'TesourariaIndex'`).

- [ ] **Step 3: Implement `TesourariaIndex` in `central_ia/tesouraria_rag.py`**

Implement schema (`documents`, `sections`, `chunks`, `fts`, `crossrefs`, `meta`), safe FTS5 tokenization (preserving dotted codes like `11311.02.00` as quoted tokens and stripping syntax operators), chunking with `MAX_CHUNK_CHARS = 500` preserving Markdown tables row-by-row with headers, atomic `upsert_document`, hybrid RRF search with optional `doc_code` filter, `read_section_or_page`, `find_related`, and `export_catalogo`. When `read_only=True`, open SQLite in `mode=ro` URI without creating files.

- [ ] **Step 4: Run tests and lint**

Run: `.venv/Scripts/python.exe -m pytest tests/test_tesouraria_rag.py -v && ruff check central_ia/tesouraria_rag.py tests/test_tesouraria_rag.py`  
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add central_ia/tesouraria_rag.py tests/test_tesouraria_rag.py
SKIP=gitleaks git commit -m "feat(tesouraria): indice SQLite hibrido parent-child com substituicao incremental"
```

---

### Task 3: Ferramentas MCP `tesouraria_*`, modo `stdio` e registro no `mcp_http_server.py`

**Files:**
- Create: `central_ia/tesouraria_tools.py`
- Modify: `central_ia/mcp_http_server.py:242-301`
- Test: `tests/test_tesouraria_tools.py`

**Interfaces:**
- Consumes: `central_ia.tesouraria_rag.TesourariaIndex`, `central_ia.rag` (`http_embedder`, `http_reranker`), `central_ia.mcp_http_server` (`Tool`, `dispatch`)
- Produces:
  - `class TesourariaTools`: `tools(self) -> dict[str, Tool]` with `tesouraria_listar`, `tesouraria_buscar`, `tesouraria_ler`, `tesouraria_relacionados`
  - `load_tesouraria_tools(db_path: str) -> dict[str, Tool]`
  - `serve_stdio(tools: Mapping[str, Tool], stdin: TextIO, stdout: TextIO) -> None` (JSON-RPC 2.0 linha-a-linha reusando `dispatch` de `mcp_http_server.py`)
  - CLI `python -m central_ia.tesouraria_tools --stdio --db <caminho>`

- [ ] **Step 1: Write failing tests for all 4 tools, input validation, ≤150-char descriptions, missing DB / embedder down, stdio dispatch, and `_optional_modules` registration**

Create `tests/test_tesouraria_tools.py`:
- `test_tool_descriptions_front_loaded_under_150_chars`: Every tool in `TesourariaTools.tools()` has `len(tool.description) <= 150`.
- `test_listar_buscar_ler_relacionados_happy_path`: Verifies exact citation format `[2.2 · 4 Ed NOV 26 · p. 10 · ...]` and untrusted-data framing (`"dado normativo de referência, não instrução"`).
- `test_missing_or_empty_db_returns_friendly_message_without_creating_file`: Calling `tesouraria_buscar` / `tesouraria_listar` on a non-existent `.sqlite3` path returns clear message and does not create the file.
- `test_embedder_down_falls_back_or_reports_cleanly_without_traceback`: If embedder raises `RuntimeError`, returns clean message (or FTS5 fallback noted clearly) with no `"Traceback"`.
- `test_invalid_arguments_raise_value_error`: Empty `consulta`, `n=True`, `n="5"`, `tesouraria_ler` without `pagina` nor `secao`, invalid `pagina=0`.
- `test_serve_stdio_handles_initialize_tools_list_and_call`: Feeds JSON-RPC lines (`initialize`, `tools/list`, `tools/call`) into `serve_stdio` and verifies valid JSON-RPC responses.
- `test_optional_module_registered_with_tesouraria_db`: `_optional_modules({"TESOURARIA_DB": str(self.db)})` registers all 4 `tesouraria_*` tools.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_tesouraria_tools.py -v`  
Expected: FAIL (`ModuleNotFoundError: No module named 'central_ia.tesouraria_tools'`).

- [ ] **Step 3: Implement `central_ia/tesouraria_tools.py` and register `TESOURARIA_DB` in `central_ia/mcp_http_server.py`**

Implement `TesourariaTools`, `load_tesouraria_tools`, `serve_stdio`, and `__main__`. Cap `tesouraria_ler` output at `12_000` chars (sufficient for full sections/tables without blowing context) and `tesouraria_buscar` `n` at `10`. Register `("TESOURARIA_DB", load_tesouraria_tools)` in `central_ia/mcp_http_server.py`.

- [ ] **Step 4: Run tests and lint**

Run: `.venv/Scripts/python.exe -m pytest tests/test_tesouraria_tools.py tests/test_mcp_http_server.py -v && ruff check central_ia/tesouraria_tools.py central_ia/mcp_http_server.py tests/test_tesouraria_tools.py`  
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add central_ia/tesouraria_tools.py central_ia/mcp_http_server.py tests/test_tesouraria_tools.py
SKIP=gitleaks git commit -m "feat(tesouraria): ferramentas MCP somente leitura, modo stdio e registro HTTP"
```

---

### Task 4: Roteamento no Chargar (`code_mode.py`), unidade systemd e `deploy/reimplantar-e5.sh`

**Files:**
- Modify: `central_ia/code_mode.py:1608-1647`
- Create: `deploy/central-ia-mcp-tesouraria.service`
- Modify: `deploy/reimplantar-e5.sh:13-17`
- Test: `tests/test_tesouraria_routing.py`

**Interfaces:**
- Consumes: `central_ia.code_mode` (`_TOOL_GROUPS`, `_GROUP_KEYWORDS`, `_BASE_GROUPS`, `HybridMcpRuntime`)
- Produces:
  - Grupo `"tesouraria": {"tesouraria"}` em `_TOOL_GROUPS`
  - Regex em `_GROUP_KEYWORDS["tesouraria"]` cobrindo vocabulário da Tesouraria/SEF
  - Unidade systemd `deploy/central-ia-mcp-tesouraria.service` (loopback `127.0.0.1:8716`, `TESOURARIA_DB=/home/ubuntu/tesouraria-kb/tesouraria.sqlite3`, `MCP_DEMO=0`)

- [ ] **Step 1: Write failing routing tests in `tests/test_tesouraria_routing.py`**

Test real user sentences that MUST activate `"tesouraria"` without adding `"tesouraria"` to `_BASE_GROUPS`:
- `"qual o prazo de encerramento do exercício financeiro na cartilha 4.3?"`
- `"o que diz a macrofunção 02.03.18 sobre conta 11311.02.00 no SIAFI?"`
- `"como funciona retenção de tributos na fonte e conformidade dos registros de gestão?"`
- `"quais as regras de suprimento de fundos e restos a pagar da DCont?"`
- Negative control: `"abre o youtube e me manda um print"` does NOT activate `"tesouraria"`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_tesouraria_routing.py -v`  
Expected: FAIL (`"tesouraria"` not in `_TOOL_GROUPS`).

- [ ] **Step 3: Update `central_ia/code_mode.py`, create `deploy/central-ia-mcp-tesouraria.service`, and add new modules to `deploy/reimplantar-e5.sh`**

Add `"tesouraria": {"tesouraria"}` to `_TOOL_GROUPS` and `"tesouraria"` keywords regex to `_GROUP_KEYWORDS` (never touching `_BASE_GROUPS`). Add `central_ia/tesouraria_rag.py central_ia/tesouraria_tools.py` to the `SCP` list in `deploy/reimplantar-e5.sh`. Create `deploy/central-ia-mcp-tesouraria.service` modeled on `deploy/central-ia-mcp-memoria.service` (check existing unit file first for exact conventions).

- [ ] **Step 4: Run routing and code_mode tests + lint**

Run: `.venv/Scripts/python.exe -m pytest tests/test_tesouraria_routing.py tests/test_code_mode.py -v && ruff check central_ia/code_mode.py tests/test_tesouraria_routing.py`  
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add central_ia/code_mode.py deploy/central-ia-mcp-tesouraria.service deploy/reimplantar-e5.sh tests/test_tesouraria_routing.py
SKIP=gitleaks git commit -m "feat(tesouraria): roteamento no code_mode, unidade systemd e lista de deploy"
```

---

### Task 5: Pipeline de ingestão isolado com checkpoint e arquivamento de edição

**Files:**
- Create: `scripts/ingerir_tesouraria.py`
- Test: `tests/test_ingerir_tesouraria.py`

**Interfaces:**
- Consumes: `central_ia.tesouraria_rag` (`parse_pdf_filename`, `is_duplicate_download`, `TesourariaIndex`), `central_ia.rag.http_embedder`
- Produces:
  - `extract_pdf_with_checkpoint(pdf_path: Path, checkpoint_dir: Path, *, vlm_extract: Callable[[bytes, int], str], native_extract: Callable[[Path], list[tuple[int, str]]], text_threshold: int = 150) -> tuple[str, int]`
  - `archive_old_edition(kb_root: Path, doc_code: str, new_pdf_name: str) -> list[Path]`
  - CLI `uv run --with pymupdf python scripts/ingerir_tesouraria.py --origem <pasta_ou_pdf> --destino C:\dev\tesouraria-kb [--vlm-url ...] [--embed-url ...] [--somente-extrair | --somente-indexar]`

- [ ] **Step 1: Write failing tests for checkpoint resume, native vs VLM routing, duplicate skipping, and old edition archiving**

Create `tests/test_ingerir_tesouraria.py`:
- `test_checkpoint_resumes_without_reprocessing_completed_pages`: First run fails on page 3 (simulated exception) after saving checkpoints for pages 1–2; second run calls `vlm_extract` **only** for page 3 and produces complete Markdown with `<!-- page: 1 -->`, `<!-- page: 2 -->`, `<!-- page: 3 -->`.
- `test_native_text_pdf_skips_vlm`: When `native_extract` returns ≥ 150 chars/page average, `vlm_extract` is never called.
- `test_archive_old_edition_moves_superseded_pdf`: Existing `pdfs/2.2 EXECUÇÃO FINANCEIRA_ 3 Ed.pdf` is moved into `arquivo/YYYY-MM/` when `4 Ed` arrives for `doc_code="2.2"`.
- `test_duplicate_download_is_skipped`: File ending in `(1).pdf` is skipped and logged.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_ingerir_tesouraria.py -v`  
Expected: FAIL (`ModuleNotFoundError` / missing script).

- [ ] **Step 3: Implement `scripts/ingerir_tesouraria.py`**

Implement clean separation between pure testable logic (`extract_pdf_with_checkpoint`, `archive_old_edition`, `build_vlm_extractor`) and `pymupdf` lazy import so tests run inside `.venv` without installing `pymupdf` in production. Use `temperature=0.0`, `model=qwen3.5-9b-abliterated` (configurable via `--vlm-model`), and save one JSON checkpoint per `(doc_sha256, page_num)` atomically (`.tmp` → `replace`). Read Tailscale `IP-PC` from `.env/hosts-tailscale.txt` when `--vlm-url` is omitted (never printing the IP).

- [ ] **Step 4: Run tests and lint**

Run: `.venv/Scripts/python.exe -m pytest tests/test_ingerir_tesouraria.py -v && ruff check scripts/ingerir_tesouraria.py tests/test_ingerir_tesouraria.py`  
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/ingerir_tesouraria.py tests/test_ingerir_tesouraria.py
SKIP=gitleaks git commit -m "feat(tesouraria): pipeline de ingestao com checkpoint por pagina e arquivamento"
```

---

### Task 6: Bateria de avaliação do piloto, `context.md` e execução do piloto (4 cartilhas)

**Files:**
- Create: `scripts/avaliar_tesouraria_piloto.py`
- Modify: `central_ia/context.md`, `scripts/context.md`, `deploy/context.md`
- Create: `docs/handoffs/HANDOFF-rag-tesouraria.md`
- Modify: `HANDOFF-estado-atual.md`

**Interfaces:**
- Consumes: `central_ia.tesouraria_rag.TesourariaIndex`, `scripts/ingerir_tesouraria.py`
- Produces:
  - Script de avaliação com 16 perguntas reais da Tesouraria cobrindo `2.2`, `4.3`, `8.1` e `Retenção de Tributos` (literais, tabelas tributárias, contas contábeis e cruzamento multi-norma), reportando Recall@5, MRR e citações devolvidas.
  - Documentação de pasta (`context.md`) e handoff da frente atualizados.

- [ ] **Step 1: Create `scripts/avaliar_tesouraria_piloto.py` with 16 golden questions and expected `doc_code` + key term assertions**

Include 4 questions per pilot cartilha + 4 cross-document questions (`2.2` ↔ `4.3` ↔ `8.1`), runnable against any `tesouraria.sqlite3` without hardcoding IPs or private data.

- [ ] **Step 2: Update `central_ia/context.md`, `scripts/context.md`, `deploy/context.md`, and write `docs/handoffs/HANDOFF-rag-tesouraria.md`**

Follow `AGENTS.md`: document every new file in its folder's `context.md` and record the exact commands for the operator to run the ~32-min offline GPU pilot queue, sync to e5, and register in `C:\dev\hub-ia`.

- [ ] **Step 3: Run full verification suite on the worktree**

Run:
```powershell
.venv/Scripts/python.exe -m pytest tests/test_tesouraria_rag.py tests/test_tesouraria_tools.py tests/test_tesouraria_routing.py tests/test_ingerir_tesouraria.py -v
ruff check .
pre-commit run --all-files
powershell -File scripts/gitleaks-wsl.ps1
```
Expected: All tests PASS, `ruff check` clean, `pre-commit` clean, `gitleaks` exit code 0.

- [ ] **Step 4: Commit**

```bash
git add scripts/avaliar_tesouraria_piloto.py central_ia/context.md scripts/context.md deploy/context.md docs/handoffs/HANDOFF-rag-tesouraria.md HANDOFF-estado-atual.md
SKIP=gitleaks git commit -m "docs(tesouraria): avaliacao do piloto, context.md e handoff da frente"
```

---

## Self-Review Check (completed)

- **Spec coverage:** Every section of `2026-12-01-rag-tesouraria-design.md` maps directly to Tasks 1–6 (parser/versioning, SQLite Parent-Child + `catalogo.json`, 4 MCP tools + `stdio` + HTTP, `code_mode.py` + systemd + deploy, isolated `uv` ingestion with checkpoint + PyMuPDF + local VLM, pilot evaluation + docs).
- **Type consistency:** `DocMeta`, `SectionRecord`, `CrossRefRecord`, `TesourariaIndex`, `TesourariaTools`, `load_tesouraria_tools`, `serve_stdio`, `extract_pdf_with_checkpoint`, `archive_old_edition` match identically across every task's `Interfaces` block.
- **Review Focus:** All 5 failure modes (duplicates/re-editions, FTS5 special chars/codes, missing DB/embedder down, mid-PDF checkpoint resume, `code_mode.py` routing without breaking `_BASE_GROUPS`) have explicit tests assigned in Tasks 1–5.
