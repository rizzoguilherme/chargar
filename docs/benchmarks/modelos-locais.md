# Benchmarks de modelos locais e contexto

> **Padrão atual desde 07/11/2026:** Gemma 4 26B, 128K, cache KV K/V q4_0, raciocínio desligado; lançador, OpenCode e Chargar alinhados. Os presets e decisões datados abaixo registram as condições dos ensaios, não substituem o padrão atual. Na medição a 128K: q4 = 35,3 tok/s e 15407 MiB; q8 = 27,8 tok/s e 15995 MiB, uma medição por célula. Ver `../handoffs/HANDOFF-gemma-cpu.md`.

Consolidado em 2026-10-26. São provas pequenas da tarefa agêntica slugify e pontos de
desempenho, não uma comparação estatística. A F3 de engenharia em três tarefas está em
[f3-executores.md](f3-executores.md).

## Hardware e pilha

Fonte: handoff local de 2026-10-26. Ryzen 7 9700X, RTX 5060 Ti 16 GB, 32 GB DDR5-6000
(velocidade efetiva não medida), Windows 11. Pilha ativa: llama-server com GGUF oficial
gpt-oss-20b MXFP4, 64K, KV q8/q8, flash attention, porta 8080; OmniRoute
llamacpp/gpt-oss-64k → local-gptoss-64k → OpenCode. Ollama e llama-server não cabem juntos na
GPU; o llama-server usou cerca de 13,5 GB.

## Execuções agênticas

| Configuração | Resultado e amostra | Fonte | Limitação |
|---|---|---|---|
| Ollama gpt-oss:20b, 32K | slugify: 3/3; 4/4, 7/7 e 7/7 testes próprios; 36, 53 e 24 s | %TEMP%\ocrep\result.txt, cópia em [dados brutos](dados/dados-brutos-modelos-locais-2026-10-21.txt) | Uma tarefa; suites geradas variaram; sem revisão independente |
| Ollama qwen3.5:9b, 128K, raciocínio ligado | 2/3 terminaram; 13/13, timeout 420 s (1 erro), 4/4; 212, >420 e 144 s | Mesmo arquivo bruto | Uma tarefa; 1 timeout em 3 |
| Ollama qwen3.5:9b, 128K, raciocínio desligado | 2/3 terminaram; timeout 420 s (6 falhas), 4/4, 4/4; >420, 370 e 160 s | Mesmo arquivo bruto | Uma tarefa; uma rodada terminada teve 6 testes falhos |
| llama-server direto, gpt-oss 64K, prompt com 49 skills | 3/3; 26, 15 e 14 s; verificação independente passou | Handoff local, “Feito (contexto compartilhado)” | Uma tarefa reconstruída; prompt não idêntico ao do Ollama |
| Mesmo motor, skills negadas | 3/3; 16, 15 e 15 s; verificação independente passou | Mesmo handoff | Uma tarefa; amostra insuficiente para diferença de qualidade |
| Prompt enxuto, sem skills e 4 ferramentas | Teste próprio passou; verificação independente 10/11; 13–62 s, mediana ~18 s | Mesmo handoff | Uma tarefa; falhou a__b → a-b; prompt reconstruído |
| OmniRoute + OpenCode, small_model=local-coding | 3/3; 280, 174 e 109 s | Mesmo handoff | Contenção da GPU; não isola custo da configuração |
| OmniRoute + OpenCode, small_model=local-gptoss-64k | 3/3; 41, 24 e 25 s | Mesmo handoff | Três execuções da mesma tarefa; streaming usado |
| Agente min, prompt mínimo | 0/3 execuções válidas; 2.036 tokens na primeira chamada | Mesmo handoff | Uma tarefa; não criou arquivos e inventou saída do pytest |

Um teste separado do executor free real (gemini-3.5-flash-lite na frente do combo) levou 13 s
e passou 7/7 testes: 1 execução de slugify. Fonte: fechamento de 21/10 registrado no handoff
local. Os testes 64K com skills passaram 3/3 em cada variante. Isso não representa uma classe ampla
de engenharia.

## Contexto, memória e velocidade

| Ponto | Medição | Amostra e fonte | Limitação |
|---|---|---|---|
| Ollama 32K, flash attention + KV q8_0 | gpt-oss:20b em 100% GPU; prefill 2,2 s; 82 tokens/s | 1 medição, handoff de 23/10 | Prompt ~16.386 tokens: 4,4 s e 65 tokens/s; contexto cheio não testado |
| Ollama 48K | prompt ~40K derrubou llama-server com 0xc0000409; voltou a 32K | 1 tentativa, mesmo handoff | 32K–48K não testados |
| llama-server 32K q8/q8 | 70,9 tokens/s; 14,9 GB VRAM | 1 ponto, handoff de 26/10 | VRAM inclui ~1,7 GB do desktop |
| llama-server 64K q8/q8 | 58,3 tokens/s; 15,4 GB | 1 ponto | Margem pequena; ponto prático observado |
| llama-server 64K q8/q4 | 47,7 tokens/s | 1 ponto | Qualidade KV q4 não testada |
| llama-server 64K q4/q4 | 58,2 tokens/s; 15,2 GB | 1 ponto | Qualidade KV q4 não testada |
| llama-server 128K q8/q8 | 39,2 tokens/s; 15,8 GB | 1 ponto | Margem ~0,5 GB; estabilidade sob carga não comprovada |
| llama-server 128K q4/q4 | 40,8 tokens/s; 15,2 GB | 1 ponto | Qualidade KV q4 não testada |
| llama-bench, gpt-oss q8/q8 com FA | prefill 5.566 tokens/s; geração 92,9 tokens/s | 1 medição, handoff de 26/10 | Sintético, não equivale ao fluxo OpenCode |

