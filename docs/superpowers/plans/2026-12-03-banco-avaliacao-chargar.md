# Banco de avaliação do Chargar — Plano de implementação

> **Para agentes:** SUB-SKILL OBRIGATÓRIA: use superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans para executar este plano tarefa a tarefa. Os passos usam caixas `- [ ]`.

**Goal:** Medir, com um corpus versionado e as funções reais do Chargar, o acerto do roteamento de ferramentas, da detecção de queixa e de lacuna e da trava de alegação de ação, com teste de regressão no pytest.

**Architecture:** Três extrações de uma linha em `agent_chat.py` expõem a lógica dos detectores sem copiá-la. `scripts/avaliar_chargar.py` carrega dois JSONL, executa os detectores reais, resume por detector e aplica a regra de regressão. `tests/test_avaliacao_corpus.py` roda o mesmo núcleo sobre o corpus real.

**Tech Stack:** Python 3.11+, pytest, `dataclasses`, `json`. Sem dependência nova.

**Spec:** `docs/superpowers/specs/2026-12-03-banco-avaliacao-chargar-design.md`

## Global Constraints

- Python 3.11+; type hints e docstring em todo módulo, classe e função pública; entrada inválida gera exceção específica com mensagem objetiva.
- Sem dependência nova, sem rede, sem segredo, sem dado real: todo caso do corpus é fictício.
- O runner não copia lógica: chama `HybridTools.select_for_message` e as funções extraídas de `agent_chat.py`.
- O corpus descreve o comportamento **desejado**; falha já sabida leva `"conhecido": true` e `nota`.
- Corpus mínimo: roteamento ≥ 100 casos, queixa ≥ 30, lacuna ≥ 25, alegação ≥ 40; em cada detector os casos negativos são pelo menos tão numerosos quanto os positivos.
- Não corrigir regex nesta tarefa; só medir e listar.
- `logging` em biblioteca; o script de linha de comando pode imprimir o relatório.
- Commit só com pedido do operador (`AGENTS.md`): `git add` dos arquivos da tarefa, `powershell -File scripts/gitleaks-wsl.ps1`, depois `SKIP=gitleaks git commit`. Sem push.

## Review Focus

1. Linha de JSONL malformada, campo desconhecido, id duplicado ou corpus vazio: exceção `CorpusError` com arquivo e linha, nunca traceback cru (Task 1).
2. Frase em MAIÚSCULAS, com acento e pontuação ("ACENDE A LUZ DA SALA!!"): mesmo resultado da frase normal (Task 2).
3. Queixa no primeiro turno (`historico: false`) nunca dispara, mesmo com "não ligou" (Task 2).
4. "não ligou" dentro de aspas ou crases não é queixa (Task 2).
5. Resposta que menciona Chamado ("o chamado foi aberto") não conta como alegação de `pc_abrir`, e a ferramenta rodada desarma a alegação (Task 3).

## Estrutura de arquivos

- Modify: `central_ia/agent_chat.py`: extrai `_is_complaint`, `_is_gap`, `_false_claim` (comportamento idêntico).
- Create: `scripts/avaliar_chargar.py`: tipos, carga, avaliadores, resumo, regressão, CLI.
- Create: `tests/test_avaliar_chargar.py`: testa o motor com mini-corpus embutido.
- Create: `tests/dados/avaliacao/roteamento.jsonl`, `tests/dados/avaliacao/respostas.jsonl`.
- Create: `tests/test_avaliacao_corpus.py`: regressão sobre o corpus real.
- Modify: `docs/debitos.md` (itens 42 e 48), `HANDOFF-estado-atual.md`, `context.md` das pastas tocadas.

---

### Task 1: Extrações em `agent_chat.py` e motor de carga/avaliação

**Files:**
- Modify: `central_ia/agent_chat.py:569-570`, `:649`, `:715-726`
- Create: `scripts/avaliar_chargar.py`
- Test: `tests/test_avaliar_chargar.py`

**Interfaces:**
- Produces em `central_ia/agent_chat.py`:
  - `_is_complaint(text: str, has_history: bool) -> bool` (aplica `_claim_text`, remove `_QUOTED_TEXT`, busca `_COMPLAINT`; falso sem histórico).
  - `_is_gap(answer: str) -> bool` (`_GAP` e não `_GAP_SKIP` sobre `_claim_text(answer)`).
  - `_false_claim(answer: str, executed: frozenset[str]) -> tuple[str, str] | None` (corpo atual de `_false_action` depois do `getattr`).
