# Tarefa: bench-f3-t3
tipo: teste
sensibilidade: publica

## Objetivo
Escrever testes `unittest` para a classe `Inventory` de `examples/bench_f3/t3_testes/inventory.py` (já correta; não altere). Cubra:

- `add` (item novo, soma em item existente, quantidade menor que 1);
- `remove` (retirada parcial, retirada total, saldo insuficiente, item inexistente, quantidade menor que 1);
- `total` (estoque vazio e com vários itens);
- `low_stock` (o limite é exclusivo: item com exatamente `limit` unidades não entra; ordem alfabética).

Os testes serão rodados também contra versões com defeitos; um bom teste falha quando o comportamento muda. Cada teste com docstring, tipos no retorno, sem `print`.

## Arquivos
- examples/bench_f3/t3_testes/test_inventory.py (criar)
- examples/bench_f3/t3_testes/inventory.py (já existe; não altere)

## Pronto quando
`python -m unittest examples.bench_f3.t3_testes.test_inventory` passa e `ruff check examples/bench_f3/t3_testes` sem erro.
