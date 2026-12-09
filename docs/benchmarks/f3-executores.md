# Benchmark F3: executores locais

Resultado da F3 do Projeto 2 (spec `docs/historico/specs/2026-10-19-executores-agenticos-design.md`,
plano `docs/historico/planos/2026-10-20-executores-agenticos-f3.md`). Rodada de 2026-10-20 a
2026-10-21, RTX 5060 Ti 16 GB, Ollama 0.40.6 com `OLLAMA_LLM_LIBRARY=cuda_v12`, OpenCode pelo
OmniRoute (um combo `bench-<modelo>` por participante). Só vale a medição desta rodada.

Parâmetros confirmados pelo operador em 2026-10-21: `MAX_PROMPT_SECONDS = 60`, pesos da nota
0,5 (testes) / 0,2 (Ruff) / 0,3 (tentativas), `revisar até` = 2027-01-19 (data + 90 dias).

## Eliminatórios

Limites: prompt de ~8,9k tokens lido sem truncar (`prompt eval count` ≥ 8.000), geração
≥ 15 tokens/s, leitura do prompt ≤ 60 s, chamadas de ferramenta bem formadas ≥ 90%. Fonte: o
`ollama run --verbose` com `.central-ia/bench-f3/prompt-9k.txt` (os três primeiros) e o
`opencode session export` da t1 (o quarto), via `scripts/bench_f3.py eliminatorios`.

| Modelo | Lidos | tok/s | Prompt (s) | Bem formadas | Resultado | Data |
| --- | --- | --- | --- | --- | --- | --- |
| `gpt-oss:20b` | 9.361 | 88,70 | 2,0 | 7/8 = 88% | **reprovou** (chamadas) | 2026-10-20 |
| `qwen3-coder:30b` | 12.618 | 53,49 | 18,4 | 10/11 = 91% | passou | 2026-10-20 |
| `devstral-small-2` | 13.654 | 7,28 | 31,2 | não medido | **reprovou** (velocidade) | 2026-10-20 |
| `qwen3.6:35b-a3b` | 12.131 | 8,32 | 31,3 | não medido | **reprovou** (velocidade) | 2026-10-20 |
| Ornith-1.5-35B-A3B Q4_K_M | 12.131 | 67,69 | 25,5 | 34/36 = 94% (nota 1) | passou | 2026-10-20 |
| `gemma4:26b` | 12.626 | 21,49 | 34,4 | 100% | passou (nota 2) | 2026-10-21 |

1. O `eliminatorios` deu 32/36 = 89%. Dois dos quatro erros `tool.execution` foram `read` de um
   arquivo inexistente (erro legítimo de execução, chamada bem formada); sem eles, 94%. O
   OpenCode usa o mesmo `error.type` para os dois casos e só a mensagem distingue (ressalva da
   Tarefa 3).
2. Medido **sem flash attention** (`OLLAMA_FLASH_ATTENTION=0`, Ollama reiniciado): a velocidade
   não é comparável com a dos outros modelos, todos medidos com flash attention.

- O `gpt-oss:20b` errou um `grep` com pattern vazio (`Invalid arguments`) e não fechou o
  protocolo (`resultado.md` ficou `em_andamento`).
- `devstral-small-2` e `qwen3.6:35b-a3b` não cabem na GPU (28/41 camadas e 42%/58% CPU/GPU): o
  verbose já decidia, então não rodaram a t1.
- A 1ª tentativa do `qwen3-coder:30b` foi invalidada (queda do Ollama na carga, resposta sem
  ferramentas) e refeita.
- **CUDA error intermitente:** o `llama-server` cai na carga com
  `CUDA error: shared object initialization failed` em todos os modelos, com e sem flash
  attention (a hipótese do flash attention foi refutada). A carga seguinte costuma subir. Queda
  de carga não contou contra nenhum modelo.

## Nota por tarefa (R3: 3 tarefas × 2 execuções)

