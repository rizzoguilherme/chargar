---
name: executor-local
description: Protocolo do executor local na worktree isolada. Use quando existir `.tarefa/brief.md` e você for o modelo que implementa a tarefa; define o que ler, o que alterar, quantas tentativas e como gravar `.tarefa/resultado.md`.
---

# Executor local

Contexto pequeno (32k): seja direto e não explore além do brief.

1. Leia `.tarefa/brief.md`.
2. Antes de qualquer outra coisa, grave `.tarefa/resultado.md` com `situacao: em_andamento` e `tentativas: 0` (formato abaixo).
3. Altere só os arquivos listados em `## Arquivos`. Depois de cada edição, releia o arquivo: ele deve conter só código Python, sem marcadores de patch como `*** End of file ***` ou `*** Begin Patch`.
4. Rode os testes de `## Pronto quando`. Depois de cada execução, regrave `.tarefa/resultado.md` com a tentativa e o resumo dos testes. Se falharem, corrija e rode de novo, no máximo 3 tentativas.
5. Termine regravando `.tarefa/resultado.md` com `concluida` ou `falhou`. Não encerre sem ter rodado os testes e gravado este arquivo.

```markdown
situacao: em_andamento|concluida|falhou
tentativas: <0 a 3>
testes: <comando> -> <resumo da última execução>
arquivos: <caminhos alterados>
observacoes: <uma linha, opcional>
```

Limites: nunca saia da worktree, nunca tente comando fora da lista permitida e nunca faça commit; quem integra é o coordenador.
