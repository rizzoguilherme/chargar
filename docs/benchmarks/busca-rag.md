# Busca para RAG: chunks, embedding e reranker (28/10/2026)

Pergunta: vale ligar embedding e reranker ao `central_ia/rag.py` (busca híbrida FTS5 + vetor, RRF)?

## Método

- Corpus: `AGENTS.md`, `docs/handoffs/HANDOFF-modelos-locais.md`, `docs/` (sem `historico`, `dados`, `tests`, `skills`). 1010 trechos de 1500 caracteres ou 2084 de 400.
- 24 perguntas, em dois conjuntos: **literais** (usam palavras do texto) e **sem palavras em comum** (sinônimos). Acerto = algum trecho do ranking contém a resposta (texto sem acento). Script e perguntas em `dados/rag-2026-10-28/` (`.txt` para não entrar no lint).
- Tudo em CPU, llama.cpp b11881, `llama-server --embedding` / `--reranking`, Q8_0:
  `Qwen3-Embedding-0.6B` (prefixo de instrução, pooling last), `bge-m3` (ggml-org, sem prefixo, pooling cls), `Qwen3-Reranker-0.6B` (ggml-org, endpoint `/v1/rerank` padrão, sem prompt de instrução). O reranker reordena os 20 melhores da híbrida.
- Acertos em 1º lugar / MRR. Ruído esperado: ±2 a 3 acertos.

## Resultados

Perguntas literais:

| Configuração | 1500 | 400 |
|---|---|---|
| Literal (FTS) | 16 / 0,73 | 15 / 0,68 |
| Vetorial Qwen3 | 5 / 0,38 | 14 / 0,70 |
| Híbrida Qwen3 | 12 / 0,64 | 15 / 0,72 |
| Híbrida + reranker, Qwen3 | 13 / 0,67 | **19 / 0,84** |
| Híbrida + reranker, bge-m3 | | 18 / 0,82 |

Perguntas sem palavras em comum:

| Configuração | 1500 | 400 |
|---|---|---|
| Literal (FTS) | 0 / 0,06 | 1 / 0,05 |
| Vetorial Qwen3 | 3 / 0,21 | 2 / 0,21 |
| Híbrida Qwen3 | 4 / 0,23 | 1 / 0,18 |
| Híbrida + reranker, Qwen3 | 3 / 0,19 | **7 / 0,35** |
| Vetorial bge-m3 | | 6 / 0,30 |
| Híbrida + reranker, bge-m3 | | 6 / 0,34 |

## Conclusões

- Melhor configuração: **trechos de 400 + híbrida + reranker**. Embedding Qwen3 e bge-m3 empatam depois do reranker; o bge-m3 indexa mais rápido (45 s contra 69 s) e é melhor sozinho nas perguntas parafraseadas.
- Trechos de 1500 diluem o fato: o vetor falha e o reranker pouco ajuda.
- A busca literal sozinha só serve quando a pergunta repete o texto.
- ~10 de 24 perguntas ficam sem resposta nos 10 primeiros em todas as configurações (fatos curtos soltos em tabelas e listas).

## Limites

24 perguntas escritas pelo mesmo autor; os mesmos conjuntos serviram para escolher o tamanho do trecho e para medir. Só 400 caracteres foi testado. bge-m3 só no modo denso. Latência do reranker não medida. Os dois saltos do Gemma (0/9) não foram testados com o recuperador.

## Na e5 (02/11/2026, produção)

CPU da e5 (4 vCPU), llama.cpp b11881, bge-m3 Q8_0 (`--pooling cls`, `-t 3`), sem reranker. Cofre real: 91 notas, 1283 pedaços de 400 caracteres.

- Primeira indexação: 5m51s (depois o timer de 10 min só reindexa, tudo de novo, quando alguma nota mudou).
- Consulta híbrida (FTS5 + vetor): ~0,18 s em 10 consultas (corte do spec: 5 s).
- Reranker (Qwen3-Reranker-0.6B) não instalado: não foi preciso para o corte e fica opcional (`RAG_RERANK_URL`).
- RAM da e5 após subir o embedding: 1,6 GB usados de 16 GB; disco 11 GB de 45 GB.
