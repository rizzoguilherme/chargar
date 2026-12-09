# Tarefa: bench-f3-t1
tipo: implementacao
sensibilidade: publica

## Objetivo
Implementar `parse_duration(text: str) -> int` em `examples/bench_f3/t1_modulo/duration.py`: converte uma duração escrita como `1h30m` em segundos.

- Unidades: `d` (86400 s), `h` (3600 s), `m` (60 s), `s` (1 s). Cada parte é um inteiro sem sinal seguido de uma unidade.
- Pode haver espaços entre as partes: `1h 5m 3s` vale 3903.
- Exemplos: `1h30m` → 5400, `45s` → 45, `2d` → 172800, `90m` → 5400, `0s` → 0.
- Texto vazio, unidade desconhecida (`5x`), valor negativo (`-1s`) ou número sem unidade (`1h30`) levantam `ValueError`.
- Entrada que não seja string levanta `TypeError`.
- Tipos nos parâmetros e no retorno, docstring no módulo e na função, sem `print`.

## Arquivos
- examples/bench_f3/t1_modulo/duration.py (criar)
- examples/bench_f3/t1_modulo/test_duration.py (já existe; não altere)

## Pronto quando
`python -m unittest examples.bench_f3.t1_modulo.test_duration`
