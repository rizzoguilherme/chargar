# .github

`workflows/ci.yml`: qualidade (pre-commit) e semgrep. `workflows/chamado-guarda.yml`: PR de qualquer branch falha se tocar arquivo proibido (`scripts/checar_proibidos.py`; roda em `pull_request_target`, então workflow e script vêm da base e o PR é só dado), e `push-na-main` avisa se um commit entrou na `main` sem PR (só detecção: o plano do GitHub não tem proteção de branch). Esta pasta é proibida para o agente de chamados.

---
Mudou, criou ou moveu arquivo aqui? Atualize este `context.md` no mesmo commit.