- Produces em `scripts/avaliar_chargar.py`:
  - `class CorpusError(ValueError)`.
  - `@dataclass(frozen=True) CasoRoteamento`: `id: str`, `texto: str`, `historico: bool = False`, `grupos_incluem: tuple[str, ...] = ()`, `grupos_excluem: tuple[str, ...] = ()`, `foco: tuple[str, ...] | None = None` (None = não avaliar; `()` = esperar sem foco), `queixa: bool | None = None` (None = não avaliar), `conhecido: bool = False`, `nota: str = ""`.
  - `@dataclass(frozen=True) CasoResposta`: `id: str`, `resposta: str`, `lacuna: bool | None = None`, `alegacao: str | None = None`, `avalia_alegacao: bool = False`, `ferramentas_rodadas: tuple[str, ...] = ()`, `conhecido: bool = False`, `nota: str = ""`.
  - `@dataclass(frozen=True) Resultado`: `caso_id: str`, `detector: str` (`grupos|foco|queixa|lacuna|alegacao`), `passou: bool`, `esperado: object`, `obtido: object`, `conhecido: bool`.
  - `carregar_roteamento(caminho: Path) -> list[CasoRoteamento]`, `carregar_respostas(caminho: Path) -> list[CasoResposta]`.
  - `avaliar_roteamento(casos: Sequence[CasoRoteamento]) -> list[Resultado]`, `avaliar_respostas(casos: Sequence[CasoResposta]) -> list[Resultado]`.
  - `resumir(resultados: Sequence[Resultado]) -> dict[str, dict[str, int]]` com chaves por detector: `total`, `acertos`, `vp`, `fp`, `fn`, `vn` (matriz só em `queixa`, `lacuna`, `alegacao`), `conhecidos`.
  - `violacoes(resultados: Sequence[Resultado]) -> list[str]`: um texto por caso que falhou sem `conhecido` ou que passou com `conhecido`.

- [ ] **Step 1: Teste de caracterização das extrações (deve passar já antes e depois)**

Em `tests/test_avaliar_chargar.py`, `test_extracoes_mantem_comportamento`: importa `_is_complaint`, `_is_gap`, `_false_claim`; afirma `_is_complaint("Não ligou o PC", True) is True`, `_is_complaint("Não ligou o PC", False) is False`, `_is_complaint('você escreveu "não ligou"', True) is False`, `_is_gap("Não tenho ferramenta para ver sua tela.") is True`, `_is_gap("Não tenho ferramenta; o cartão está bloqueado.") is False`, `_false_claim("Abri o WhatsApp.", frozenset()) == ("pc_abrir", "a abertura")` e `_false_claim("Abri o WhatsApp.", frozenset({"pc_abrir"})) is None`.

- [ ] **Step 2: Rodar e ver falhar por import**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliar_chargar.py::test_extracoes_mantem_comportamento -v`
Expected: FAIL com `ImportError: cannot import name '_is_complaint'`.

- [ ] **Step 3: Extrair as três funções em `central_ia/agent_chat.py`**

Mover a lógica das linhas 569-570, 649 e 715-726 para as funções com as assinaturas acima, no nível do módulo, e fazer `Conversation` chamá-las (em `_false_action` o `getattr(... "executed_tools")` e o teste `isinstance(frozenset)` ficam no método; ele passa `executed` a `_false_claim`). Sem mudar mensagens nem ordem das regras.

- [ ] **Step 4: Rodar o teste novo e a suíte do agent_chat**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliar_chargar.py tests/test_agent_chat.py tests/test_agent_chat_pinned.py tests/test_alegacao_acao.py -q`
Expected: tudo verde (nenhum teste antigo muda).

- [ ] **Step 5: Testes do motor com mini-corpus embutido (falham: módulo não existe)**

Em `tests/test_avaliar_chargar.py`, usando `tmp_path` e `scripts.avaliar_chargar`:
- `test_roteamento_grupos`: caso `{"id":"t1","texto":"pesquisa o câmbio de hoje","grupos_incluem":["web"],"grupos_excluem":["context7"]}` passa; com `grupos_incluem:["context7"]` falha e o `obtido` é o conjunto de nomes selecionados.
- `test_roteamento_foco`: `"abre o youtube"` com `foco: ["pc_abrir"]` passa; `"abre o youtube e depois manda um print"` com `foco: []` passa.
- `test_queixa_exige_historico`: `"não ligou"` com `historico:true, queixa:true` passa; com `historico:false, queixa:false` passa.
- `test_resposta_lacuna_e_alegacao`: `{"resposta":"Abri o WhatsApp.","avalia_alegacao":true,"alegacao":"pc_abrir"}` passa; com `ferramentas_rodadas:["pc_abrir"]` e `alegacao: null` passa.
- `test_resumir_matriz`: dois resultados `queixa` (um vp, um fp) dão `vp=1, fp=1`.
- `test_violacoes`: falha sem `conhecido` aparece; falha com `conhecido` não aparece; passa com `conhecido` aparece com texto contendo "passou".
- `test_carga_invalida` (parametrizado): JSON quebrado, campo desconhecido (`"foo": 1`), `id` duplicado, arquivo vazio, `texto` vazio: cada um levanta `CorpusError` cuja mensagem contém o nome do arquivo e o número da linha (exceto vazio, que cita o arquivo).

