---
name: code-review
description: Use para revisar uma mudança de código (diff, PR ou arquivo) antes de aceitar. Ideal quando o autor foi outro modelo, principalmente um modelo local.
---

# Code review

Revise o diff, não só o arquivo final. Responda em ordem de gravidade.

1. **Corretude:** a mudança faz o que o enunciado pede? Casos de borda, entradas vazias, limites, erros.
2. **Testes:** cobrem o comportamento novo e o bug corrigido? Rode-os; não confie no relato do autor.
3. **Segurança:** aplique o checklist da skill `secure-coding`.
4. **Regras do AGENTS.md:** type hints, docstrings, sem `print`, sem lint desativado.
5. **Simplicidade:** há código morto, abstração desnecessária ou mudança fora do escopo?

Formato da resposta:
- **Veredito:** aprovar / aprovar com ajustes / reprovar.
- **Bloqueantes:** lista curta com arquivo e linha.
- **Sugestões:** itens opcionais.

Não reescreva tudo: aponte o problema e a correção mínima.
