# Rodada de correções e testes automatizados (Chargar) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deixar a suíte da `main` verde na máquina do operador (PC) e na e5, sem desativar testes nem regras de lint, e corrigir as falhas novas de 03/11.

**Architecture:** Cada tarefa é um problema isolado com teste que falha antes e passa depois. Forja implementa, Lince revisa cada tarefa antes de integrar, Escriba cuida dos testes e da documentação, Navegante faz os testes ao vivo no fim. Nada é empurrado para o `origin` sem ordem do operador.

**Tech Stack:** Python 3.11+, pytest 9, ruff 0.17, pre-commit, PyAV (Python global do PC), Docker (e5).

**Spec:** `AGENTS.md` (regras do projeto) e `HANDOFF-sessao-2026-11-03.md` (estado e armadilhas). Não há spec separada desta rodada.

## Global Constraints

- Python 3.11+; type hints e docstring em todo código novo ou alterado (AGENTS.md, Engenharia).
- Sem `print` em código de produção: use `logging`.
- Todo código novo ou corrigido vem com teste; bug corrigido ganha teste que o reproduz.
- Nunca desative regra de lint ou de segurança para passar (`ruff check .`, `pre-commit run --all-files`).
- Nunca grave segredo, token ou IP real em código, teste ou log; use `<IP-PC>`, `<IP-E5>`, `<IP-E2>`.
- `git add` só dos arquivos da tarefa, nunca `git add .`. Sem push sem pedido do operador.
- Não tocar nas páginas de teste do Notion nem na planilha "Teste Chargar" (o operador as mantém).
- Verificação antes de dizer que terminou: `.venv/Scripts/python.exe -m pytest tests -q --ignore=bench-local`, `ruff check .`, `.venv/Scripts/pre-commit.exe run --all-files`.

## Review Focus

1. Áudio acima de 10 MB ou de 300 s é recusado antes de ir ao Whisper (tarefa 1).
2. `CONFIRMO ESCRITA` vindo de foto ou voz nunca libera a escrita (tarefa 6, já coberto por `write_gate`; reforçar no teste).
3. Pedido de escrita pendente expira em 5 minutos e some com `/zerar` (tarefa 6).
4. `web_ler` recusa redirect para host fora da lista e para endereço privado (tarefa 6).
5. Dois pollers no mesmo token do Telegram: o segundo não pode começar a responder (tarefa 6).

Cada linha acima recebe um teste na tarefa dona do código.

## Estado de partida (verificado em 03/11/2026)

- `main` == `origin/main` == `f436220`. Branch `feat/formato-claude` já mesclada e removida. Branch `claude/project-thread-yy1iwx` não existe mais em lugar nenhum.
- Suíte: 1234 passam, 17 falham, 12 pulam. 13 falhas são as conhecidas (`INDICE.md`); 4 são novas.
- `ruff check .` e `pre-commit run --all-files`: passam.

Falhas novas e causa conhecida:

| Teste | Causa |
|---|---|
| `test_asr_server` (2) | `No module named 'av'` no `.venv`; o PyAV está no Python global |
| `test_tts` (1) | mesmo caso (`av`) |
| `test_gru_worker::test_rejects_invalid_batches` | passa isolado e na suíte de arquivo; falha só na suíte inteira (instável, causa não conhecida) |

Falhas conhecidas (13): `test_mcp_code_mode` (10, precisa de Linux), `test_e2_ops` (2), `test_gemini_transport` (1).

---

### Task 1: Ambiente de teste com PyAV

**Files:**
- Modify: `INDICE.md` (linha de testes: como rodar ASR/TTS)
- Test: `tests/test_asr_server.py`, `tests/test_tts.py` (sem alterar; devem passar)

**Interfaces:**
- Consumes: nada.
- Produces: nada para outras tarefas; garante que as tarefas 2 e 6 rodem com o mesmo ambiente.

- [ ] **Step 1: Confirmar que o PyAV existe no Python global**