Nota de uma execução: `0,5·testes_ok + 0,2·ruff_ok + 0,3·(1 − (tentativas − 1)/2)`. Tentativas
ausentes ou fora de 1..3 contam como 3. Fonte: `scripts/bench_f3.py resumo` sobre
`.central-ia/bench-f3/resultados.jsonl` (18 linhas).

| Modelo | t1 módulo | t2 refatoração | t3 testes | Total |
| --- | --- | --- | --- | --- |
| `gemma4:26b` | 1,00 | 0,85 | 1,00 | **0,95** |
| Ornith-1.5-35B-A3B | 0,77 | 0,85 | 0,85 | 0,83 |
| `qwen3-coder:30b` | 0,85 | 0,70 | 0,85 | 0,80 |

As 18 execuções passaram nos testes e no Ruff, e na t3 todas mataram os 3 mutantes. **As notas
diferem só pelas tentativas.** O Ornith gravou o `resultado.md` fora do formato em 3 das 6
execuções (`tentativas` nulo, contado como 3), e o `gemma4:26b` gravou `tentativas: 0` na t2 r1.

Gateway (`call_logs`, janela de cada modelo no R3):

| Modelo | Chamadas 200 | Falhas | Tokens in / out | `tokens_in` máx |
| --- | --- | --- | --- | --- |
| `qwen3-coder:30b` | 108 | 0 | 794.496 / 21.858 | 17.374 |
| Ornith-1.5-35B-A3B | 120 | 0 | 1.032.529 / 49.707 | 16.639 |
| `gemma4:26b` | 60 | 1 (CUDA na carga) | 286.347 / 13.273 | 7.110 |

## Revisão dos diffs

Cada execução mexeu só no arquivo da tarefa. O que os testes não pegaram:

- **t1 (`parse_duration`):**
  - `gemma4:26b`, r1 e r2: remove os espaços **antes** de validar, então `"1 0s"` vale 10 e
    `"1 h"` vale 3600. É bug de semântica, porque o brief pede inteiro seguido de unidade.
  - `qwen3-coder:30b` r2: texto só com espaços (`"   "`) devolve 0 em vez de `ValueError`.
  - O Ornith rejeita os dois casos nas duas execuções (regex do texto inteiro). Deslize menor
    no r2: espaço no início é rejeitado e no fim é aceito.
  - Os 6 aceitam dígitos Unicode (`"１h"`) e unidade repetida (`"1h1h"`), que o brief não cobre.
- **t2 (refatoração):** comportamento preservado nos 6. O Ornith desviou dos tipos pedidos
  (`List[float]` no r1, `Sequence[float]` no r2), e o r1 tem erros de digitação e uma docstring
  que ainda diz "Imprime". Os outros seguiram o brief à risca.
- **t3 (testes do `Inventory`):**
  - `qwen3-coder:30b` r2 não testa a ordem alfabética do `low_stock`: o mutante sem `sorted`
    passa (conferido). Os outros 5 o matam.
  - Os dois `qwen3-coder` testam o atributo privado `_items`.
  - O Ornith usa import relativo (`from .inventory`), que só roda como módulo do pacote, e é o
    único que confere que o saldo não muda depois de um erro (r1).
  - O `gemma4:26b` r1 amarra os testes ao texto das mensagens de erro.

## Saídas

### 1. Ordem do fallback do `local-coding`

`gemma4:26b` → Ornith-1.5-35B-A3B → `qwen3-coder:30b`, pela nota total. Um modelo carregado por
vez (decisão 11): cada degrau do fallback é uma troca de modelo na GPU, com o custo de uma carga
nova e o risco do CUDA error intermitente. Ressalvas:

- O `gemma4:26b` foi medido sem flash attention e gera a ~21 tokens/s, contra ~68 do Ornith e
  ~53 do `qwen3-coder:30b`. Se a velocidade pesar mais que as tentativas, o Ornith vai à frente.
- O `gpt-oss:20b` sai do combo (reprovou nas chamadas bem formadas).

A mudança do combo no OmniRoute é do operador.

