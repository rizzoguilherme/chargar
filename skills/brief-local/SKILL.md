---
name: brief-local
description: Monta o brief de uma tarefa para o executor local, dentro do teto de tokens. Use ao delegar código a um executor local ou grátis, antes de criar a worktree.
---

# Brief local

O executor tem pouco contexto, então o brief precisa ser curto e completo.

1. Escreva o brief com `tipo:` e `sensibilidade:` (`publica` ou `interna`, conforme a decisão 6 da spec) e as seções `## Objetivo`, `## Arquivos`, `## Pronto quando`. Use `## Contexto` quando precisar.
2. Quando houver, cole em `## Contexto` só o trecho útil do `graphify query`.
3. Sem dados reais nem padrões sensíveis, nem fictícios: o filtro barra o prompt.
4. Verifique antes de entregar:

```bash
.venv/Scripts/python.exe scripts/brief.py verificar CAMINHO
```

Saída `ok (N tokens)` libera; qualquer problema impresso (código 1) deve ser corrigido antes.
