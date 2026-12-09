# Código, API e small_model — consulta em 26/10/2026

## Quais agentes locais merecem triagem?

### Takeaway

Nenhum ganho de qualidade ou velocidade sobre o gpt-oss-20b atual foi comprovado. Ministral 3 3B é alternativa plausível a 128K; 8B só passa no orçamento de memória a 64K. Qwen3.5-4B é exploração de contexto, com prioridade baixa após o insucesso local do 9B. São novos para a Central, não necessariamente lançamentos recentes.

### Cited Findings

- **Ministral-3-3B-Instruct-2512**: versão dezembro/2025; 3,4B texto + 0,4B visão, checkpoint FP8, contexto anunciado 256K, chamadas de funções e JSON, português, Apache-2.0 com uso comercial. O contexto é configurado em 262.144, com YaRN fator 16/origem 16.384; não chamar de 256K sem extensão de posições. [Card oficial](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512), [config](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512/blob/main/config.json).
- **Ministral-3-8B-Instruct-2512**: versão dezembro/2025; 8,4B texto + 0,4B visão, FP8, funções/JSON, português e Apache-2.0 comercial. Mesma janela configurada de 262.144, com YaRN/origem 16.384. Não transferir os resultados do checkpoint Reasoning para o Instruct. [Card](https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512), [config](https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512/raw/main/config.json).
- Windows: existem [GGUF oficial 3B](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512-GGUF) e [GGUF oficial 8B](https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512-GGUF), com exemplos de llama.cpp. [Ollama](https://ollama.com/library/ministral-3) publica `ministral-3:3b` (3,0 GB arquivo) e `ministral-3:8b` (6,0 GB arquivo), visão/ferramentas, requisito mínimo 0.13.1. Arquivo não equivale à VRAM em contexto longo. O 0.40.11 informado no handoff supera esse mínimo; não comprova execução neste driver.
- **Qwen3.5-4B**: Apache-2.0; funções suportadas e contexto configurado 262.144. Config híbrida: 32 camadas, apenas oito com atenção completa; quatro KV heads e dimensão 256. [Card](https://huggingface.co/Qwen/Qwen3.5-4B), [config](https://huggingface.co/Qwen/Qwen3.5-4B/raw/main/config.json). [Ollama](https://ollama.com/library/qwen3.5) oferece `qwen3.5:4b`. Data exata de lançamento não encontrada nas páginas abertas; família já publicada em 2026.

### Inferences

Todas as contas abaixo são **estimativas minhas**, não medições. Unidade GiB; alvo uma sequência, só texto. Fórmula KV q8_0: `2 × camadas de atenção completa × KV_heads × head_dim × tokens × (34/32) / 2^30`. O fator 34/32 inclui escala dos blocos q8_0; não é exatamente um byte/token/elemento. Total adiciona pesos Q4_K_M propostos, buffers/estado e cerca de 1,7 GiB de desktop informado no handoff. Cabe apenas com o gpt-oss descarregado, decisão posterior do operador.

| Candidato | Alvo | KV q8_0 calculado | Total estimado incluindo desktop | Velocidade estimada, geração após prompt cheio |
|---|---:|---:|---:|---|
| Ministral 3 3B Instruct 2512, Q4_K_M | 128K | 6,91 GiB (26 camadas, 8 heads, d128) | 11–14 GiB | 15–45 tok/s, confiança baixa |
| Ministral 3 8B Instruct 2512, Q4_K_M | 64K | 4,52 GiB (34 camadas, 8 heads, d128) | 12–15 GiB | 15–40 tok/s, confiança baixa |
| Ministral 3 8B Instruct 2512, Q4_K_M | 128K | 9,03 GiB | 17–20 GiB: rejeitado neste alvo | Não cabe integralmente; não estimar CPU offload |
| Qwen3.5-4B, Q4_K_M | 128K | 2,125 GiB de atenção completa, mais estado recorrente | 7–10 GiB | 20–60 tok/s, confiança baixa |

As faixas de velocidade são apenas orçamento de teste, extrapolação conservadora por tamanho de pesos/KV e baseline; arquitetura, kernels e prefill impedem uma previsão confiável. Não são benchmark, nem justificam troca do gpt-oss (58 tok/s a 64K e 39 a 128K segundo handoff). Os 256K anunciados não demonstram recuperação de requisitos ou sucesso de edição nessa extensão; contexto útil inicialmente 64K/128K sob avaliação, nunca validado aqui.

Ordem sugerida: Ministral 3B a 64K e depois 128K em llama.cpp isolado; Ministral 8B a 64K; Qwen4B somente se houver interesse específico em mais contexto. Medir VRAM máxima, prefill, tok/s, tool_calls válidas, edição real, testes independentes e recuperação de fatos no início/meio/fim de prompts. Manter streaming e template oficial. Não reduzir especificação para obter título/resultado bonito.

### Gaps

- Suporte **exato no b11881 não comprovado**: a página do código nessa tag não foi acessível. As páginas documentam suporte atual em llama.cpp; não indicam versão mínima nem comprovam tool parser com OpenCode. Se falhar, investigar release/changelog antes de propor atualização; nada atualizado nesta pesquisa. [Releases oficiais](https://github.com/ggml-org/llama.cpp/releases).
- Não encontrei benchmark primário da RTX 5060 Ti 16 GB com estes modelos/contextos/KV. Não há teste local nem validação da qualidade da quantização.
- Não presumir que Qwen4B corrige a lentidão/erros do Qwen9B já observado. Permanecem descartados para repetir agora os modelos enumerados no handoff: Qwen3.5:9b para código, Qwen3-Coder30B, Gemma4 26B, Ornith, Devstral Small2 e Qwen3:8b. Falhas de outro runtime/contexto não demonstram que um modelo menor ou outra arquitetura nunca funcione.

## Quais APIs gratuitas ou baratas usar?

### Takeaway

Gemini gratuito serve só tarefas `publica`; em plano pago, o compromisso de não usar conteúdo para melhorar produtos permite avaliar `interna` segundo as regras da Central, sem abolir retenção. DeepSeek é candidato barato novo na versão 1017, mas fica restrito a `publica` enquanto não houver compromisso contratual de não treinamento confirmado para o endpoint escolhido.

### Cited Findings

| Nome exato e versão | Contexto publicado / saída máxima | Ferramentas | Preço padrão USD/1M tokens em 26/10/2026 |
|---|---|---|---|
| `gemini-3.5-flash-lite`, estável, atualização julho/2026 | 1.048.576 entrada / 65.536 saída | Sim | Grátis com cotas; pago entrada 0,30 / saída 2,50 |
| `gemini-3.8-flash`, estável, atualização setembro/2026 | 1.048.576 entrada / 65.536 saída | Sim | Grátis com cotas; pago entrada 0,75 / saída 3,75 até 31/12/2026; 1,50 / 7,50 depois |
| `deepseek-flash`, servido por **DeepSeek-V4.1-Flash-1017** | 1M contexto / até 384K saída | Sim | Pago; cache miss entrada 0,15 fora pico ou 0,30 pico; saída 0,60 fora pico ou 1,20 pico; cache hit 0,003/0,006 |

Números **verificados em fontes primárias**, não medições da Central: [Gemini Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite), [Gemini Flash](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash), [preços Gemini](https://ai.google.dev/gemini-api/docs/pricing), [DeepSeek preços](https://api-docs.deepseek.com/quick_start/pricing/). Pico DeepSeek: segunda a sexta, 01–04 e 06–10 UTC, salvo feriados chineses. A saída máxima não é adicional ao orçamento de contexto. Os aliases DeepSeek antigos foram aposentados e redirecionam ao 1017: não fixam a versão. [API oficial](https://api-docs.deepseek.com/quick_start/pricing).

- As duas APIs Gemini aceitam texto/imagem/vídeo/áudio/PDF e saída texto, não geram imagem nem áudio nesses IDs. Usar chave própria da API oficial, sem reutilização de login de assinatura. Pesos, quantização, VRAM e tok/s da RTX não se aplicam às APIs; tamanhos e quantização internos não publicados. Licença de serviço proprietária/comercial sujeita aos termos, não Apache dos exemplos.
- Google informa uso de conteúdo para melhorar produtos no serviço gratuito; serviço pago não usa prompts/respostas para essa finalidade, mas há logs de abuso e retenções específicas. No Brasil não se aplica automaticamente a exceção europeia da modalidade gratuita. [Termos oficiais](https://ai.google.dev/gemini-api/terms?hl=en), [retenção](https://ai.google.dev/gemini-api/docs/zdr?hl=en).
- A [política DeepSeek](https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html), atualização 10/02/2026, não basta para certificar um contrato empresarial de não treinamento para todo endpoint/provedor. Não encontrei esse compromisso específico na pesquisa; licença dos pesos, se houver, não rege por si o serviço API.

### Inferences

Flash-Lite já está no histórico da Central: candidato a **validar janela maior**, não descoberta de novo produto. Testar com specs públicas e sintéticas a 64K/128K antes de tentar 1M. Flash 3.8 pode revisar casos maiores com menor orçamento que modelos de topo. DeepSeek1017 é uma nova revisão em relação às falhas 5xx anteriores; falhas antigas não provam estabilidade atual. Não ativar fallback entre `local-coding` e `free-coding`; serviço pago pertence a combo explicitamente autorizado, nunca cobrança silenciosa no combo grátis.

No Windows são chamadas HTTPS, integração oficial/OpenAI compatível (DeepSeek) ou adaptação Gemini pelo provedor; nenhuma GPU. Suporte a funções no modelo não comprova parser OmniRoute/OpenCode. Medir latência P50/P95, 429/5xx, custo total por tarefa, tokens reais, ferramentas válidas e testes protegidos. Não encontrei latência primária independente aplicável ao operador.

### Gaps

Não foram consultados painel, cota individual, catálogo real do OmniRoute nem contratos privados. Não presumir gratuidade infinita ou 1M útil por qualidade. GLM-5.3 citado no handoff não foi reavaliado aqui; evitar comparar nomes de combo com IDs públicos sem prova.

## Qual modelo pequeno para títulos e resumos?

### Takeaway

Continuar usando o mesmo gpt-oss no `small_model` evita a disputa de VRAM já comprovada. Um pequeno modelo só merece teste em CPU, outra máquina ou execução sequencial com descarregamento autorizado; não simultâneo à pilha ativa.

### Cited Findings

- **Qwen3.5-0.8B** e **Qwen3.5-2B**: Apache-2.0, contexto configurado 262.144, modo sem raciocínio por padrão e suporte a ferramentas. Para títulos, ferramentas não são requisito; para resumos, verificar omissões. [Card 0,8B](https://huggingface.co/Qwen/Qwen3.5-0.8B?local-app=vllm), [card 2B](https://huggingface.co/Qwen/Qwen3.5-2B). [Ollama](https://ollama.com/library/qwen3.5) publica tags `qwen3.5:0.8b` (arquivo 1,2–1,3 GB) e `qwen3.5:2b` (2,7–3,1 GB). Lançamento exato não encontrado; disponíveis em 2026.
- Ambos têm seis camadas de atenção completa, dois KV heads e dimensão 256; estado recorrente nas demais camadas. [Config 0,8B](https://huggingface.co/Qwen/Qwen3.5-0.8B/raw/main/config.json), [config 2B](https://huggingface.co/Qwen/Qwen3.5-2B/raw/main/config.json).

### Inferences

Quantização proposta Q4_K_M; alvo útil inicial **8K–16K**, não contexto inteiro. KV q8_0 em16K ≈0,100 GiB para ambos; em128K≈0,797GiB. Totais estimados com buffers/estado/desktop: 0,8B **3–5 GiB a16K**, **4–6GiB a128K**; 2B **4–6GiB a16K**, **5–7GiB a128K**. Não somar estas faixas a um gpt-oss de15,4GiB esperando caber. Velocidades de orçamento em GPU desocupada/contexto curto: **80–180 tok/s** no0,8B, **50–130 tok/s** no2B; estimativas minhas de confiança baixa, não benchmarks. CPU: não encontrei medição no Ryzen9700X, portanto não estimar número. Contexto longo derruba velocidade, e leitura inicial pode dominar o tempo de um título.

Prioridade: 2B para fidelidade de resumo; 0,8B apenas títulos/classificação curta. Medir tempo total, RAM/VRAM, preservação de arquivos/decisões/erros e falsos fatos em resumos portugueses de logs sintéticos. Rodar Windows em Ollama pelas tags acima ou GGUF compatível com llama.cpp; não encontrei GGUF oficial Qwen desses tamanhos; não afirmar suporte exato do b11881. O formato oferecido por terceiro exige conferir procedência/template.

### Gaps

Não encontrei velocidade local verificável nem comparação confiável da qualidade de resumos contra gpt-oss. Não promover 0,8B/2B a executor de código pelo simples fato de aceitar ferramentas. Nenhuma configuração ou processo foi alterado, nenhum peso baixado, nenhum modelo executado.
