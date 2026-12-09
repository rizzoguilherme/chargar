# Graphify — F4

## Estado em 20/10/2026

Worktree `C:/dev/central-ia-wt/f4-graphify`, branch `codex/f4-graphify`, base `3292cc1`.
Pacote oficial **graphifyy 0.9.92**, Python 3.11, instalado exclusivamente em
`.central-ia/venvs/graphify/`. Dependência de ferramenta, sem alterar dependências de produção.
`pip check`: nenhuma dependência quebrada.

O operador escolheu **A: o Master Claude extrai os documentos no Claude Code oficial**.
Esta etapa gerou apenas AST. Nenhum LLM, Ollama, OmniRoute ou GPU foi chamado.
A F4 completa ainda depende da extração dos docs e da aprovação/prova do hook.

## Instalação e grafo AST

Na raiz da worktree, PowerShell:

```powershell
python -m venv .central-ia/venvs/graphify
.central-ia/venvs/graphify/Scripts/python.exe -m pip install graphifyy==0.9.92
$env:PYTHONUTF8='1'
$env:PYTHONHASHSEED='0'
$env:GRAPHIFY_BACKEND='none'
$env:GRAPHIFY_OUT='graphify-out'
.central-ia/venvs/graphify/Scripts/graphify.exe extract . --code-only --max-workers 1
.central-ia/venvs/graphify/Scripts/graphify.exe query 'check_brief' --seed 'check_brief()' --context call --budget 1200
```

`.graphifyignore` usa lista positiva: Python diretamente em `central_ia`, `scripts`, `tests`,
`pilots` e nos dois exemplos existentes; Markdown diretamente em `docs/`.
A inclusão de `pilots/gru_demo.py` veio da conferência de `git ls-files`. Novas pastas precisam
ser incluídas explicitamente. O filtro nativo não significa “somente rastreados”: antes de
regerar, conferir que os arquivos detectados são rastreados e não contêm dados reais.
Não usar `--no-gitignore`. A configuração exclui skills, venvs, dados, arquivos da raiz,
`docs/superpowers/` e outros documentos recursivos.

Primeiro build: **75 arquivos de código, 1.028 nós, 2.565 arestas, 43 comunidades**.
Dois documentos existentes foram detectados e explicitamente pulados pelo `--code-only`.
O novo `docs/graphify.md` também faz parte do escopo documental, para a próxima extração.
Log local: `.central-ia/graphify-ast-build.txt`. Grafo: `graphify-out/graph.json` (ignorado).

Consulta real, saída 0, salva em `.central-ia/graphify-query-brief-curta.txt`:

```text
Graph: graphify-out/graph.json (1028 nodes) | Traversal: BFS depth=2 | Start (given): ['check_brief()'] | Context: call (explicit) | 27 nodes found
EDGE check_brief() --calls [EXTRACTED context=call]--> re at=central_ia/brief.py:L42
EDGE check_brief() --calls [EXTRACTED context=call]--> estimate_tokens() at=central_ia/brief.py:L66
EDGE check_brief() --calls [EXTRACTED context=call]--> ensure_safe() at=central_ia/brief.py:L72
EDGE main() --calls [EXTRACTED context=call]--> check_brief() at=scripts/brief.py:L26
```

Saída completa curta: 27 nós, 34 arestas, aproximadamente **1.772 tokens** apesar do budget
1.200. Nesta versão, as arestas não são cortadas quando todos os nós cabem. A consulta ampla
por `central_ia/brief.py` produziu 97 nós/269 arestas e ~11.521 tokens; está em
`.central-ia/graphify-query-brief.txt`. Não colar a consulta ampla no brief de 6.000 tokens.
Seguir `skills/brief-local/SKILL.md`: selecionar trecho útil e rodar o verificador do brief.

## Integração local com Claude Code

A skill oficial e suas oito referências foram copiadas sem alterações do pacote para
`.claude/skills/graphify/`, junto de LICENSE, LICENSE-MIT e NOTICE. Nenhuma escrita em
`~/.claude`, configurações globais, `CLAUDE.md` ou hooks.

O CLI oferece `graphify install --project --platform claude`, mas esse instalador também
escreve `.claude/CLAUDE.md`, altera o `CLAUDE.md` da raiz e instala hooks **PreToolUse** em
`.claude/settings.json`. Por isso, aqui foi feita somente a cópia da skill e referências.
Claude Code reconhece a skill no projeto como `/graphify`; reabrir a sessão na worktree se
ela ainda não aparecer. Usar Git Bash para os comandos Bash da skill oficial.

Para o Master Claude, abrir o Claude Code **nesta worktree** com o venv no PATH da sessão:

```powershell
$env:PATH="$PWD/.central-ia/venvs/graphify/Scripts;$env:PATH"
$env:PYTHONUTF8='1'
$env:GRAPHIFY_BACKEND='none'
$env:GRAPHIFY_OUT='graphify-out'
claude
```

Instrução ao Claude Code antes de `/graphify . --update`:

