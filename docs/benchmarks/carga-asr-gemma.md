# Carga concorrente de Whisper e Gemma no PC ? 02/11/2026

**Conclus?o:** manter ASR com 4 threads ? aceit?vel para uma transcri??o por vez neste ensaio. O ASR perdeu 13?19% em lat?ncia; n?o se detectou perda de tok/s do Gemma. N?o h? evid?ncia aqui para reduzir as threads, mas o pico de CPU de 97,3% deixa pouca folga moment?nea. ASR_THREADS=2/3 ainda precisaria de compara??o antes de afirmar que melhora a experi?ncia.

## M?todo

- PC: AMD Ryzen 7 9700X, 8 n?cleos/16 threads. Whisper large-v3-turbo, CPU int8, ASR_THREADS=4 conforme configura??o informada pelo operador; nenhum ajuste feito.
- Gemma: preset `gemma-64k` j? carregado antes do teste e ainda carregado ao terminar; contexto 65.536, KV f16/f16, Flash Attention, `n-cpu-moe=10` observado em `/models`. Nenhum carregamento/troca de preset, restart, tarefa ou configura??o alterada.
- Somente HTTP direto aos listeners locais j? existentes em 8080/8081. A chave do ASR foi lida dentro do processo e usada no cabe?alho, nunca exibida ou persistida nas m?tricas. Nenhuma chamada ? e5, bot ou nuvem.
- Um aquecimento de Gemma e um de ASR para cada dura??o, fora das estat?sticas. Cada condi??o abaixo teve 3 repeti??es. Baselines sem requisi??es concorrentes disparadas pelo ensaio; modelos ficaram residentes.
- Gemma: mesmo prompt em todas as chamadas, 256 tokens de sa?da efetivos (todos `finish_reason=length`), temperatura 0, seed 42, racioc?nio desligado explicitamente, `cache_prompt=false`, streaming. Tok/s ? `timings.predicted_per_second` do servidor; lat?ncia ? HTTP ponta a ponta at? o fim, incluindo primeiro token.
- Prompt: ?Escreva um texto cont?nuo em portugu?s sobre um jardim imagin?rio, descrevendo plantas, cores e caminhos. Continue detalhando at? o limite de sa?da, sem concluir.?
- Voz: SAPI `Microsoft Maria Desktop`, sem altera??o de velocidade. Frase: ?A reuni?o come?a ?s nove horas e termina ao meio dia.? Uma vez: **4,977 s**; seis vezes: **29,862 s**. WAV sint?tico, sem dados reais. Reconhecimento validado apenas como resposta n?o vazia; n?o foi um teste de qualidade/WER.
- Gemma ? ASR: ASR dispara ap?s o primeiro token de conte?do do Gemma. ASR ? Gemma: Gemma dispara 100 ms ap?s envio do corpo HTTP ao ASR. Ambas as chamadas devem se sobrepor, verificado pelos timestamps (n?o ? observa??o interna do escalonador).
- CPU total do Windows: `Get-Counter '\Processador(_Total)\% tempo de processador'`, 1 amostra/s. M?dia ponderada de todas as amostras nas janelas das 3 rodadas de cada condi??o e maior amostra como pico. Na concorr?ncia, a janela inclui do in?cio da primeira ao fim da ?ltima chamada. N?o ? CPU exclusiva dos dois processos. Foram coletadas 162 amostras, incluindo aquecimentos e intervalos; 137 pertencem ?s janelas da tabela.
- Ordem: baseline Gemma; baseline ASR curto e longo; pares alternando a ordem de chegada, primeiro com ?udio curto, depois longo. N?o houve isolamento dos demais aplicativos do PC.

## Resultados

Medianas de 3 rodadas. ? compara cada componente com sua baseline; CPU ? m?dia/pico, n?o mediana. ? positivo de tok/s **n?o comprova acelera??o causada pelo ASR**: a baseline do Gemma variou de 38,30 a 49,85 tok/s.

