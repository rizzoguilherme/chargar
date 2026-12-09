# Testes (pytest)

`test_<módulo>.py` espelha `central_ia/<módulo>.py` (inclui `test_avaliar_chargar.py`, `test_avaliar_chargar_modelo.py` e `test_avaliacao_corpus.py` (banco de avaliação, ver `dados/context.md`), `test_chargar_pc.py`, `test_chargar_local.py`, `test_tool_cache.py`, `test_memoria_compartilhada.py`, `test_bench_candidatos_chargar.py`); `lab_uso/` testa o harness. Rode `python -m pytest tests -q`. Worktrees não têm `bench-local/`, então `test_bench` falha só nelas.

---
Mudou, criou ou moveu arquivo aqui? Atualize este `context.md` no mesmo commit.