> Leia docs/graphify.md e respeite .graphifyignore. Use somente o Python do venv
> .central-ia/venvs/graphify. Extraia os docs/*.md com a própria sessão oficial do Claude
> Code (Agent general-purpose ou inline), nunca por API, chave Gemini herdada, backend
> claude-cli/headless, Ollama ou OmniRoute. Não faça instalação, atualização de pacote,
> configuração global, hook, envio à nuvem ou auto-commit. Preserve o AST existente.
> Não processe outros documentos. Ao terminar, confira os source_file e consulte os docs.

O mecanismo está em `SKILL.md`, Part B: carrega `references/extraction-spec.md`, separa docs
em chunks, entrega o prompt/schema a agentes `general-purpose`, recebe JSONs, valida e
mescla `.graphify_semantic*.json` com AST na Part C. A sessão é o LLM; não requer API externa.
**Atenção:** a skill upstream prefere Gemini se encontrar `GEMINI_API_KEY`/`GOOGLE_API_KEY`.
A instrução acima deve prevalecer: não usar essa ramificação nem revelar valores das chaves.
`GRAPHIFY_BACKEND=none` protege o CLI, mas não substitui essa instrução à skill.

## Inspeção do hook 0.9.92 — não instalado

Fontes locais no venv: `graphify/hooks.py` (`install`, `_HOOK_SCRIPT`, `_REBUILD_BODY_COMMIT`,
`_WORKTREE_GUARD`, `_register_merge_driver`) e `graphify/watch.py` (`_rebuild_code`).

- `hook install` instala **post-commit, post-checkout, post-merge e post-rewrite**. Resolve
  `core.hooksPath`/diretório Git, acrescenta blocos marcados a hooks existentes (ou atualiza
  seus próprios blocos); ainda registra `merge.graphify.name/driver` no Git e adiciona
  `graphify-out/graph.json merge=graphify` a `.gitattributes`. Vai além de um post-commit.
- O post-commit ignora worktrees vinculadas (`git-dir != git-common-dir`), rebase/merge em
  andamento, `GRAPHIFY_SKIP_HOOK=1`, commits sem mudanças e mudanças só na pasta de saída.
  Cherry-pick/revert em sequência é agregado no último passo.
- Calcula caminhos alterados por `git diff HEAD~1 HEAD` (com fallback), fixa hash seed 0,
  usa um worker no Windows por padrão e procura Python com Graphify: intérprete gravado
  na instalação, marcador local, PATH, ambientes uv e Python do sistema.
- Lança processo separado, **sem janela no Windows**. O commit retorna antes do build;
  log padrão **`~/.cache/graphify-rebuild.log`**, fora da worktree. Timeout padrão 600 s.
  Falha de reconstrução não torna o commit uma prova de sucesso: conferir log/grafo.
- `_rebuild_code` faz extração AST incremental, reconcilia removidos/excluídos, preserva
  nós semânticos existentes, agrupa deterministicamente e reaproveita rótulos ou usa hubs.
  Não chama LLM/API/rede nesse caminho local de código/Markdown. Não instala pacotes.
- **Toca os docs no grafo:** Markdown sem camada semântica pode ganhar estrutura por AST
  (títulos/links). Docs com camada semântica são preservados, não reextraídos semanticamente.
  Portanto não atualiza conceitos de docs alterados. O texto resumido em
  `references/hooks.md` (“docs ignorados”) é incompleto frente ao código desta versão.
- Atualiza `graph.json`, relatório, manifestos, rótulos/assinaturas, marcador de raiz e,
  quando aplicável, HTML/callflow existentes; processa filas/locks de rebuild e mantém
  proteções contra perda de nós. Se houver memória salva, atualiza `reflections/LESSONS.md`.
  Não modifica os fontes `.py`/`.md` do corpus.
- O `needs_update` para documentos é responsabilidade do watcher; o corpo do post-commit
  não chama `_notify_only`. Não presumir que o hook avisará sobre semântica desatualizada.

`graphify hook status` confirmou os quatro hooks **not installed** e merge driver
**not registered**. O hook nativo não serve como prova na worktree F4, pois ela é ignorada.
Decisão atual: usar o hook específico descrito abaixo. Ele não foi instalado nesta worktree nem no checkout principal.

## Verificação da entrega anterior (commit 1090d01)

- `C:/dev/central-ia/.central-ia/venvs/gru-langgraph/Scripts/python.exe -m unittest discover -s tests`:
  **235 testes, OK (1 ignorado)**; TEMP/TMP dentro da worktree. Log
  `.central-ia/graphify-unittest.txt`. O erro Gemini citado no plano anterior não ocorreu.
- `C:/dev/central-ia/.venv/Scripts/ruff.exe check .`: passou.
- `C:/dev/central-ia/.venv/Scripts/pre-commit.exe run --all-files`: Ruff, formatter e
  gitleaks passaram na worktree F4.
- Detecção nativa confrontada com `git ls-files`: todos os 75 arquivos Python rastreados;
  somente os três `docs/*.md` diretos. Caminhos de dados, skills, venv e docs recursivos
  recusados pelo predicado de ignore; `source_file` do grafo é subconjunto do código.
- Skill e oito referências conferidas byte a byte contra o pacote 0.9.92.
- Nenhum código de produção alterado. Venv e saídas ficam locais; não são commitados.

## Hook post-commit mínimo

Estado: os arquivos estão preparados nesta branch; o instalador ainda não foi executado. Não usar `graphify hook install`.

- `scripts/graphify_post_commit.py` inicia um processo desacoplado, então Git retorna sem esperar pela reconstrução. O worker sempre comunica sucesso ao hook; falta do Graphify, erro de execução ou erro ao iniciar ficam no log local e não mudam o resultado do commit.
- A entrada vem de `git ls-files -z`. O script copia para um snapshot temporário apenas arquivos rastreados `.py`/`.md` e os `.gitignore`/`.graphifyignore`; o Graphify aplica o escopo da lista positiva existente. O checkout não é varrido. Assim, arquivos não rastreados do operador (`central_ia/whatsapp*.py`, `tests/test_whatsapp*.py`, `bench-local/`, `var/`) não podem entrar. Essa seleção dinâmica também cobre novos arquivos não rastreados em diretórios já permitidos pelo `.graphifyignore`.
- O comando usa `extract --code-only --force --max-workers 1`, `GRAPHIFY_BACKEND=none` e o venv local `.central-ia/venvs/graphify/`. Não chama LLM, rede, `graphify hook install` ou outros hooks. Os docs não são reextraídos semanticamente; o hook atualiza apenas o grafo de código.
- O grafo fica em `graphify-out/graph.json`; o log local fica em `.central-ia/graphify-post-commit.log`. Ambos são saídas locais ignoradas pelo Git. `graph.json` não entra no commit: é gerado a partir das fontes e pode conter a extração semântica local dos docs, que continua reproduzível pelo fluxo oficial já documentado acima.
- `scripts/install_graphify_hook.py` insere ou atualiza seu bloco marcado, preserva comandos de um hook existente e pode ser executado mais de uma vez. Ele recusa worktrees vinculadas para evitar alterar hooks compartilhados por engano. O bloco usa `python` do `PATH` do Git.

### Instalar e provar no checkout principal

Depois do merge autorizado pelo Master Claude, no PowerShell do checkout principal:

```powershell
Set-Location C:\dev\central-ia
git switch codex/orquestracao-primeiro-marco
git merge --no-ff codex/f4-graphify
python -m venv .central-ia/venvs/graphify
.central-ia/venvs/graphify/Scripts/python.exe -m pip install graphifyy==0.9.92
python scripts/install_graphify_hook.py
```

Para provar o hook, faça um commit documental curto e espere a linha de sucesso correspondente:

```powershell
$proof = 'docs/graphify-hook-proof.md'
if (Test-Path -LiteralPath $proof) { throw "Arquivo de prova já existe: $proof" }
Set-Content -LiteralPath $proof -Value '# Prova do hook Graphify' -Encoding utf8
git add -- $proof
git commit -m 'test: provar hook post-commit do Graphify'
$proofCommit = (git rev-parse --short HEAD).Trim()
$log = '.central-ia/graphify-post-commit.log'
$entry = $null
$deadline = (Get-Date).AddMinutes(2)
do {
    Start-Sleep -Seconds 2
    $entry = Select-String -Path $log -Pattern "commit=$proofCommit status=ok" -ErrorAction SilentlyContinue
} while (-not $entry -and (Get-Date) -lt $deadline)
if (-not $entry) { throw "Sem status=ok para o commit $proofCommit; confira $log" }
$entry
Get-Item -LiteralPath 'graphify-out/graph.json' | Select-Object FullName, Length, LastWriteTime
Remove-Item -LiteralPath $proof
git add -u -- $proof
git commit -m 'chore: remover arquivo de prova do Graphify'
```

O sucesso esperado é uma entrada `commit=<hash> status=ok graph_bytes=<tamanho>` no log e um `graph.json` atualizado. Se o build falhar, a entrada terá `status=error`; o commit continuará concluído.

## Verificação do hook mínimo

- `python -m unittest discover -s tests` na venv local, com `TEMP`, `TMP` e `TMPDIR` sob `.central-ia/test-tmp`: **241 testes OK, 12 ignorados**. O isolamento impede o teste de preflight do Gemini de herdar arquivos de configuração dos ancestrais do perfil real.
- `ruff check .`: passou.
- `pre-commit run --all-files`: Ruff, ruff-format e detect-hardcoded-secrets passaram.
- Os seis testes do hook cobrem seleção por `git ls-files` incluindo caminho com espaço, exclusão dos caminhos não rastreados, retorno zero mesmo se o worker não inicia, registro de erro de rebuild, preservação de hook existente e idempotência.
- Smoke test com Graphify 0.9.92 em repositório temporário: gerou `graph.json` e confirmou que os arquivos WhatsApp não rastreados não aparecem no grafo.
- Nenhum hook foi instalado e nenhum `graph.json` foi incluído no commit.
