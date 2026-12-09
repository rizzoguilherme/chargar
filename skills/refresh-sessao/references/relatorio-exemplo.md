# Relatório de refresh — 2026-11-03 (exemplo, gerado em modo leitura)

Formato que a skill entrega. Gerado no repositório real em 03/11/2026, ao criar a skill; nada foi excluído.
Os comandos são **propostos**: só o operador os executa.

## Estado levantado
- `main` está 46 commits à frente de `origin/main` (nada foi enviado; `push` é do operador).
- 6 worktrees em `C:/dev/central-ia-wt/` (astra, formato, indicador, pensando, ponte, retry), todas sem alteração solta e sem commit fora do `main`.
- 7 branches locais além do `main`: 6 integradas (as das worktrees) e `claude/project-thread-yy1iwx` (não integrada).
- Não versionados: `.agents/`, `.codex/`, `.claude/settings.json`. Ignorados com conteúdo: `var/` (9,9 MB), `.central-ia/` (11 MB), `graphify-out/` (6,2 MB), `.maestri/` (2,3 MB), `.superpowers/`, caches.

## Risco baixo (propor apagar)
| Item | Por que é lixo | Risco | Comando proposto |
|---|---|---|---|
| `C:/dev/central-ia-wt/astra` + branch `feat/astra` | Worktree limpa; branch integrada ao `main` | Baixo: sem perda; a branch está no `main`. Confirmar que nenhum agente do Maestri a usa | `git worktree remove C:/dev/central-ia-wt/astra` e `git branch -d feat/astra` |
| `.../indicador` + `feat/indicador` | Idem | Idem | `git worktree remove C:/dev/central-ia-wt/indicador` e `git branch -d feat/indicador` |
| `.../pensando` + `fix/pensando` | Idem | Idem | `git worktree remove C:/dev/central-ia-wt/pensando` e `git branch -d fix/pensando` |
| `.../ponte` + `feat/ponte` | Idem (HEAD `cafa03e` é ancestral do `main`) | Idem | `git worktree remove C:/dev/central-ia-wt/ponte` e `git branch -d feat/ponte` |
| `.../retry` + `fix/retry-envio` | Idem | Idem | `git worktree remove C:/dev/central-ia-wt/retry` e `git branch -d fix/retry-envio` |
| `.pytest_cache/`, `.ruff_cache/`, 17 pastas `__pycache__` | Cache regenerável, ignorado pelo git | Baixo: só recria na próxima execução | `Remove-Item -Recurse .pytest_cache, .ruff_cache` (PowerShell) |
| `var/tts-launch.err`, `var/tts-launch.out` | Saída do launcher do TTS (91 B e 0 B) | Baixo | `rm var/tts-launch.err var/tts-launch.out` |

## Risco médio (manter até o operador confirmar)
| Item | Por que parece lixo | Risco | Comando proposto |
|---|---|---|---|
| `C:/dev/central-ia-wt/formato` + `feat/formato-claude` | Branch no mesmo commit do `main` (`8d7b160`), "integrada" | Médio: pode ser a frente de formatação do `/claude` recém-aberta e ainda sem commit, não terminada (a pendência está no `HANDOFF-sessao-2026-11-03.md`) | Só após confirmar que a frente fechou: `git worktree remove C:/dev/central-ia-wt/formato` e `git branch -d feat/formato-claude` |
| `claude/project-thread-yy1iwx` | Branch com nome automático, sem worktree | Médio: **não** está no `main`; tem 1 commit próprio (`5ed348d`, "guia de Ollama, Claude Code e Codex via OmniRoute") e nenhum arquivo `ollama` existe no `main`, então apagar perde esse guia | Antes: `git show 5ed348d --stat`. Só se o operador dispensar: `git branch -d claude/project-thread-yy1iwx` (recusa sozinho por não estar integrada; `-D` só com ordem expressa) |
| `.claude/skills/graphify/` vs `.agents/skills/graphify/` | Mesma skill em dois lugares: 11 de 12 arquivos idênticos | Médio: `SKILL.md` difere de propósito (texto por agente: Claude Code vs Codex), e `.agents/` é gerado pelo Maestri e não versionado | Nenhum: manter as duas. Registrado para ninguém "deduplicar" |
| `var/*.log` (`mcp-pc`, `asr-pc`, `ponte-pc`, `tts-pc`) | Logs acumulando | Médio: são o único registro dos serviços do PC (o `INDICE.md` manda olhar neles) e hoje têm só alguns KB | Nenhum agora; quando passarem de dezenas de MB, rotacionar: `Move-Item var/mcp-pc.log var/mcp-pc.log.AAAAMMDD` |
| `graphify-out/` (6,2 MB) | Saída gerada | Médio: o grafo é consultado pela skill `graphify`; apagar obriga a regerar | `rm -r graphify-out` (regerar com `/graphify .`) |

## Risco alto (não propor apagar)
| Item | Observação |
|---|---|
| `var/ponte/saida/` (5 PNGs, 9,5 MB) | Imagens geradas pela ponte, incluindo `avatar/chargar-avatar.png`. Podem ser trabalho do operador; só ele diz o que descartar |
| `.central-ia/` (11 MB: `rag*.sqlite3`, `bench-f3`, `executor-out`, ...) | Índices do RAG e saídas de benchmark; ignorado pelo git, logo sem cópia. Não classificar como lixo sem o operador |
| `.maestri/`, `.env/`, `bench-local/`, `.venv/` | Estado do Maestri, segredos, kit de benchmark e ambiente: fora do escopo da faxina |

## Fora do mapa do `AGENTS.md`
Nenhum arquivo versionado na raiz ou em `docs/` destoa do mapa. Não versionados que o operador precisa decidir (versionar ou pôr no `.gitignore`): `.agents/`, `.codex/`, `.claude/settings.json`.

## Resumo
6 worktrees e 6 branches integradas (5 de risco baixo, 1 de risco médio), 1 branch não integrada, caches e 2 logs vazios; nada foi excluído.