A tabela de KV foi anotada no handoff; não foi localizado arquivo bruto. A compactação OpenCode
em 64K ainda estava pendente. 128K coube com pouca margem; 64K q8/q8 foi escolhido como ponto
prático.

## Benchmark local de oito tarefas

Fonte: bench-local/saida.txt, lida em modo somente leitura; README descreve 8 tarefas e 3 rodadas
por modelo. planilha_resultados.xlsx é só template (Resumo: zero execuções; Resultados: uma linha
de exemplo). A saída informa 19 execuções anteriores retomadas e não reimpressas; os números são
os agregados do resumo, não reconstrução dos dados por execução.

| Modelo | Aprovação | Testes ok | tok/s médio | TTFT | Ruff médio | VRAM pico | Fonte / limitação |
|---|---:|---:|---:|---:|---:|---:|---|
| devstral-small-2 | 38% | 82% | 17,0 | 2,5 s | 2,8 | 15.871 MiB | saida.txt; até 24 execuções previstas; log parcial após retomada |
| gpt-oss:20b | 79% | 91% | 88,9 | 2,2 s | 0,5 | 15.278 MiB | Mesmo arquivo; até 24; resposta vazia e falhas em tarefas difíceis |
| qwen3-coder:30b | 50% | 85% | 52,3 | 2,6 s | 5,0 | 15.869 MiB | Mesmo arquivo; até 24; violações Ruff |

Agregado de tarefas sintéticas de um arquivo, não representa trabalho em repositório. VRAM inclui
outros processos. Não comparar diretamente com a F3 agêntica.

## F5 e medição de uso do coordenador Codex

Prova f5-adapters-codex-r1, 21/10/2026. Fonte: relatório de fechamento/export da sessão no
registro local de retomada. Janela 19:41:13–20:45:38 UTC.

| Papel | Resultado | Amostra e limitação |
|---|---|---|
| Coordenador Codex | 3.307.261 tokens em 54 turnos: 97.957 entrada, 3.195.776 leitura de cache, 13.528 saída | 1 janela; inclui diagnóstico/correção do leitor, não é benchmark limpo |
| Executor | 30 chamadas, 10 falhas, 0 fallbacks; 121.819 tokens de entrada, 6.621 de saída; gemma4:26b e local-coding | 1 tarefa F5; 4 testes passaram na tentativa 2 e hooks passaram |
| Gateway | 20 respostas 200, 10 respostas 504 | 9 respostas 504 após o último evento do export; atribuição exclusiva não comprovada |

A janela contaminada não permite atribuir o custo à implementação isoladamente. F5 não é
comparável com F3.

## Limitações gerais

- Versões e configurações mudaram; datas, fontes e limites ficam nas tabelas e em f3-executores.md.
- Prompts reais do OpenCode chegaram a 17–20 mil tokens por chamada; acima de 16K o Ollama pode truncar sem aviso. Fonte: handoff de 23/10; o teste de 32K cheio no Ollama foi dispensado: a pilha ativa é o llama-server (decisão do operador, 27/10/2026).
- Pontos de contexto têm uma execução; tarefas agênticas repetem slugify. Amostras pequenas não
  sustentam significância estatística.
- Qualidade KV q4, velocidade efetiva da RAM e tarefas longas não foram medidas. A compactação 64K foi medida numa tarefa sintética com amostra pequena.
- local-gptoss-64k sem streaming respondeu 502 uma vez; em teste posterior (26/10/2026, 1 chamada) respondeu 200 e a causa original não foi investigada.
- GGUF exportado do Ollama não inclui o chat template necessário; a pilha direta usa GGUF oficial.
  Em 48K o Ollama caiu; não recomendar esse ponto.
- A ordem de combos e as configurações globais são do operador e não foram alteradas.

## Prompt do agente build e seleção de small_model

A inspeção do prompt estimou redução de 11.870 para aproximadamente 4.100 tokens. Skills compunham 6.589 tokens do prompt original; ferramentas, 3.182; catálogo, 1.150; harness, 362; instruções AGENTS.md do usuário, cerca de 207; restante, cerca de 170. São estimativas registradas na sessão, e as categorias não fecham exatamente o total por arredondamento.

O perfil enxuto negou skills e quatro ferramentas, reduzindo o prompt em cerca de 7,7 mil tokens. No slugify, a verificação independente passou em 10 de 11 casos; houve uma falha em a__b → a-b. É uma única tarefa e não demonstra equivalência geral. Os nomes das quatro ferramentas não foram preservados no registro.

Também foi identificado que small_model apontava para local-coding, servido pelo Ollama, enquanto model usava llama-server. Isso provocou tentativas concorrentes de carga na GPU; o server.log do Ollama registra 26 eventos Load failed. Com small_model=local-coding, três execuções de slugify levaram 280, 174 e 109 s; usando local-gptoss-64k no mesmo motor do model, levaram 41, 24 e 25 s. A contenção da GPU é a causa operacional registrada; os tempos são compatíveis com ela, mas a amostra não isola causalidade. O extrato dos timestamps e eventos está em [dados/dados-contexto-2026-10-26.txt](dados/dados-contexto-2026-10-26.txt).

## Compactação (64K)

