---
name: refresh-sessao
description: Procedimento de refresh de sessão da Central de IA — levanta o estado do repositório, atualiza a documentação (AGENTS.md, INDICE.md, handoffs, memória) e entrega um relatório de "lixo" a excluir, sem excluir nada. Use ao encerrar o dia ou uma rodada de trabalho, antes de um /clear, ao pedirem "refresh", "faxina", "limpar branches/worktrees", "atualizar a documentação", "fechar a sessão", ou quando a documentação parecer defasada em relação ao código, mesmo sem citar a skill.
---

# Refresh de sessão

Deixa o repositório e a documentação coerentes com o que realmente existe, para que o próximo agente (contexto zerado) não herde mapa errado. Quatro passos, nesta ordem. Regra de ouro: **você levanta e propõe; o operador decide o que se apaga.** Exclusão, `push` e `merge` são ações dele (`AGENTS.md`).

## 1. Levantar o estado (somente leitura)

Rode, de preferência num só bloco de shell:

```
git status --short
git log --since=midnight --oneline
git worktree list
git branch -a
git branch --merged main
git branch -r --merged main
git status --short --ignored
ls .maestri var /c/dev/central-ia-wt
```

Para cada worktree em `C:/dev/central-ia-wt/`, confira `git -C <pasta> status --short` e `git -C <pasta> log main..HEAD --oneline`: uma worktree só está "terminada" se não tem alteração solta e não tem commit fora do `main`. `git branch --merged` sozinho não basta, pois branch recém-criada no mesmo commit do `main` também aparece como integrada.

Anote também: pastas não versionadas (`??`) e ignoradas (`!!`), tamanho de `var/` e `.maestri/`, e a data de hoje (os handoffs usam `AAAA-MM-DD`).

## 2. Atualizar a documentação pertinente

Cada afirmação tem de bater com o código ou com o log; o que você não conseguiu conferir fica de fora ou marcado "não verificado". Inventar estado é pior que deixar defasado, pois o próximo agente confia.

| Arquivo | O que fazer |
|---|---|
| `AGENTS.md` | Só fatos que mudaram (frente nova, host, regra, skill). Não reescreva nem reformate o resto. |
| `INDICE.md` | Tabela "Por frente", "Onde achar cada assunto" e lista de skills coerentes com o disco. |
| `HANDOFF-sessao-AAAA-MM-DD.md` | O do dia: o que está no ar, o que falta, armadilhas. Se não existe o de hoje, crie com a skill `task-handoff`; o anterior vai para `docs/historico/` só a pedido do operador. |
| `HANDOFF-<frente>.md` | Um por frente tocada hoje; confira o estado contra `git log -- <arquivos da frente>`. |
| `docs/README.md` | Só se você criou documento novo em `docs/`. |
| Memória do projeto | `~/.claude/projects/C--dev-central-ia/memory/`: um arquivo por fato novo e uma linha em `MEMORY.md`; atualize o existente em vez de duplicar; apague o que ficou errado. Não grave o que o repositório já registra. |

Ao citar um comando ou número (testes passando, porta, nome de tarefa), rode ou leia a fonte antes de escrever.

## 3. Estudar o "lixo" e entregar o relatório

Procure, **sem apagar**:

- branches locais e remotas já integradas ao `main` (e `claude/*` ou temporárias sem commit próprio);
- worktrees terminadas (critério do passo 1);
- pastas e arquivos fora do mapa do repositório no `AGENTS.md` (raiz, `docs/`, `scripts/`);
- logs, caches e saídas geradas (`var/*.log`, `.pytest_cache`, `.ruff_cache`, `__pycache__`, `graphify-out/`, arquivos `*.err`/`*.out`);
- cópias duplicadas (mesmo conteúdo em dois caminhos: compare tamanho e `git hash-object`; ex.: `.agents/skills/` e `.claude/skills/`).

Nunca classifique como lixo: `.env/`, chaves, `bench-local/` (fora do git de propósito), `.venv/`, nem nada que o `AGENTS.md` cite como estado de produção.

Entregue o relatório no formato de `references/relatorio-exemplo.md`: uma linha por item com **caminho, por que é lixo, risco, comando proposto**, agrupado por risco (baixo, médio, alto). O comando é só proposto; escreva-o completo e em forma segura (`git branch -d`, nunca `-D`; `git worktree remove` sem `--force`). Se o item tem qualquer dúvida, o risco é no mínimo médio e a recomendação é "manter até o operador confirmar".

## 4. Fechar

1. `python -m pytest tests -q --ignore=bench-local`, `ruff check .` e `.venv/Scripts/pre-commit run --all-files`. Compare as falhas com as "conhecidas na `main`" do `INDICE.md`; falha nova é sua de investigar, não de silenciar.
2. Commit **só** dos arquivos que você mudou (`git add <arquivo>` um a um, nunca `git add .`). Sem `push`.
3. Resumo final em **5 linhas**: o que foi atualizado, o que o relatório propõe apagar (contagem por risco), resultado dos testes e do ruff, o commit, e o que depende do operador.

## Limites

- Não apague arquivo, pasta, branch, worktree, log nem memória por conta própria; remoção de memória só se estiver errada (passo 2).
- Não faça `push`, `merge`, `gh pr merge`, deploy nem `ssh`/`scp`.
- Sem segredo nem IP real nos documentos: use `<IP-PC>`, `<IP-E5>`, `<IP-E2>`.
- Modo leitura (pedido de "só relatório" ou teste da skill): execute os passos 1 e 3, pule a escrita do passo 2 e o commit do passo 4.