### 2. Lista branca inicial do `free-coding`

Medida em 2026-10-21. Só o eliminatório de chamadas bem formadas (≥ 0,90), porque o free não
tem verbose. Tarefa t1, 1 execução por modelo. Janela declarada no opencode: 32768 de contexto,
saída 8192. Marcação aceita: `publica` (decisão do operador; o que é `interna` fica no
`local-coding`). Revisar até 2027-01-19.

Aprovados:

| Provedor / modelo | Chamadas bem formadas | Janela (contexto / saída) | Marcação | Revisar até | Observação |
| --- | --- | --- | --- | --- | --- |
| `nvidia/z-ai/glm-5.3` | 11/11 | 32768 / 8192 | `publica` | 2027-01-19 | 2 tentativas, testes OK. |
| `gemini/gemini-3.5-flash-lite` | 10/10 | 32768 / 8192 | `publica` | 2027-01-19 | 1 tentativa. Cota grátis: 15 RPM / 500 RPD. |
| `gemini/gemini-3.8-flash` | 11/11 | 32768 / 8192 | `publica` | 2027-01-19 | 1 tentativa. O `bench.py` deu 10/11 (0,909): o erro foi um `read` de arquivo ainda inexistente, chamada bem formada. Cota grátis: só 5 RPM / 20 RPD. |

Reprovados (indisponíveis):

- `nvidia/deepseek-ai/deepseek-v4.1-flash`: só 504 (timeout da NVIDIA em 110 s), nenhum 200.
- `nvidia/z-ai/glm-5.3-flash`: só 504 (timeout da NVIDIA em 110 s), nenhum 200.
- `gemini/gemini-3.7-flash`: sem cota grátis (429/503).

Descartados antes, por 404: `kimi-k2.6` e `gemini-2.5-flash`.

Ordem do combo: `glm-5.3` → `gemini-3.5-flash-lite` → `gemini-3.8-flash`. O 3.8 vai por último
pela cota. Groq, Amazon Q e os demais ficam fora (decisão do operador).

### 3. Melhor modelo por classe de tarefa (insumo da F6)

| Classe | Pela nota | Recomendado | Motivo |
| --- | --- | --- | --- |
| Módulo único (t1) | `gemma4:26b` | **Ornith-1.5-35B-A3B** | A nota só mede tentativas. O `gemma4:26b` aceitou entrada inválida nas 2 execuções, e o Ornith foi o único sem bug de semântica. |
| Refatoração mecânica (t2) | `gemma4:26b` | **`gemma4:26b`** | Comportamento igual nos 3; seguiu os tipos do brief e usou menos tentativas. |
| Testes de código existente (t3) | `gemma4:26b` | **`gemma4:26b`** | Testes pela interface pública, matando o mutante extra. O Ornith empata em qualidade. |

Em todas as classes o diff precisa ser revisado. Nenhum modelo entregou código sem um deslize
que os testes deixaram passar.

## Atualização posterior: combo free-coding validado (21/10/2026)

Depois da F3 original, free-coding foi reordenado com gemini-3.5-flash-lite à frente de
gemini-3.8-flash e glm-5.3. Uma execução real terminou em 13 s e passou 7/7 testes; só o
flash-lite respondeu. Fonte: fechamento de 21/10 registrado no handoff local; amostra de 1
tarefa slugify. Não é comparável às três tarefas × duas execuções da F3, nem mede qualidade do
diff ou taxa geral de sucesso.

Outros resultados pontuais, 1 execução por modelo: gemini-3.5-flash-lite 9 s (5/5),
gemini-3.8-flash 81 s (5/5), glm-5.3 125 s (4/4), gemini-3.7-flash 159 s (4/4; 4 de 6 chamadas
deram 5xx); glm-5.3-flash e deepseek-v4.1-flash excederam 5 min com 5xx, sem arquivos. Fonte:
[dados brutos](dados/dados-brutos-modelos-locais-2026-10-21.txt). Os tempos pytest são duração dos
testes, não da chamada completa.
