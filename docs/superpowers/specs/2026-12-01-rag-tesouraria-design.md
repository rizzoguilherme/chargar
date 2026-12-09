# Design: Base de Conhecimento e RAG da Tesouraria (SEF)

**Data:** 01/12/2026  
**Branch / Worktree:** `feat/rag-tesouraria` (`.tarefa/rag-tesouraria`)  
**Status:** Rascunho para aprovação do operador

---

## 1. Intenção e porquê

Disponibilizar conhecimento normativo específico, atualizado e citável sobre todo o ecossistema da **Tesouraria (SEF / DCont / DGO / CPEx / CCIEx / SIAFI / SAG)** tanto para o modelo local da Central de IA (**Chargar** na e5, 24/7) quanto para agentes de nuvem e CLIs no PC (**Claude Code**, **Antigravity**, **OpenCode**, **Pi**), sem degradar o cofre pessoal do Obsidian nem a memória conversacional.

O acervo inicial em `C:\Users\SEU-USUARIO\Downloads\PDFs_SEF_WhatsApp` tem **50 PDFs** (**49 únicos**, descontando a duplicata `Dtz_Encer_Exc_Fin_2026_assinada (1).pdf`), totalizando **603,3 MB** e **2.595 páginas**.

## 2. Objetivos, não-objetivos e anti-objetivos

### Objetivos
- **Citação exata:** toda resposta baseada na base consegue apontar `[código · edição · página · seção]`.
- **Contexto completo sob demanda (Parent-Child):** busca em trechos curtos (~400–600 caracteres) para alta precisão vetorial/lexical, mas com leitura da seção ou página inteira (tabelas intactas) sem o corte de 400 caracteres do `rag.py` atual.
- **Multi-cliente via um único MCP (`tesouraria`):** consumível pelo Chargar (e5, 24/7) e por Claude Code / Antigravity / OpenCode / Pi (via MetaMCP `hub-ia` namespace `leitura`, mais modo `stdio` local opcional offline).
- **Versionamento limpo por cartilha:** nova edição de uma cartilha substitui a anterior no índice ativo e arquiva a antiga em `arquivo/`, evitando misturar norma revogada com vigente.
- **Preparado para "dois saltos":** gerar `catalogo.json` com sumários e referências cruzadas entre cartilhas (mitigando a fraqueza medida de 0/9 do Gemma em referências entre documentos).

### Não-objetivos (v1)
- Não espelhar os 603 MB de PDFs nem os 49 manuais brutos dentro do cofre do Obsidian (o Obsidian fica apenas para notas curadas pelo operador: MOCs, resumos, checklists).
- Não montar servidor de banco vetorial separado (Qdrant/Milvus/Chroma em Docker) na e5.
- Não processar as 2.595 páginas de uma vez antes de validar o piloto de 4 cartilhas.

### Anti-objetivos (o que faria a solução falhar mesmo "funcionando")
- Poluir a busca da memória pessoal do Obsidian (`memoria_buscar`) ou disparar reindexações de ~1–2 h na CPU da e5 a cada nota pessoal editada.
- Corromper números de conta contábil, alíquotas tributárias, prazos ou códigos SIAFI na extração dos PDFs-imagem.
- Devolver trechos sem identificação de cartilha, edição e página.
- Competir por VRAM com o `llama-server` da RTX 5060 Ti (que já ocupa ~15,3 GB de 16 GB).

## 3. Restrições e contexto do projeto

- **Classificação de dados (decisão do operador):** acervo liberado para modelos locais e de nuvem via MCP autenticado; segredos, IPs reais e dados pessoais continuam fora do git e dos logs (`AGENTS.md`).
- **Hardware:**
  - PC: RTX 5060 Ti 16 GB com `llama-server` já ativo na Tailscale (`qwen3.5-9b-abliterated`, `gemma-64k`, `gemma-128k`, `bonsai-2.5`). Filas longas de GPU rodam **fora da sessão do agente** (`AGENTS.md`).
  - VM e5 (GCP `vm-servidor`, 2 vCPU): pouca CPU para indexação pesada; deve receber apenas o índice pronto somente-leitura (`tesouraria.sqlite3` + `catalogo.json`).