- [ ] **Step 6: Rodar e ver falhar**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliar_chargar.py -q`
Expected: FAIL com `ModuleNotFoundError: scripts.avaliar_chargar`.

- [ ] **Step 7: Implementar `scripts/avaliar_chargar.py` (sem CLI ainda)**

Catálogo falso: `ServerCatalog([], transport=<função que levanta se chamada>)` e `HybridTools(catalogo)`; chamar `select_for_message(texto)`, ler `selected_groups` e `_focus`. Se `ServerCatalog([])` não aceitar lista vazia, usar um `McpServer` `casa` falso como em `tests/test_grupos_google.py`. Carga: ler linha a linha, ignorar linhas em branco e as que começam com `#`; campos desconhecidos viram `CorpusError`. `grupos` passa quando `incluem ⊆ obtido` e `excluem ∩ obtido = ∅`. Queixa usa `_is_complaint(texto, historico)`; lacuna usa `_is_gap`; alegação usa `_false_claim(resposta, frozenset(ferramentas_rodadas))` e compara só a ferramenta (primeiro elemento) com `alegacao`.

- [ ] **Step 8: Rodar e ver passar**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliar_chargar.py -q`
Expected: PASS.

---

### Task 2: Corpus de roteamento e queixa

**Files:**
- Create: `tests/dados/avaliacao/roteamento.jsonl`
- Test: `tests/test_avaliacao_corpus.py`

**Interfaces:**
- Consumes: `carregar_roteamento`, `avaliar_roteamento`, `violacoes` da Task 1.

- [ ] **Step 1: Escrever `test_avaliacao_corpus.py` (falha: corpus não existe)**

Testes: `test_roteamento_tamanho_e_ids_unicos` (≥ 100 casos; ids únicos; ≥ 30 com `queixa` avaliada, e nesses `queixa:false` ≥ `queixa:true`); `test_roteamento_sem_regressao` (`violacoes(avaliar_roteamento(...)) == []`); `test_base_sempre_selecionada` (caso `"oi, tudo bem?"` seleciona pelo menos `notion` e `casa`).

- [ ] **Step 2: Rodar e ver falhar**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliacao_corpus.py -q`
Expected: FAIL (arquivo ausente).

- [ ] **Step 3: Escrever `roteamento.jsonl` (≥ 100 casos, fictícios, no estilo do dono)**

Cobrir, com negativos tão numerosos quanto positivos: web (pesquisa, cotação, câmbio), notion, obsidian/notas/cofre, casa (agenda, e-mail, Drive, tarefas, planilhas, arquivos, apps do PC), tuya, zapier, context7, tesouraria (siglas SIAFI/SCDP/DARF, número de conta, "ob", "ug"), chamados, foco `pc_abrir` (simples vs composto), frases sem grupo extra, frases ambíguas ("ach[aeo]" em "acho que sim"), MAIÚSCULAS e acentos, e ≥ 30 casos de queixa (positivos: "não ligou", "você disse que", "errou"; negativos: primeiro turno, citação entre aspas ou crases, "não ligou o ar ainda, depois eu vejo"). Valores desejados, não os atuais. Cuidado conhecido: `tuya` e `casa` vêm do grupo base, então só discriminam `web`, `obsidian`, `memoria`, `zapier`, `context7`, `tesouraria`, `chamados`, `tavily`.