Ambiente: llama-server b11881, gpt-oss-20b MXFP4 (GGUF oficial), contexto 65.536, KV q8/q8, flash attention; OpenCode 2.0.32 (run --standalone) via OmniRoute (combo local-gptoss-64k); agente build com aproximadamente 4,1K tokens de prompt.

Teste: sessão com 36 documentos, cada um com um código sintético SEGREDO-NN-XXXX; 12–13 turnos de aproximadamente 7,5K tokens (texto via stdin); no último turno o modelo lista os 36 códigos. “Recuperados” significa códigos exatamente corretos, de 36. Houve três repetições por variante A/B/C e uma para D.

Variantes (bloco compaction do opencode.json): A = padrão (sem bloco); B = {"auto":true,"prune":true,"reserved":8192}; C = idem com reserved 4096; D = {"auto":false}.

| Variante | Recuperados (de 36) | Média | Compactações | Gatilho (tokens de contexto) | Pico (tokens) |
|---|---|---|---|---|---|
| A padrão | 35, 33, 23 | 30,3 | 2 por execução | ~47,0K e ~47,5K | 47,5K |
| B reserved 8192 | 28, 34, 34 | 32,0 | 1 por execução | ~54,5K | 56,1–56,5K |
| C reserved 4096 | 18, 17, 17 | 17,3 | 1 por execução | ~62,0K | ~62,0K |
| D auto desligado | 0 | 0 | 0 | — | 62K, depois erro |

Primeira metade (códigos 1–18) / segunda metade (19–36): A 18, 17, 6 / 17, 16, 17; B 12, 17, 17 / 16, 17, 17; C 1, 0, 0 / 17, 17, 17.

Fatos:
- D: sem compactação a sessão continuou enviando e o servidor recusou pedidos de 69.455 e 76.994 tokens (provider.invalid-request, 5 erros); nenhum código foi listado.
- C: compactou tarde (~62K) e perdeu quase toda a primeira metade dos códigos; é a pior configuração com compactação.
- A e B não se distinguem com 3 repetições: A varia de 23 a 35 e B de 28 a 34. B compacta 1 vez onde A compacta 2.

Leitura do Claude (além dos números, não verificada): manter auto ligado; reserved 8192 é igual ou um pouco melhor que o padrão e compacta uma vez só; não usar 4096; não desligar. O operador aplicou reserved 8192 no opencode.json global em 26/10/2026. Esta atualização apenas registra a decisão.

Limites: uma tarefa sintética (leitura e recitação de códigos exatos, não qualidade de código), um modelo, uma máquina; 3 repetições por variante A/B/C e 1 para D; a variação entre repetições é grande. O extrato bruto por execução está em [dados/dados-compactacao-64k-2026-10-26.txt](dados/dados-compactacao-64k-2026-10-26.txt).

## KV q4 e 128K (26/10/2026)

Mesma pilha e mesmo teste dos códigos SEGREDO da seção anterior (OpenCode run --standalone direto no llama-server, compaction reserved 8192, 3 repetições por linha). Amostras pequenas; o teste mede memorização de códigos soltos, não qualidade de código.

| Configuração | Recuperados por repetição | Média | Observação |
|---|---|---|---|
| 64K, KV q8/q8 (variante B acima) | 28, 34, 34 de 36 | 32,0 | ~58 tok/s |
| 64K, KV q4/q4 | 19, 20, 33 de 36 | 24,0 | ~60 tok/s; VRAM 14,3 GB contra 14,5 GB; sem ganho que compense |
| 128K, KV q8/q8, 40 documentos (pico ~103K, sem compactação) | 40, 28, 40 de 40 | 36,0 | Uma repetição perdeu 12 dos últimos 20 códigos; causa não investigada |
| 128K, KV q8/q8, 64 documentos (pico ~116K, 1 compactação) | 0, 24, 22 de 64 | 15,3 | Metade inicial (1–32): 0 nas três; a repetição com 0 escreveu "?" em todas as linhas |

Fatos: a 128K a VRAM chegou a 15,4 GB em 16 GB; a compactação disparou em ~116,4K tokens nas três repetições. O servidor mantém o alias gpt-oss-64k nos dois tamanhos porque é o nome que o combo do OmniRoute envia; o OpenCode ganhou o modelo local-gptoss-128k (contexto 131072) apontando para o mesmo combo. Lançadores: llama (64K) e llama128 (128K).

Leitura do Claude (não verificada): usar 128K só em sessões que cabem em ~100K sem compactar; para sessões longas o 64K compactou melhor. KV q4 descartado. Um reserved maior a 128K não foi testado.

## Outros modelos no llama.cpp b11881 (26/10/2026)

Carregaram e responderam a um pedido de slugify (1 resposta cada, não é benchmark): Qwen3-Coder-30B-A3B Q4_K_M (unsloth) com --n-cpu-moe 24, 64K, KV q8: 14,7 GB de VRAM, ~46 tok/s, código correto. Qwen3.5-4B Q4_K_M (unsloth), 128K, KV q8: 7,6 GB, ~106 tok/s; com raciocínio ligado gastou 4.000 tokens sem chegar à resposta, com enable_thinking false respondeu em 260 tokens e o código tinha um bug (isalpha apagava espaços e números). Resultados do benchmark de 8 tarefas nesses modelos: ver seção seguinte quando existir.


## Benchmark de oito tarefas nos modelos novos e divisão GPU/CPU (26–27/10/2026)