- **Contrato do Chargar:** descrições de ferramentas são cortadas em **150 caracteres** na e5 (essencial primeiro); servidor/ferramenta nova entra em `_TOOL_GROUPS` e `_GROUP_KEYWORDS` (`central_ia/code_mode.py`) com teste de frase; conteúdo devolvido é marcado como dado de referência (nunca instrução).
- **Dependências enxutas:** o `.venv` da `central-ia` permanece limpo; a ingestão pesada roda em ambiente `uv` isolado no PC.

## 4. Evidência do mini-spike (02/12/2026)

Dos 50 PDFs, **40 (80%, ~2.200 páginas)** têm **0 caracteres** de texto extraível (são páginas digitais nítidas rasterizadas em imagem A4, 1 imagem por página). Apenas **10 PDFs** têm texto nativo.

Testamos 3 páginas representativas das cartilhas-imagem (`2.2` p.10 com texto + quadros SIGA/SISGRU, `4.3` p.8 com contas contábeis/prazos/Macrofunção, `8.1` p.4 com títulos + citação recuada) e 3 páginas com tabela tributária de `Retenção_de_Tributos_na_Fonte.pdf`:

| Extrator | Tempo/pág | VRAM extra | Qualidade medida | Veredito |
|---|---:|---:|---|---|
| **PyMuPDF (`find_tables().to_markdown()`)** em PDF com texto nativo | < 0,03 s | 0 GB | Tabelas tributárias em Markdown limpo, alíquotas e códigos preservados | **Adotado** para os 10 PDFs com texto nativo |
| **RapidOCR (CPU, PP-OCRv4 padrão)** em PDF-imagem | 3,2–5,8 s | 0 GB | Comeu espaços em PT-BR, perdeu acentos, trocou `2º` por `29`, omitiu linha na p.8 e gerou vírgula CJK (`，`) | **Descartado** (destrói FTS5 e fidelidade numérica) |
| **VLM local (`qwen3.5-9b-abliterated` via `llama-server`, `temperature=0`)** em PDF-imagem | 15,2–15,9 s (regime; 32 s a frio) | 0 GB (reusa o `llama-server` já carregado) | 100% de fidelidade nos códigos (`11311.02.00`, `62292.01.01`, `62292.01.04`, `21881.01.32`, `Macrofunção 02.03.18`, `30 DEZ 26`, `14 horas`), acentos e Markdown estruturado intactos | **Adotado** para os 40 PDFs-imagem, com normalização de cabeçalho via metadado do arquivo |

**Estimativa de ingestão com checkpoint por página:**
- Piloto (122 páginas-imagem + 70 páginas-texto): **~32 minutos** em fila offline no PC (retomável página a página).
- Acervo completo (49 PDFs únicos, ~2.200 páginas-imagem): ~9–10 horas em lotes noturnos offline, custo zero.

## 5. Abordagens consideradas

1. **Colocar os manuais no cofre atual do Obsidian + `rag.py`:** descartada. Quebra a reindexação (full-reindex de ~1–2 h na CPU da e5 a cada nota pessoal), polui `memoria_buscar`, sofre corte de 4.000 chars no `obsidian_ler` e infla o Syncthing.
2. **Qdrant em Docker + `mcp-server-qdrant`:** descartada para a v1. Exige manter containers no PC e na e5 (consumindo RAM na VM GCP) e adiciona operacionalidade desnecessária para ~20k–30k chunks.
3. **SQLite dedicado (`tesouraria.sqlite3`) + Parent-Child + `catalogo.json` + MCP `tesouraria` (ESCOLHIDA):**
   - Arquivo único portátil (fácil de gerar no PC e replicar para a e5 como artefato somente-leitura).
   - Zero banco/container extra na e5.
   - Indexação incremental por `codigo_doc` + `sha256` do Markdown.
   - Busca híbrida (FTS5 + vetores `bge-m3` + reranker opcional) em chunks curtos + leitura completa de seção/página pai + mapa de referências cruzadas (`catalogo.json`).

