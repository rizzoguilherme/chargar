tipo: implementacao
sensibilidade: publica

## Objetivo
Implementar `slugify(text: str) -> str` em `examples/tarefa_sintetica/slug.py`: minúsculas, acentos removidos via `unicodedata`, caracteres não alfanuméricos viram `-`, sem `-` repetido nem nas pontas. Entrada que não seja string levanta `TypeError`.

## Arquivos
- examples/tarefa_sintetica/slug.py (criar)

## Pronto quando
`python -m unittest examples.tarefa_sintetica.test_slug`