Mesmo benchmark de oito tarefas (`bench-local/`), contexto 32K, KV q8/q8, llama.cpp b11881, 3 rodadas por modelo (24 execuções), exceto onde indicado. "Pensando" usa a amostragem dos cards oficiais do Hugging Face (Qwen: temp 0,6, top_p 0,95, top_k 20; Gemma 4: temp 1,0, top_p 0,95, top_k 64, `enable_thinking`); "sem pensar" dos Qwen usou temp 0,2, fora do card. Limite de 16.384 tokens por resposta.

| Modelo | Config | Aprovação | Testes ok | tok/s | Ruff médio |
|---|---|---|---|---|---|
| Gemma 4 26B-A4B | pensando | 96% (23/24) | 99% | 57 | 0,75 |
| Gemma 4 26B-A4B | sem pensar | 88% (21/24) | 98% | 56 | 1,25 |
| gpt-oss-20b | padrão | 83% | 95% | 113 | 0,75 |
| Qwen3.6-35B-A3B | pensando | 75% | 86% | 52 | 0,62 |
| Qwen3.6-35B-A3B | sem pensar | 50% | 81% | 52 | 1,25 |
| Qwen3-Coder-30B-A3B | sem pensar | 33% | 83% | 52 | 5,1 |
| Qwen3.5-9B | pensando | 33% | 57% | 66 | 1,6 |
| Qwen3.5-9B | sem pensar | 8% | 62% | 69 | 1,7 |
| Qwen3.5-4B | pensando | 17% | 55% | 105 | 3,5 |
| Qwen3.5-4B | sem pensar | 17% | 56% | 107 | 2,3 |

O Qwen3.6 pensando teve 3 respostas vazias (estouro dos 16.384 tokens); o Gemma pensando, nenhuma. O Gemma sem pensar só foi comparado em modo explícito (`enable_thinking` false): o padrão do modelo já é desligado, e a primeira rodada sem controlar o modo deu respostas vazias.

### Divisão real GPU/CPU

Medida com `-lv 5` no log de carga (placa de 16 GiB; pesos dos especialistas marcados "overridden to CUDA_Host" por `--n-cpu-moe`). As camadas de atenção, o KV e os buffers de computação ficam na GPU nos quatro; só os especialistas das primeiras N camadas vão para a RAM.

| Modelo | `--n-cpu-moe` | Pesos na GPU | Pesos na CPU | Na GPU | VRAM total em uso* |
|---|---|---|---|---|---|
| gpt-oss-20b | — | 10,7 GiB | 0,6 GiB (embeddings) | 95% | 12,9 GiB |
| Gemma 4 26B | 8 | 12,2 GiB | 3,5 GiB | 78% | 15,2 GiB |
| Qwen3-Coder-30B | 24 | 8,9 GiB | 8,2 GiB | 52% | 12,5 GiB |
| Qwen3.6-35B | 28 | 7,4 GiB | 12,7 GiB | 36% | 10,1 GiB |

*Medido com nvidia-smi, inclui ~1,7 GiB do desktop do Windows.

### Menos especialistas na CPU (1 rodada, só para velocidade)

| Modelo | `--n-cpu-moe` | tok/s | VRAM pico | Aprovação (1 rodada) |
|---|---|---|---|---|
| Qwen3.6-35B pensando | 28 → 21 | 52 → 58 (+12%) | 11,9 → 14,2 GiB | 4/8 |
| Qwen3-Coder-30B | 24 → 19 | 52 → 61 (+17%) | 13,1 → 15,0 GiB | 3/8 |

Limites: 24 execuções por configuração, uma rodada nas linhas de `--n-cpu-moe` menor (a aprovação delas não é comparável com as de 3 rodadas); o gpt-oss foi customizado e testado antes dos demais, então a comparação não é totalmente justa; as tarefas e o critério são os do próprio repositório. Leitura do Claude (não verificada): o Gemma 4 pensando é o melhor em qualidade, o gpt-oss o melhor em velocidade; o Coder com `--n-cpu-moe` 19 fica com ~1 GiB de folga, abaixo do que eu queria.

## Flash Attention e KV cache nos finalistas (27/10/2026)

Medição de velocidade e VRAM, sem benchmark de código: contexto 32K, llama.cpp b11881, servidor no Tailscale, uma medição por célula (sem repetição). Texto curto: 384 tokens gerados. Prompt longo: tokens aleatórios, 16K no gpt-oss e 27,7K no Gemma e no Qwen3.6 (tokenizadores diferentes, então a leitura de prompt só é comparável dentro de cada modelo). `--n-cpu-moe` 8 no Gemma 4 e 21 no Qwen3.6. VRAM em GiB, total da placa, inclui ~1,7 GiB do desktop.

| Modelo | FA | KV | VRAM | Geração (tok/s) | Leitura de prompt (tok/s) | Geração com contexto cheio |
|---|---|---|---|---|---|---|
| gpt-oss-20b | on | f16 | 13,8 | 123 | 5.359 | 110 |
| gpt-oss-20b | on | q8 | 13,5 | 122 | 5.277 | 99 |
| gpt-oss-20b | on | q4 | 13,2 | 123 | 5.253 | 100 |
| gpt-oss-20b | off | f16 | 15,4 | 112 | 337 | 89 |
| Gemma 4 26B | on | f16 | 14,7 | 64 | 1.469 | 53 |
| Gemma 4 26B | on | q8 | 14,6 | 58 | 1.438 | 46 |
| Gemma 4 26B | on | q4 | 14,2 | 61 | 1.451 | 48 |
| Gemma 4 26B | off | f16 | 15,5 | 42 | 117 | 32 |
| Qwen3.6-35B | on | f16 | 12,8 | 44 | 487 | 51 |
| Qwen3.6-35B | on | q8 | 12,5 | 43 | 484 | 50 |
| Qwen3.6-35B | on | q4 | 12,4 | 51 | 500 | 46 |
| Qwen3.6-35B | off | f16 | 14,1 | 51 | 469 | 46 |

