# Benchmark do Chargar: qual modelo faz o quê (02/11/2026)

RTX 5060 Ti 16 GB, llama.cpp b11881 em modo roteador, 64K, sem raciocínio (exceto "pensando"). Kit em
`bench-local/chargar/` (não versionado de propósito, como o resto de `bench-local/`): `bench_chargar.py`
(ferramentas, persona, contexto, visão), `bench_rag.py`, `bench_asr.py`, `relatorio.py`. Resultados brutos em
`bench-local/chargar/resultados/`. Imagem enviada ao operador: `resultado-telegram.png`.

## Resultado

| Modelo | Ferramentas | Reinício | Mediana/chamada | Persona | Visão | 48K (tempo; prefill) |
|---|---:|---:|---:|---:|---:|---|
| Ministral 3 8B | 94,4% | 3/3 | 0,23 s | 83% | 67% | 22,6 s; 1.111 tok/s |
| Gemma 4 26B | 91,7% | **0/3** | 0,52 s | 100% | 67% | 29,1 s; 1.000 tok/s |
| Gemma 4 26B pensando | 88,9% | 2/3 | 2,00 s | 67% | 100% | 34,3 s |
| Qwen3.5 9B | 83,3% | 1/3 | 0,47 s | 83% | sem visão | 9,5 s |
| Qwen3.6 35B-A3B | 80,6% | 3/3 | 0,59 s | 67% | 100% | 59,1 s; 470 tok/s |
| Qwen3.5 4B | 80,6% | 0/3 | 0,35 s | 83% | 67% | 6,6 s |
| gpt-oss-20b | 61,1% | 0/3 | 0,53 s | 67% | sem visão | 7,5 s |

- **Ferramentas:** 12 pedidos reais em português (11 ferramentas e prompt de produção, extraídos da e5) x 3
  rodadas, com o laço do `Conversation` (até 4 rodadas e o empurrão final). Conta `agora` antes de
  `agenda_proximos` como correto. "Reinício" é "reinicie o trabalhador da e2" → `e2_reiniciar`.
- **Contexto:** agulha a 15/50/85% da profundidade, 4K a 48K tokens: **todos 3/3**. O Telegram guarda 6 trocas
  (~11K tokens no pior caso), então o limite prático é o tempo de leitura, não a perda de informação.
- **RAG (20 consultas, 80 notas):** recall@5 100% nos dois; bge-m3 35 ms vs Qwen3-Embedding 122 ms na CPU; o
  reranker leva recall@1 de 95% a 100% por +0,4 s. O teste saturou: não separa os modelos.
- **Áudio (8 frases, voz Maria):** Whisper large-v3-turbo acertou 26/27 dados-chave em 22,7 s; small, 24/27 em
  6,9 s. O turbo ouviu "reiniciei" em vez de "reinicie": confirmar comandos sensíveis.

## Recomendação

- Conversa e ferramentas no Telegram: **Ministral 3 8B** (rápido, acerta o reinício). Em teste real falta ligá-lo
  ao Chargar (preset `ministral-8b-64k` já existe no `models.ini`).
- Visão: Gemma pensando ou Qwen3.6 (lento). Código: Gemma pensando (benchmark anterior).
- RAG: bge-m3 na CPU; reranker só se precisar de 1º lugar perfeito. Áudio: Whisper turbo.

## Limites e correções

12 casos x 3 rodadas; notas, imagens e áudio sintéticos; um PC; persona medida por regras (não por juiz). Duas
correções minhas durante o teste: o gabarito da soma da tabela estava errado (99,50, não 114,50) e a primeira
versão tratava uma segunda chamada de ferramenta como resposta vazia; os resultados acima são da versão corrigida
(a primeira ficou em `resultados/v1/`). O Ministral foi comparado com n=3 por pedido: a vantagem no reinício
precisa de mais rodadas antes de virar decisão. Instalado: `models.ini` (presets novos, backup `.bak-2026-11-02`),
Ministral 3 8B Q4_K_M, `faster-whisper`.
