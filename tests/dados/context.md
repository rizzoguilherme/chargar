# Dados de teste (`tests/dados/`)

`avaliacao/`: corpus do banco de avaliação do Chargar. `roteamento.jsonl` (frase do dono, grupos de ferramentas, foco `pc_abrir` e queixa esperados) e `respostas.jsonl` (resposta do modelo, lacuna e alegação de ação esperadas). `modelo.jsonl` (fase 2: frase, tipo e ferramenta esperada, para `scripts/avaliar_chargar_modelo.py`). Tudo fictício; o esperado é o comportamento **desejado**. Falha já sabida leva `"conhecido": true` e `nota`; o pytest acusa regressão e dívida paga. Rodar o relatório: `$env:PYTHONPATH='.'; python scripts/avaliar_chargar.py`. Desenho: `docs/superpowers/specs/2026-12-03-banco-avaliacao-chargar-design.md`.

---
Mudou, criou ou moveu arquivo aqui? Atualize este `context.md` no mesmo commit.