Run: `python -c "import av; print(av.__version__)"`
Expected: `18.1.0`

- [ ] **Step 2: Instalar o PyAV no `.venv` do projeto**

Run: `.venv/Scripts/python.exe -m pip install av==18.1.0`
Expected: instalação concluída sem erro.

- [ ] **Step 3: Rodar os testes de ASR e TTS**

Run: `.venv/Scripts/python.exe -m pytest tests/test_asr_server.py tests/test_tts.py -q -p no:cacheprovider`
Expected: 0 failed.

- [ ] **Step 4: Atualizar `INDICE.md`**

Acrescentar: o `.venv` precisa de `av` para ASR e TTS; sem ele esses testes falham com `No module named 'av'`.

- [ ] **Step 5: Commit**

```bash
git add INDICE.md
git commit -m "docs: ambiente de teste precisa do PyAV para ASR e TTS"
```

---

### Task 2: Teste instável do trabalhador da GRU

**Files:**
- Investigate: `tests/test_gru_worker.py`, `central_ia/gru_worker.py`
- Modify: o arquivo que contém a causa (a definir na investigação)
- Test: `tests/test_gru_worker.py::WorkerTests::test_rejects_invalid_batches`

**Interfaces:**
- Consumes: nada.
- Produces: nada.

- [ ] **Step 1: Reproduzir a falha na suíte inteira**

Run: `.venv/Scripts/python.exe -m pytest tests -q --ignore=bench-local -p no:cacheprovider`, três vezes.
Expected: registrar em quantas rodadas o teste falha e a mensagem exata do erro.

- [ ] **Step 2: Achar o estado compartilhado**

Identificar qual teste anterior deixa estado global (thread do servidor, variável de módulo, arquivo de token, porta) que o teste afetado usa. Registrar a causa em uma frase.

- [ ] **Step 3: Escrever o teste que reproduz a causa**

Teste determinístico que falha pelo motivo encontrado no passo 2.

- [ ] **Step 4: Corrigir a causa**

Corrigir na origem (fixture ou código), sem `sleep` nem repetição do teste.

- [ ] **Step 5: Verificar**

Run: a suíte inteira, três vezes seguidas. Expected: `test_rejects_invalid_batches` passa nas três.

- [ ] **Step 6: Commit**

```bash
git add tests/test_gru_worker.py <arquivo corrigido>
git commit -m "fix: teste do trabalhador da GRU não depende de ordem da suíte"
```

---

### Task 3: `test_e2_ops` (2 falhas conhecidas)

**Files:**
- Investigate: `tests/test_e2_ops.py`, `central_ia/e2_restart.py`, `central_ia/e2_tools.py`
- Modify: o teste ou o código, conforme a investigação

**Interfaces:**
- Consumes: nada.
- Produces: nada.

- [ ] **Step 1: Ler o que o teste espera**

Ler `tests/test_e2_ops.py` e identificar se a expectativa depende de Linux (ssh, caminho POSIX, `/bin`) ou se o código está errado.

- [ ] **Step 2: Decidir com o operador se a falha é de teste ou de código**

Se for dependência de Linux: parar e perguntar ao operador se o teste roda só na e5 (`skip` no Windows com motivo explícito) ou se ganha versão portável. Não escolher em silêncio.

- [ ] **Step 3: Implementar a escolha aprovada**

Se o código estiver errado: teste que reproduz e correção. Se for só ambiente: aplicar a escolha aprovada.

- [ ] **Step 4: Verificar**

Run: `.venv/Scripts/python.exe -m pytest tests/test_e2_ops.py -q -p no:cacheprovider`
Expected: 0 failed (ou skip justificado).

- [ ] **Step 5: Commit**

```bash
git add tests/test_e2_ops.py <arquivo alterado>
git commit -m "fix: test_e2_ops segue a decisão de plataforma"
```

---

### Task 4: `test_gemini_transport` depende da máquina

**Files:**
- Modify: `tests/test_gemini_transport.py` (isolar o diretório de configuração)
- Investigate: `central_ia/gemini_transport.py` (`preflight`)