Com Flash Attention desligado, KV q8 e q4 não subiram nos três modelos (o V quantizado exige FA).

Fatos: FA desligado reduz a leitura de prompt 12 a 16 vezes no gpt-oss e no Gemma e usa ~1,5 GiB a mais de VRAM; no Qwen3.6 quase não muda. f16 contra q8 empata em velocidade, com +0,1 a 0,3 GiB. O Qwen3.6 gerou mais rápido com q4 e com FA desligado do que com f16; uma medição só, não repetida.

Limites: qualidade de código com f16 não foi testada (só q8 contra q4 no gpt-oss, seção anterior). Qwen3-Coder e Qwen3.5 não entraram nesta medição. Leitura do Claude (não verificada): manter FA ligado e KV q8; f16 só se a qualidade pedir.

## KV cache em 64K e 128K nos finalistas (27/10/2026)

Mesma medição da seção anterior (velocidade e VRAM, sem benchmark de código), agora com Flash Attention ligado e o prompt preenchendo ~70% do contexto: 45,5K tokens a 64K e 91K a 128K no gpt-oss; 45,9K e 91,7K no Gemma e no Qwen3.6. Uma medição por célula, sem repetição. VRAM em GiB (total da placa, inclui ~1,7 GiB do desktop); velocidade em tok/s de geração com o contexto cheio.

| Modelo | Contexto | f16 | q8 | q4 |
|---|---|---|---|---|
| gpt-oss-20b | 64K | 89 / 13,7 | 73 / 13,2 | 66 / 12,7 |
| gpt-oss-20b | 128K | 68 / 15,1 | 54 / 13,9 | 52 / 13,4 |
| Gemma 4 26B | 64K | 23 / 15,4 | 43 / 15,1 | 44 / 14,7 |
| Gemma 4 26B | 128K | sem resultado / 15,5 | 28 / 15,6 | 35 / 15,0 |
| Qwen3.6-35B | 64K | 51 / 13,7 | 48 / 13,2 | 47 / 12,8 |
| Qwen3.6-35B | 128K | 46 / 15,4 | 35 / 14,4 | 37 / 14,0 |

Fatos: a velocidade de geração em texto curto fica igual entre os tipos de KV (gpt-oss ~125 tok/s). Com contexto cheio, o gpt-oss com f16 gera 22% (64K) e 26% (128K) mais rápido que com q8. No Gemma, f16 a 64K gerou 23 tok/s com leitura de prompt de 120 tok/s (contra 1.354 com q8), com a VRAM em 15,4 GiB; a 128K com f16 o servidor subiu mas o teste não devolveu números. O Gemma a 128K com q8 chegou a 15,6 GiB. No Qwen3.6 as diferenças são pequenas e inconsistentes (f16 a 128K: 46; q8: 35; q4: 37).

Decisão no lançador (`start-llama.ps1`): KV f16 a 64K e q8 a 128K no gpt-oss. Isso substitui o q8 a 64K das seções anteriores, que foi decidido só com a comparação q8 contra q4 de qualidade. Limites: a qualidade das respostas com f16 não foi medida; as diferenças pequenas (Qwen3.6) estão dentro do ruído de uma medição.

## Qualidade do gpt-oss com KV f16 a 64K (27/10/2026)

Benchmark concluído às 03:17: oito tarefas, três rodadas, 24 execuções. Fontes locais: `%TEMP%\bench-llama\gpt-oss-f16\resumo.csv`, `resultados.csv`, respostas em `brutos/` e log `%TEMP%\bench-llama\gpt-oss-f16.log`. As oito soluções de referência passaram na calibração, sem ocorrências Ruff.

| Configuração | Aprovação | Média de testes ok | Geração (tok/s) | Ruff médio |
|---|---|---|---|---|
| Linha de base, KV q8, 32K | 83% | 95% | 113 | 0,75 |
| KV f16, 64K | 95,83% (23/24) | 99,82% | 120,01 | 0,50 |

A única execução reprovada foi `t01_moeda_brl`, rodada 2, com 22/23 testes. Todas as demais passaram nos testes; aprovação não significa ausência de ocorrências Ruff. TTFT médio: 0,141 s; pico registrado de VRAM: 15.076 MiB.

Contra os valores arredondados da linha de base, a aprovação aumentou aproximadamente 12,8 pontos percentuais, a média de testes 4,8 pontos e a geração 6,2%; Ruff caiu 0,25 ocorrência por execução. Isso mede qualidade nas tarefas curtas do benchmark, não qualidade com contexto cheio. O ganho de 22% com contexto cheio da seção anterior é outra medição.

Limites: três repetições por tarefa ainda são uma amostra pequena; contexto e KV mudaram juntos, e as medições ocorreram em momentos diferentes. Não se pode atribuir a melhora só ao f16 nem concluir superioridade geral. Uma execução por ponto nos ensaios anteriores de velocidade tampouco prova ganho estável. Esta seção preenche a pendência de qualidade com f16, sem alterar o lançador.

## Tempo de troca de modelo no llama-server (27/10/2026)

