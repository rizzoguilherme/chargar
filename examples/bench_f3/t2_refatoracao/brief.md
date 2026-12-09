# Tarefa: bench-f3-t2
tipo: refatoracao
sensibilidade: publica

## Objetivo
Refatorar `examples/bench_f3/t2_refatoracao/legacy_stats.py` sem mudar o comportamento:

- docstring no módulo e em cada função;
- type hints nos parâmetros e no retorno de cada função (`list[float]`, `float`, `dict[str, float]`);
- trocar o `print` de `describe` por `logging` (`logging.getLogger(__name__).info(...)`).

Não altere nomes, assinaturas, valores devolvidos nem as exceções. Não mexa no arquivo de testes.

## Arquivos
- examples/bench_f3/t2_refatoracao/legacy_stats.py (alterar)
- examples/bench_f3/t2_refatoracao/test_legacy_stats.py (já existe; não altere)

## Pronto quando
`python -m unittest examples.bench_f3.t2_refatoracao.test_legacy_stats`
e `ruff check --isolated --select ANN,D,T20 examples/bench_f3/t2_refatoracao` sem erro.