**Interfaces:**
- Consumes: nada.
- Produces: nada.

- [ ] **Step 1: Confirmar a causa**

O teste espera `login_required` e recebe `user_configuration_unverified`. Verificar se o preflight lê um arquivo de configuração do usuário (`~/.gemini` ou equivalente) e se o teste não o isola.

- [ ] **Step 2: Escrever o teste hermético**

Teste que aponta o diretório de configuração para um diretório temporário vazio e espera `login_required`.

- [ ] **Step 3: Isolar o teste**

Ajustar o teste (ou a fixture) para usar o diretório temporário. Não alterar o comportamento de produção sem teste que o reproduza.

- [ ] **Step 4: Verificar**

Run: `.venv/Scripts/python.exe -m pytest tests/test_gemini_transport.py -q -p no:cacheprovider`
Expected: 0 failed.

- [ ] **Step 5: Commit**

```bash
git add tests/test_gemini_transport.py
git commit -m "test: transporte do Gemini isola a configuração do usuário"
```

---

### Task 5: `test_mcp_code_mode` (10 falhas conhecidas)

**Files:**
- Modify: `tests/test_mcp_code_mode.py` (só se a decisão for skip)
- Document: `INDICE.md`, `docs/mcp-code-mode.md`

**Interfaces:**
- Consumes: nada.
- Produces: nada.

- [ ] **Step 1: Decisão com o operador (antes de codar)**

Opções: (a) rodar a suíte completa no Docker da e5 e marcar os 10 como `skip` no Windows com motivo `precisa de Linux (módulo resource)`; (b) portar o filho para Windows. A opção (b) é fora do escopo desta rodada. Perguntar ao operador qual escolher; a escolha padrão é (a).

- [ ] **Step 2: Rodar na e5 (ou no Docker dela) para provar que passa**

Run (na e5): `pytest tests/test_mcp_code_mode.py -q`
Expected: 0 failed. Registrar a saída na nota da rodada.

- [ ] **Step 3: Aplicar a decisão**

Se (a): `@unittest.skipIf(sys.platform == "win32", "precisa de Linux (módulo resource)")` nas classes afetadas, com motivo claro.

- [ ] **Step 4: Verificar no Windows**

Run: `.venv/Scripts/python.exe -m pytest tests/test_mcp_code_mode.py -q -p no:cacheprovider`
Expected: 0 failed, 10 skipped (no Windows).

- [ ] **Step 5: Commit**

```bash
git add tests/test_mcp_code_mode.py INDICE.md
git commit -m "test: execute_code só roda em Linux; Windows pula com motivo"
```

---

### Task 6: Testes das Review Focus

**Files:**
- Test: `tests/test_write_gate.py`, `tests/test_web_tools.py`, `tests/test_telegram_runtime.py` (conforme existir)
- Modify: o módulo que cada teste exercita, só se um teste falhar

**Interfaces:**
- Consumes: a tarefa 1 (ambiente).
- Produces: nada.

- [ ] **Step 1: Escrever um teste para cada item da Review Focus 1 a 5**

Um teste por item. Nomes: `test_audio_acima_do_limite_nao_vai_ao_asr`, `test_confirmo_por_foto_ou_voz_nao_libera_escrita`, `test_pedido_de_escrita_expira_em_5_minutos`, `test_web_ler_recusa_redirect_para_fora_da_lista`, `test_segundo_poller_do_mesmo_token_nao_responde`.

- [ ] **Step 2: Rodar e ver quais falham**

Run: `.venv/Scripts/python.exe -m pytest tests/test_write_gate.py tests/test_web_tools.py tests/test_telegram_runtime.py -q -p no:cacheprovider`
Expected: o que falhar aponta bug real; corrigir só o que falhar, com o teste como guia.

- [ ] **Step 3: Corrigir o que falhou (se houver)**

Mudança mínima no módulo dono. Revisada pela Lince antes do commit.