Três ciclos gpt-oss-20b (64K, KV f16) ↔ Gemma 4 26B (64K, KV q8, `--n-cpu-moe` 8), em `<IP-PC>:8080`: parar o processo, subir o outro e esperar `/health` ok.

| Troca | Tempos | Média |
|---|---|---|
| gpt-oss → Gemma 4 | 14,9 / 13,1 / 12,6 s | ~13 s |
| Gemma 4 → gpt-oss | 9,6 / 9,6 / 9,6 s | ~10 s |

Limites: arquivos já no cache de páginas da RAM (a primeira carga depois de um boot é bem mais lenta); não inclui o primeiro prompt, que chega com cache de KV frio; 3 ciclos por sentido. Leitura do Claude (não verificada): a troca é barata o bastante para o Gemma 4 ser uma opção sob demanda, não um modelo fixo.

## Qualidade do KV isolada e contexto longo (27/10/2026, parcial)

### gpt-oss-20b, 32K, só o KV muda (3 rodadas de 8 tarefas, mesmo benchmark)

| KV | Aprovação | Testes ok | tok/s | Ruff médio |
|---|---|---|---|---|
| q8 | 83% (20/24) | 97% | 115 | 0,38 |
| f16 | 67% (16/24) | 88% | 121 | 0,77 |

Com o resultado anterior (q8 a 32K: 83%; f16 a 64K: 96%) o mesmo modelo deu 67%, 83% e 96% em três baterias de 24 execuções. Fato: a variação entre baterias é de ~30 pontos. Leitura do Claude (não verificada): o 96% a 64K não prova que f16 melhora a qualidade (a bateria isolada a 32K deu o contrário, 67% contra 83%), e a diferença pode ser o contexto, ruído ou ambos. A recomendação de f16 a 64K continua baseada só em velocidade com contexto cheio (+22%), não em qualidade.

### Memória em contexto longo (40 documentos a 64K, 80 a 128K, um código por documento, pede os códigos de volta; prompt ~70% do contexto; Gemma e Qwen com raciocínio desligado, gpt-oss com `reasoning_effort` low; 6 sementes por célula)

Acertos por semente (1 a 6):

| Modelo | Contexto | KV | Acertos por semente | Mínimo |
|---|---|---|---|---|
| Qwen3.6-35B | 64K | q8 | 40, 40, 40, 40, 40, 40 | 40/40 |
| Qwen3.6-35B | 128K | q8 | 80, 80, 80, 80, 80, 80 | 80/80 |
| Gemma 4 26B | 64K | q8 | 40, 40, 40, 40, 40, 40 | 40/40 |
| Gemma 4 26B | 128K | q4 | 79, 80, 80, 80, 80, 80 | 79/80 |
| Gemma 4 26B | 128K | q8 | 80, 80, 80, 80 (4 sementes) | 80/80 |
| gpt-oss-20b | 64K | f16 | 40, 40, 34, 12, 40, 35 | **12/40** |
| gpt-oss-20b | 128K | q8 | **0**, 71, 56, 72, 64, 65 | **0/80** |

Fatos: o Qwen e o Gemma acertaram tudo ou quase tudo em 16 de 16 execuções a 128K, e o KV q4 não diferiu do q8 no Gemma. O gpt-oss falhou nos dois tamanhos; as sementes 1 e 2 a 128K repetiram o resultado da primeira rodada (0 e 71), ou seja, a resposta é determinística com temperatura 0. A 64K, que parecia sem falhas com 2 sementes (40/40 e 40/40), deu 12/40 na semente 4.

#### Por que o gpt-oss falha (resposta bruta das execuções)

Fato (resposta bruta salva em `%TEMP%ench-llama
ecall-bruto`): o 0/80 não é falha do parser. A semente 1 a 128K terminou com `finish_reason: stop` e a resposta foi uma recusa de 81 caracteres: "Desculpe, mas não consigo gerar a lista completa de códigos de acesso solicitada." Nas outras sementes a lista veio incompleta. A semente 4 a 64K repetiu códigos já listados (o item 13 saiu igual ao 3).

Leitura do Claude (nenhuma causa foi provada): no raciocínio interno o modelo extrai os códigos, mas se confunde com códigos parecidos ("Wait doc 22 code...", "I'm confused") e desiste ("due to time, maybe we cannot parse all"); a recusa da semente 1 parece vir dessa desistência. Pode ser limite do modelo com listas longas de itens parecidos, e o esforço de raciocínio `low` pode agravar. Isso foi testado com variantes de esforço de raciocínio e de prompt, nas células que falharam (sementes 1, 3, 4, 5 a 128K e 3, 4, 6 a 64K; 3 a 4 execuções por célula, sem significância estatística; `max_tokens` fixo em 6000):

| Variante | 128K (acertos de 80) | 64K (acertos de 40) |
|---|---|---|
| low (base) | 0, 56, 72, 64 | 34, 12, 35 |
| medium | 0, 69, 30, 69 | 36, 33, 37 |
| high | 26, 0, 70, 0 | 0, 0, 0 |
| low + sufixo no prompt ("copie cada código exatamente... comece a responder já, sem conferir duas vezes") | 72, 68, 58, 68 | 32, 28, 31 |