## 6. Arquitetura detalhada

### 6.1 Layout de arquivos no PC (`C:\dev\tesouraria-kb\`, fora do git)

```text
C:\dev\tesouraria-kb\
├── pdfs/                  # PDFs vigentes (1 por codigo_doc)
├── arquivo/               # Edições antigas substituídas (YYYY-MM/<arquivo>)
├── markdown/              # 1 .md estruturado por cartilha (com marcadores <!-- page: N -->)
├── checkpoints/           # JSON por página extraída (permite retomar sem perder progresso)
├── catalogo.json          # Metadados, sumário de seções e referências cruzadas entre cartilhas
└── tesouraria.sqlite3     # Índice híbrido (documents, sections, chunks, fts5, meta)
```

Na e5 (`/home/ubuntu/tesouraria-kb/`), sincroniza-se **apenas** `tesouraria.sqlite3` e `catalogo.json` (algumas dezenas de MB, nunca os 603 MB de PDFs).

### 6.2 Esquema SQLite (`tesouraria.sqlite3`)

- `documents(doc_code TEXT PRIMARY KEY, title TEXT, edition TEXT, source_file TEXT, pages INTEGER, sha256 TEXT, updated_at TEXT)`
- `sections(id INTEGER PRIMARY KEY, doc_code TEXT, section_path TEXT, heading TEXT, page_start INTEGER, page_end INTEGER, text TEXT)`
- `chunks(id INTEGER PRIMARY KEY, section_id INTEGER, doc_code TEXT, heading TEXT, page_start INTEGER, page_end INTEGER, text TEXT, vec BLOB)`
- `fts` (`FTS5` sobre `chunks.text, chunks.heading, chunks.doc_code`, tokenizador `unicode61 remove_diacritics 2`)
- `crossrefs(src_doc TEXT, src_section TEXT, target_ref TEXT, target_doc TEXT)` (ex.: menções a Macrofunções SIAFI, outras cartilhas `4.3`, `DCont 1`, `8.1`, contas contábeis)
- `meta(key TEXT PRIMARY KEY, value TEXT)` (modelo de embedding, versão do esquema, timestamp de build)

### 6.3 Contrato do MCP `tesouraria` (somente leitura)

Módulo `central_ia/tesouraria_tools.py` (reusando `central_ia/mcp_http_server.py` para HTTP na e5 e expondo também entrada `stdio` opcional no PC). Todas as descrições têm o essencial nos primeiros 150 caracteres:

1. `tesouraria_listar(filtro?: str)` — Lista cartilhas vigentes da Tesouraria (código, título, edição, páginas e nº de seções).
2. `tesouraria_buscar(consulta: str, doc?: str, n?: int = 5)` — Busca híbrida nas cartilhas da Tesouraria com citação `[código · edição · p. X · seção]`. Filtro opcional por `doc`.
3. `tesouraria_ler(doc: str, pagina?: int, secao?: str)` — Lê a página ou seção inteira de uma cartilha (tabelas e regras completas, sem corte de 400 chars).
4. `tesouraria_relacionados(termo_ou_doc: str)` — Lista seções de outras cartilhas que referenciam o documento, conta contábil ou Macrofunção informada.

### 6.4 Integração nos clientes