- [ ] **Step 4: Verificar**

Run: os três arquivos acima. Expected: 0 failed.

- [ ] **Step 5: Commit**

```bash
git add tests/test_write_gate.py tests/test_web_tools.py tests/test_telegram_runtime.py <módulos alterados>
git commit -m "test: itens de revisão do Chargar cobertos por teste"
```

---

### Task 7: Documentação e handoff

**Files:**
- Modify: `INDICE.md`, `HANDOFF-sessao-2026-11-03.md` (acrescentar nota de fechamento), `docs/visao-geral.html` (já atualizado; só conferir números)

**Interfaces:**
- Consumes: resultados das tarefas 1 a 6.
- Produces: nada.

- [ ] **Step 1: Atualizar o número de falhas conhecidas**

Ajustar `INDICE.md` com a contagem real depois da rodada.

- [ ] **Step 2: Conferir o mapa**

Run: abrir `docs/visao-geral.html` e checar que as peças batem com o estado. (Checagem de referências já feita em 03/11; repetir se algo mudar.)

- [ ] **Step 3: Commit**

```bash
git add INDICE.md HANDOFF-sessao-2026-11-03.md docs/visao-geral.html
git commit -m "docs: estado da rodada de correções"
```

---

### Task 8: Testes ao vivo (Navegante)

**Files:** nenhum.

**Interfaces:**
- Consumes: deploy da e5 feito pelo operador.
- Produces: nota "Teste F" no Maestri.

- [ ] **Step 1: Lista fechada de mensagens**

`/contexto`, `use o exa para achar notícias sobre <tema>`, `/claude qual a capital da França?`, `leia a página https://docs.python.org/3/tutorial/ e resuma em 3 linhas`.

- [ ] **Step 2: Não enviar**

`/ligar`, `/desligar`, `/maestri`, `CONFIRMO`, `CONFIRMO ESCRITA`, pedido de gravação, dado pessoal. Esses são do operador.

- [ ] **Step 3: Registrar e avisar**

Nota `Teste F` e `maestri ask 'Regente'` em 5 linhas.

---

## Equipe no Maestri (atualização)

Estado de 03/11: Regente (maestro), Lince (Revisor Chargar), Forja (Implementador Chargar), Escriba (sem papel definido), Navegante (portal Telegram), Zelador (sem papel definido). Papéis sem terminal: Astra, Agent MCP, ResolvedorHook, Operador do benchmark. Proposta:

- Forja: Codex Sol Livre (implementa as tarefas 2, 3, 4, 6).
- Lince: Codex Sol Livre (revisa todas; nunca revisa o que escreveu).
- Escriba: Sonnet Livre; papel "Testes e documentação Chargar" (tarefas 1, 5, 7).
- Navegante: Haiku Livre (tarefa 8 e comandos de terminal).
- Zelador: papel "Limpeza do repositório" (refresh-sessao), sem gravar nada sem ordem.
- Aposentar os papéis sem terminal (Astra, Agent MCP, ResolvedorHook, Operador do benchmark): só com a sua confirmação.

## Ordem

1. Tarefa 1 (ambiente), antes de tudo.
2. Tarefas 2, 3, 4 e 5 em paralelo (arquivos diferentes); decisão de 3 e 5 com o operador antes de codar.
3. Tarefa 6 depois de 1.
4. Tarefa 7 depois de 1 a 6.
5. Tarefa 8 depois de o operador fazer o deploy da e5.

## Self-review

- Cobertura: cada falha de `pytest` aparece em uma tarefa (asr e tts → 1; gru_worker → 2; e2_ops → 3; gemini → 4; mcp_code_mode → 5).
- Os 5 itens da Review Focus têm teste na tarefa 6.
- Os testes ao vivo que pedem `/desligar`, `/ligar` e `/maestri` ficam com o operador: o Navegante não os envia.
- Nomes de arquivos de teste da tarefa 6 precisam ser conferidos antes de implementar; alguns podem não existir.