Fatos: com `high`, a resposta foi cortada por `finish_reason: length` em 3 de 4 execuções a 128K e nas 3 a 64K (o raciocínio consumiu os 6000 tokens antes de responder); esses zeros são limite do teste, não prova de que o modelo erra. Com `medium`, a semente 1 a 128K também foi cortada (6000 tokens) e a semente 4 deu 30/80. O sufixo no prompt eliminou o zero da semente 1 (0 para 72) e o outlier de 12/40 a 64K (12 para 28), sem recusas. Nenhuma variante chegou perto do Gemma e do Qwen (80/80 em todas as execuções); a melhor célula do gpt-oss ficou entre 58 e 72 de 80 a 128K.

Leitura do Claude (não provada): a recusa e o colapso parecem sensíveis ao prompt e ao orçamento de raciocínio, e mais raciocínio não ajuda; o gpt-oss continua pior que os outros dois nesse teste mesmo na melhor variante. Para usá-lo a 128K sem recusas, o sufixo reduz o risco, mas não o iguala.

### Visão (OCR de 32 imagens, KV q8, contexto 16K, raciocínio desligado)

Critério do conjunto: grupos A e B com 95% ou mais de acerto exato e nenhum item inventado. Os dois modelos foram aprovados.

| Grupo | Qwen3.6-35B | Gemma 4 26B |
|---|---|---|
| A (10 imagens, 70 itens) | 70/70 | 70/70 |
| B (8 imagens, 220 itens) | 220/220 | 220/220 |
| D (8 imagens, 152 itens) | 152/152 | 151/152, 1 item inventado |
| C (6 imagens, sem itens) | CER 0,0 | CER 0,0 |

Limite: um só conjunto de 32 imagens, uma execução por modelo.

### Gemma 4 a 128K e a queda da fila

O Gemma 4 a 128K (KV q4, `--n-cpu-moe 10`, 94,4 mil tokens de prompt) acertou 79/80 e 80/80, sem resposta vazia. Fato: o gpt-oss no mesmo tamanho deu 0/80 e 71/80. A primeira tentativa, dentro de uma sessão do Claude Code, foi encerrada às 04:25 (não 04:23) com o servidor gerando a 34 tok/s: o Claude Code matou a tarefa em segundo plano e o `llama-server`, filho dela, por "pouca memória no sistema". Rodando fora dessa sessão, com monitor a cada 30 s, a RAM livre ficou em 0,5 a 0,7 GB durante o teste todo e a VRAM em ~15,4 GB: a máquina opera no limite a 128K com o Gemma. A causa da queda é inferida da notificação do Claude Code, não de uma medição da RAM naquele momento.

### Distratores e dois saltos a 128K (27/10/2026)

Teste novo (`recall_distratores.py`): 80 documentos com um código cada, prompt ~70% do contexto, metade dos documentos com um RASCUNHO inválido de código parecido; pergunta-se um documento por vez (5 diretas em posições de 10% a 90% e 3 de dois saltos, em que o documento A diz "o mesmo do documento B"). 3 sementes por modelo, mesmo servidor e KV q8 das seções anteriores, raciocínio desligado no Gemma e no Qwen e `low` no gpt-oss.

| Modelo | Diretas (de 5), sementes 1/2/3 | Dois saltos (de 3), sementes 1/2/3 |
|---|---|---|
| Gemma 4 26B | 4, 4, 5 | 0, 0, 0 |
| Qwen3.6-35B | 5, 5, 5 | 0, 1, 2 |
| gpt-oss-20b | 3, 4, 4 | 3, 3, 1 |

Fatos: nenhuma resposta do Gemma e do Qwen caiu no rascunho inválido (a classe "distrator" ficou zerada nesses dois). O gpt-oss acertou os dois saltos em 7 de 9 perguntas, o que mostra que o teste é solúvel; o Gemma errou os 9.

Respostas brutas do Gemma nos dois saltos (rodada de diagnóstico, 2 sementes, mesmo servidor a 128K q8; `RECALL_DUMP`): nenhuma foi o código-alvo. Doc 16 (remete ao 24): nas duas sementes devolveu a própria frase "o código de acesso do documento 16 é o mesmo do documento 24", sem resolver. Doc 40 (remete ao 48): devolveu o código do documento 4 nas duas sementes. Doc 64 (remete ao 72): devolveu o código do documento 24 nas duas sementes. Conferido regenerando as sementes: esses códigos são dos documentos 4 e 24, não rascunhos. Leitura do Claude (não verificada): o Gemma não segue a referência e acaba pegando o código de um documento de número parecido (40→4, 64→24); parece falha de localizar o número, não de raciocínio. Só 2 sementes e 6 respostas, sem teste de hipótese.

### Qualidade de código com o contexto cheio (27/10/2026)

As 8 tarefas do `bench.py` (2 rodadas) com ~90 mil tokens de texto irrelevante no prompt de sistema, contexto de 128K (`bench_ctx_cheio.py`, que não altera o `bench.py`). Uma só rodada de 16 execuções por modelo.

| Modelo | Aprovadas | Testes ok | Ruff médio | tok/s | Tempo médio | VRAM pico |
|---|---|---|---|---|---|---|
| Gemma 4 26B | 15/16 (94%) | 221/236 (94%) | 0,94 | 32,9 | 45 s | 15,9 GB |
| Qwen3.6-35B | 12/16 (75%) | 206/236 (87%) | 1,44 | 41,8 | 46 s | 14,8 GB |
| gpt-oss-20b | 10/16 (62%) | 190/236 (81%) | 0,85 | 51,3 | 87 s | 15,0 GB |

