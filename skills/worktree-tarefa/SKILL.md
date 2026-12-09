---
name: worktree-tarefa
description: Cria a worktree isolada de uma tarefa do executor local e prepara a limpeza. Use depois do brief verificado, ao entregar a tarefa ao OpenCode, e ao encerrar para passar a limpeza ao operador.
---

# Worktree da tarefa

1. Crie: `.venv/Scripts/python.exe scripts/worktree_tarefa.py criar ID` (imprime o caminho e o comando do OpenCode).
2. Grave o brief em `<worktree>/.tarefa/brief.md` e os testes na worktree.
3. Passe ao operador o comando impresso; chamar o executor é ação dele.
4. Ao fim, passe ao operador `scripts/worktree_tarefa.py limpeza ID`; remover worktree ou branch é ação dele.

Fluxo se falhar (decisão 9): o executor tem 3 tentativas; reescreva a spec uma vez; se ainda falhar, o coordenador assume a tarefa.