- **Chargar (e5):** novo serviço `central-ia-mcp-tesouraria` (loopback `:8716`, Bearer token em `.env/`), registrado em `mcp-servers.json`, grupo `tesouraria` em `_TOOL_GROUPS` e `_GROUP_KEYWORDS` (`central_ia/code_mode.py`) com testes de frase (`siafi`, `tesouraria`, `sef`, `empenho`, `liquidação`, `retenção`, `tributo`, `conformidade`, `encerramento`, `suprimento de fundos`, `restos a pagar`, `macrofunção`, `dcont`, `sag`, `sisgru`, `ordenação`).
- **Claude Code, Antigravity, OpenCode, Pi:** registrado no `C:\dev\hub-ia\mcp\servers.yaml` apontando para o serviço somente-leitura na e5 (namespace `leitura` do MetaMCP) e distribuído via `hub_sync`. Opcionalmente executável em `stdio` local no PC apontando para `C:\dev\tesouraria-kb\tesouraria.sqlite3`.

### 6.5 Convenções de nomenclatura e versionamento (decisão do builder)
- Parser de nome de arquivo extrai `doc_code` (ex.: `2.2`, `4.3`, `8.1`, `DCont-1`, `Retencao-Tributos`), `titulo` e `edicao` (`4 Ed NOV 26`), com tabela de override opcional em `manifest.yaml` para nomes irregulares (ex.: `diretrizdocmt.pdf`, `RAE-2021.pdf`).
- Ao re-ingerir um PDF com mesmo `doc_code` e `sha256` diferente, o anterior vai para `arquivo/` e apenas as linhas daquele `doc_code` são substituídas em `documents`, `sections`, `chunks`, `fts` e `crossrefs`.

## 7. Escopo do piloto e critério de pronto

### 4 cartilhas do piloto (192 páginas)
1. `2.2 EXECUÇÃO FINANCEIRA_ 4 Ed NOV 26.pdf - SEF Drive.pdf` (59 págs, imagem)
2. `4.3 ENCERRAMENTO DO EXERCÍCIO FINANCEIRO_6Ed _ OUT26.pdf - SEF Drive.pdf` (19 págs, imagem)
3. `8.1 CONFORMIDADE DOS REGISTROS DE GESTÃO _ 5Ed OUT 26.pdf - SEF Drive.pdf` (44 págs, imagem)
4. `Retenção_de_Tributos_na_Fonte.pdf` (70 págs, texto nativo + tabelas)

### Critérios de aceitação do piloto
1. Ingestão completa das 192 páginas em `C:\dev\tesouraria-kb\` com checkpoint retomável e conferência amostral de fidelidade (tabelas tributárias + contas contábeis + prazos).
2. Testes unitários e de integração (`pytest`, `ruff check`, `pre-commit`) cobrindo:
   - parser de edição/substituição incremental no SQLite;
   - busca híbrida + filtro por `doc` + leitura de seção/página inteira + referências cruzadas;
   - ferramentas MCP `tesouraria_*` (validações de entrada, descrições ≤ 150 chars, marcação de dado não confiável);
   - roteamento no `code_mode.py` (grupo `tesouraria` ativado por frases reais).
3. Bateria de **15–20 perguntas reais da Tesouraria** (literais, tabelas tributárias e cruzamento entre `2.2`, `4.3` e `8.1`) rodando contra o índice do piloto com citação correta de `[código · edição · página]` antes de liberar o lote das 49 cartilhas.

## 8. Próximos passos (após aprovação deste design)

1. Escrever o plano de implementação passo a passo (`writing-plans`) na worktree `.tarefa/rag-tesouraria`.
2. Implementar com TDD o motor de índice (`tesouraria_rag.py`), o extrator isolado com checkpoint (`scripts/ingerir_tesouraria.py`), as ferramentas MCP (`tesouraria_tools.py`) e o roteamento (`code_mode.py`).
3. Rodar o piloto das 4 cartilhas, medir a bateria de 15–20 perguntas e só então disparar o lote completo das 49 cartilhas e o sync para a e5 / MetaMCP.