Fatos: a única falha do Gemma foi um erro de sintaxe na t03 (rodada 1). O Qwen falhou a t01 nas duas rodadas (os motivos não foram examinados). O gpt-oss teve 3 respostas vazias (t06 nas duas rodadas e t08 na rodada 1) e um erro de sintaxe. Comparação com as baterias sem enchimento (seção "Benchmark de oito tarefas"): Gemma 96% (pensando) e 87,5% (sem), Qwen 75%, gpt-oss entre 67% e 96%; não houve queda evidente de qualidade com o enchimento no Gemma e no Qwen. A velocidade caiu (Gemma ~57 para 33 tok/s, Qwen ~52 para 42, gpt-oss ~112 a 121 para 51), mas mudaram também contexto, KV e `--n-cpu-moe`, então não é comparação limpa. Limites: 16 execuções por modelo; o ruído entre baterias do gpt-oss já chegou a ~30 pontos.

### Memória do sistema a 128K

RAM livre mínima durante cada bloco da fila (monitor a cada 30 s, janelas estimadas por horário, fronteiras aproximadas): Gemma 0,6 GB, Qwen 0,3 GB, gpt-oss 3,5 GB. VRAM máxima: Gemma 15,9 GB, Qwen 15,9 GB, gpt-oss 15,0 GB. O Gemma e o Qwen a 128K ficam no limite de memória do PC (`--n-cpu-moe` 10 e 21); o gpt-oss sobra.

### Código a 64K com KV f16, sem enchimento (27/10/2026)

Configuração de produção (64K, KV f16), 3 rodadas das 8 tarefas por célula (24 execuções), sem texto de enchimento, Gemma e Qwen com raciocínio desligado e ligado. Fila `fila-diag64`, fora da sessão do Claude Code.

| Modelo | Raciocínio | Aprovadas | tok/s | TTFT | Ruff médio | Erros |
|---|---|---|---|---|---|---|
| Gemma 4 26B | desligado | 23/24 (96%) | 59 | 0,8 s | 0,8 | 0 |
| Gemma 4 26B | ligado | 22/24 (92%) | 55 | 0,7 s | 0,7 | 1 resposta vazia |
| Qwen3.6-35B | desligado | 18/24 (75%) | 59 | 1,2 s | 1,1 | 1 (testes passaram de 60 s) |
| Qwen3.6-35B | ligado | 15/24 (62,5%) | 59 | 0,7 s | 0,2 | 6 respostas vazias |
| gpt-oss-20b | `reasoning_effort` low | 16/24 (67%) | 118 | 0,1 s | 0,7 | 0 |

O gpt-oss rodou depois, no servidor de produção (alias `gpt-oss-64k`, 64K f16, sem `--n-cpu-moe`), com o bot usando o mesmo servidor, mesmos parâmetros do `bench.py` (3 rodadas, temperatura 0,2, 16384 tokens). Passou 96% dos testes individuais, mas só 67% das execuções inteiras; falhou a t01 (0/3) e teve 1/3 na t04 e na t07. É 2 a 3 vezes mais rápido que os outros dois e foi o único sem nenhum erro de execução, mas fica 29 pontos abaixo do Gemma desligado (96%) e 8 abaixo do Qwen desligado (75%). Uma bateria só, 24 execuções: o ruído do gpt-oss entre baterias já chegou a ~30 pontos.

Fatos: o Qwen não passou nenhuma vez a t03 (dias úteis) nos dois modos (0/3 e 0/3); com raciocínio ligado perdeu também a t01 e a t07 (1/3 cada), e as 6 respostas vazias coincidem com o estouro de tokens visto a 32K (o motivo de cada uma não foi examinado aqui). O Gemma errou só a t03 (desligado) e a t01 e a t03 (ligado). Comparação com 32K q8 (seção "Benchmark de oito tarefas"): Gemma sem pensar 88% para 96%, pensando 96% para 92% (1 a 2 execuções, dentro do ruído); Qwen sem pensar 50% para 75%; Qwen pensando 75% para 62,5%. Mudaram o contexto e o KV (q8 para f16), então não é comparação limpa. A velocidade é a mesma nos dois modelos (55 a 59 tok/s). Limites: 24 execuções por célula, tarefas e rodadas misturadas.

### Resumo dos três finalistas (leitura do Claude, não verificada em produção)

| | Memória 128K (6 sementes) | Código com contexto cheio | Distratores diretas / 2 saltos | RAM livre mín. | Visão (OCR) |
|---|---|---|---|---|---|
| Gemma 4 26B | 79–80/80 | 94% | 4–5/5, 0/3 | 0,6 GB | 99,3% (1 item inventado) |
| Qwen3.6-35B | 80/80 | 75% | 5/5, 0–2/3 | 0,3 GB | 100% |
| gpt-oss-20b | 0–72/80 | 62% | 3–4/5, 1–3/3 | 3,5 GB | sem visão testada |

Nenhum modelo vence em tudo: o Gemma lidera em código e fica perto do Qwen na memória; o Qwen é o melhor em visão e memória, mas o mais apertado em RAM; o gpt-oss é o mais leve e o mais rápido por token, mas o único que recusa e colapsa em listas longas.

### O que não foi medido

Hipótese da falha do Gemma nos dois saltos (confusão de número de documento; só 2 sementes); motivos das falhas do Qwen na t01; ruído entre baterias com mais de 2 rodadas; teste de código com contexto cheio em mais de uma bateria; comparação limpa de velocidade (mesmo KV e `--n-cpu-moe` com e sem enchimento). Limites: 3 sementes nos distratores e 2 rodadas no código.