- [ ] **Step 4: Rodar o relatório, marcar o que falha como conhecido**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliacao_corpus.py -q`
Expected: falhas só nos casos em que a regex diverge do desejado. Para cada um, conferir se o rótulo está certo (corrigir o caso se o erro foi meu) e, se for falha real, `"conhecido": true` e `nota` com a causa em uma frase. Rodar de novo.
Expected: PASS.

---

### Task 3: Corpus de respostas (lacuna e alegação)

**Files:**
- Create: `tests/dados/avaliacao/respostas.jsonl`
- Modify: `tests/test_avaliacao_corpus.py`

**Interfaces:**
- Consumes: `carregar_respostas`, `avaliar_respostas`, `violacoes`.

- [ ] **Step 1: Acrescentar os testes (falham: arquivo ausente)**

`test_respostas_tamanho` (lacuna avaliada ≥ 25; alegação avaliada ≥ 40; em ambos `false`/`null` ≥ verdadeiros), `test_respostas_sem_regressao`, `test_alegacao_cobre_cada_tipo` (para cada ferramenta distinta em `_ACTION_CLAIMS`, existe ao menos um caso positivo e um negativo com a ferramenta em `ferramentas_rodadas`).

- [ ] **Step 2: Rodar e ver falhar**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliacao_corpus.py -q`
Expected: FAIL (arquivo ausente).

- [ ] **Step 3: Escrever `respostas.jsonl`**

≥ 25 casos de lacuna (positivos: "não tenho ferramenta…", "não consigo ver…", "não está disponível"; negativos: exceções de `_GAP_SKIP` — zerar, bloqueada, cartão, privado, chamado — e respostas normais com "não" em outro sentido). ≥ 40 de alegação: um positivo (ferramenta não rodou) e um negativo (ferramenta em `ferramentas_rodadas`) para cada tipo de `_ACTION_CLAIMS`; mais negativos de frases parecidas ("posso abrir se quiser", "o chamado foi aberto" lido por `chamado_status`).

- [ ] **Step 4: Rodar, conferir rótulos e marcar conhecidos**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliacao_corpus.py -q`
Expected: mesmas regras do passo 4 da Task 2; ao fim PASS.

---

### Task 4: CLI, relatório e documentação

**Files:**
- Modify: `scripts/avaliar_chargar.py`
- Modify: `tests/test_avaliar_chargar.py`
- Modify: `docs/debitos.md` (itens 42 e 48), `HANDOFF-estado-atual.md`, `context.md` de `tests/dados/` (criar se faltar), de `scripts/` e de `docs/superpowers/plans/`

**Interfaces:**
- Produces: `main(argv: Sequence[str] | None = None) -> int` e `formatar_relatorio(resumo: dict[str, dict[str, int]], resultados: Sequence[Resultado]) -> str`. Opções `--corpus-dir` (padrão `tests/dados/avaliacao`) e `--saida` (JSON). Código de saída 0 sem violações, 1 com violações, 2 com `CorpusError`.

- [ ] **Step 1: Testes do CLI (falham)**

`test_formatar_relatorio_lista_detectores_e_conhecidos`: o texto contém cada detector com `acertos/total` e os ids que falharam. `test_main_codigos_de_saida`: corpus bom → 0; corpus com violação → 1; corpus inválido → 2, usando `tmp_path` e `--corpus-dir`. `test_main_grava_json`: `--saida` cria JSON com as chaves do resumo.

- [ ] **Step 2: Rodar e ver falhar**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliar_chargar.py -q`
Expected: FAIL (`main` e `formatar_relatorio` inexistentes).

- [ ] **Step 3: Implementar `formatar_relatorio` e `main`**

`argparse`; carrega os dois arquivos, avalia, imprime o relatório (por detector: `acertos/total`, `fp`, `fn`, ids que falharam, contagem de conhecidos), grava JSON se pedido, retorna o código.

- [ ] **Step 4: Rodar tudo da tarefa e o lint**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_avaliar_chargar.py tests/test_avaliacao_corpus.py tests/test_agent_chat.py tests/test_alegacao_acao.py -q`
Expected: PASS.
Run: `.\.venv\Scripts\python.exe -m ruff check scripts/avaliar_chargar.py central_ia/agent_chat.py tests/test_avaliar_chargar.py tests/test_avaliacao_corpus.py`
Expected: `All checks passed!`

- [ ] **Step 5: Rodar o relatório real e registrar**

Run: `$env:PYTHONPATH='.'; .\.venv\Scripts\python.exe scripts/avaliar_chargar.py --saida var/avaliacao-chargar.json`
Expected: relatório com os cinco detectores e saída 0. Colar o resumo (acertos, FP, FN, conhecidos) em `docs/debitos.md` nos itens 42 e 48 (medido em 03/12 com corpus sintético, sem modelo real) e em `HANDOFF-estado-atual.md`; atualizar os `context.md`.

- [ ] **Step 6: Commit (somente se o operador pedir)**

`git add` dos arquivos da tarefa; `powershell -File scripts/gitleaks-wsl.ps1` (rc 0); `SKIP=gitleaks git commit` com mensagem `feat(avaliacao): banco de avaliação do roteamento e dos detectores do Chargar` e a linha `Co-Authored-By` exigida. Sem push.