| Condi??o | Gemma tok/s | ? tok/s | Gemma lat?ncia s | ? lat?ncia Gemma | ASR lat?ncia s | ? lat?ncia ASR | CPU m?dia/pico | Amostras CPU |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Gemma sozinho | 40.09 | -0.0% | 6.883 | +0.0% | ? | ? | 61.4% / 72.2% | 19 |
| ASR 4,98 s sozinho | ? | ? | ? | ? | 3.504 | +0.0% | 40.3% / 53.1% | 10 |
| ASR 29,86 s sozinho | ? | ? | ? | ? | 6.952 | +0.0% | 35.5% / 43.0% | 21 |
| Gemma ? ASR 4,98 s | 43.22 | +7.8% | 6.510 | -5.4% | 4.186 | +19.4% | 78.4% / 97.3% | 18 |
| ASR 4,98 s ? Gemma | 43.60 | +8.8% | 6.352 | -7.7% | 4.055 | +15.7% | 73.8% / 90.9% | 21 |
| Gemma ? ASR 29,86 s | 41.23 | +2.8% | 6.656 | -3.3% | 7.861 | +13.1% | 75.4% / 90.7% | 24 |
| ASR 29,86 s ? Gemma | 42.92 | +7.1% | 6.441 | -6.4% | 7.924 | +14.0% | 76.4% / 95.3% | 24 |

O tempo mediano at? o primeiro token foi 0,503 s na baseline; na concorr?ncia, 0,486?0,512 s. O Gemma levou 6,35?6,66 s na mediana concorrente, contra 6,88 s sozinho: sem piora detect?vel neste teste. Tok/s foi medido na gera??o inteira, n?o somente no trecho de sobreposi??o.

## Rodadas individuais e sobreposi??o

Valores na ordem r1/r2/r3, sem aquecimentos.

| Condi??o | Gemma tok/s | Gemma lat?ncia s | ASR lat?ncia s | Sobreposi??o HTTP s |
|---|---|---|---|---|
| Gemma sozinho | 38.297 / 49.846 / 40.089 | 7.162 / 5.599 / 6.883 | ? | ? |
| ASR 4,98 s sozinho | ? | ? | 3.504 / 3.550 / 3.436 | ? |
| ASR 29,86 s sozinho | ? | ? | 6.891 / 6.952 / 6.966 | ? |
| Gemma ? ASR 4,98 s | 43.774 / 41.430 / 43.216 | 6.510 / 6.638 / 6.386 | 4.093 / 4.196 / 4.186 | 4.092 / 4.196 / 4.186 |
| ASR 4,98 s ? Gemma | 43.476 / 43.600 / 43.620 | 6.373 / 6.333 / 6.352 | 4.082 / 4.055 / 4.034 | 3.977 / 3.935 / 3.930 |
| Gemma ? ASR 29,86 s | 40.585 / 43.228 / 41.227 | 6.797 / 6.403 / 6.656 | 7.886 / 7.861 / 7.859 | 6.282 / 5.898 / 6.184 |
| ASR 29,86 s ? Gemma | 42.924 / 40.021 / 43.464 | 6.441 / 6.883 / 6.382 | 7.916 / 8.085 / 7.924 | 6.442 / 6.884 / 6.383 |

## Limites e pr?ximos passos

- O ASR acrescentou aproximadamente 0,55?0,68 s ao ?udio curto e 0,91?0,97 s ao longo. Isso ? aceit?vel para o uso sequencial medido; a prioridade de resposta ? uma decis?o operacional, n?o uma garantia de desempenho.
- N?o foram medidos ASR_THREADS=2/3, fila de v?rias mensagens, ?udios reais/OGG, grava??es de minutos, prefill longo/RAG, ferramentas MCP, mem?ria/VRAM, CPU por processo nem lat?ncia via Telegram/e5.
- Tr?s repeti??es, desktop compartilhado e baseline de Gemma bastante vari?vel: n?o h? intervalo de confian?a nem demonstra??o de aus?ncia de conten??o em qualquer carga. N?o foram examinados logs de produ??o para excluir requisi??es externas. CPU a 1 Hz pode omitir picos menores que um segundo.
- N?o houve mudan?a de c?digo de produ??o. Asser??es do ensaio conferiram 21 rodadas v?lidas, 3 por condi??o, 256 tokens, HTTP 200, transcri??o n?o vazia, m?tricas de CPU e sobreposi??o positiva em todos os 12 pares. Scripts, WAVs e dados brutos locais ficam em `C:/dev/central-ia-midia/.tarefa/carga-asr/` (ignorados pelo Git); n?o cont?m chave nem IP nos resultados.
- Para repetir no mesmo PC, copiar `measure.py`, `summarize.py`, os dois WAVs e `endpoints.json` para outra pasta, sem copiar resultados anteriores; o coletor de CPU acrescenta amostras. Conferir primeiro que `/models` informa `gemma-64k` como `loaded`; executar `python measure.py` e depois `python summarize.py` nessa pasta. O coletor depende de Windows/voz Maria/contador em portugu?s e permiss?es de leitura do token e Get-Counter; n?o ? ferramenta instalada/versionada. O m?todo e as rodadas acima permanecem no Git.
