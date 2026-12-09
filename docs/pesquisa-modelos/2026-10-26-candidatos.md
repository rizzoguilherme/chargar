# Candidatos para ampliar a Central de IA

| Categoria | Candidato exato | Contexto publicado → alvo inicial | Orçamento VRAM total, GPU exclusiva | Decisão |
| --- | --- | --- | --- | --- |
| Código local | Ministral-3-3B-Instruct-2512 | 256K P → 128K E | 11–14 GiB E, Q4_K_M + KV q8 | Primeiro LLM alternativo a testar |
| Código local | Ministral-3-8B-Instruct-2512 | 256K P → 64K E | 12–15 GiB E, Q4_K_M + KV q8 | Condicional; 128K não cabe |
| Código local | Qwen3.5-4B | 256K P → 128K E | 7–10 GiB E, Q4_K_M + KV q8/estado | Experimental, prioridade baixa |
| API | `gemini-3.5-flash-lite` | 1.048.576 entrada P → 64K/128K E | N/A | Validar contexto maior; já conhecido |
| API | `gemini-3.8-flash` | 1.048.576 entrada P → 64K/128K E | N/A | Alternativa gratuita/paga |
| API | `deepseek-flash` / V4.1-Flash-1017 | 1M P → 64K/128K E | N/A | Pago barato; só tarefas públicas |
| `small_model` | Qwen3.5-0.8B | 256K P → 8K–16K E | 3–5 GiB E, Q4_K_M + KV q8 | Títulos; CPU ou execução sequencial |
| `small_model` | Qwen3.5-2B | 256K P → 8K–16K E | 4–6 GiB E, Q4_K_M + KV q8 | Preferível para resumos, sob teste |
| Visão | Qwen3-VL-4B-Instruct | 256K P → 8K–16K E | 7–10 GiB E, Q4_K_M + KV q8 | Interpretar telas, sem decidir ações |
| OCR | PaddleOCR-VL-1.6 | 128K posições P → 8K/página E | 5–8 GiB E, BF16 | Tabelas/layout; Windows mais trabalhoso |
| OCR | GLM-OCR | 128K P → 8K/página E | 5–7 GiB E, pesos q8_0 | Primeiro OCR a testar |
| Imagem | FLUX.2-klein-4B distilled | N/A → imagem 1024² E | 11–15 GiB E, FP8/offload | Primeiro gerador/editor |
| Imagem | Z-Image-Turbo | N/A → imagem 1024² E | 11–15 GiB E, quantizado/offload | Alternativa de geração |
| Transcrição | Qwen3-ASR-0.6B | 65.536 posições textuais P → 30–60 s E | 5–7 GiB E, BF16 | Alternativa nova em português |
| Transcrição | whisper-large-v3-turbo | Janela acústica 30 s P → segmentação | 5–7 GiB E, FP16 | Referência Windows |
| Síntese | Qwen3-TTS-12Hz-0.6B-CustomVoice | Máximo útil não encontrei → 10–30 s E | 5–7 GiB E, BF16 | Avaliar inteligibilidade e sotaque |
| Embeddings | Qwen3-Embedding-0.6B | 32K P → fragmentos 512–2K E | 3–5 GiB E, Q8_0 | Primeira opção de busca semântica |
| Reranker | Qwen3-Reranker-0.6B | 32K P → pares 2K–4K E | 4–6 GiB E, BF16 | Adicionar se melhorar a recuperação |
| Embeddings | BAAI/bge-m3 | 8.192 P → fragmentos 512–2K E | 4–6 GiB E, FP16 | Comparação para busca híbrida |

**Consulta: 26/10/2026.** P = verificado em fonte primária; E = estimativa desta pesquisa, sem medição; R = relato do handoff local. Identificadores de versão não são medições. K significa 1.024 tokens, salvo “1M” reproduzido da API. As faixas locais da tabela incluem pesos, caches/buffers e uma reserva aproximada para desktop de 1,7 GiB E, baseada no handoff R; são arredondadas, para uma sequência/lote unitário. **Nenhum orçamento autoriza coexistência com o gpt-oss residente.** Contexto-alvo é desenho de teste, não contexto útil já comprovado.

Não encontrei substituto comprovadamente melhor que o gpt-oss-20b atual. A referência do handoff é aproximadamente **58 tok/s a 64K e 39 tok/s a 128K R**, com KV q8/q8; uma medição por ponto e tarefa pequena. As oportunidades mais distintas são OCR, recuperação documental e fala. “Novo” aqui inclui modelos novos para a Central; Whisper e os Gemini já conhecidos entram como referências, não como descobertas recentes.

## Ordem de teste proposta

| Ordem | Experimento futuro, separado da pilha ativa | Runtime sugerido | Medir para decidir |
| --- | --- | --- | --- |
| A | GLM-OCR; depois PaddleOCR-VL e Qwen3-VL | Ollama pela tag exata; Paddle isolado/WSL2; llama.cpp com GGUF oficial | Campos exatos em telas fictícias, CER, tabelas, segundos/página, pico VRAM |
| B | Qwen embedding; depois reranker; BGE-M3 como comparação | CPU primeiro, se viável; Ollama/Transformers isolado | Recall@k, MRR/nDCG, identificadores exatos, latência e RAM/VRAM |
| C | Ministral 3B, primeiro 64K e depois 128K E; 8B a 64K E | llama.cpp separado, GGUF/template oficial | VRAM, prefill, geração, ferramentas válidas, edição e testes independentes, recuperação início/meio/fim |
| D | Flash-Lite e Flash; DeepSeek somente em avaliação paga explícita | APIs oficiais com chave própria, via adaptação compatível | Sucesso por tarefa pública, P50/P95, 429/5xx, custo total, ferramentas e retenção |
| E | Whisper turbo contra Qwen ASR; depois Qwen TTS | whisper.cpp; ambientes Qwen isolados | WER/CER em português, siglas/números, silêncio, tempo/áudio, sotaque e pico de memória |
| F | FLUX.2-klein; depois Z-Image | ComfyUI ou stable-diffusion.cpp separado | Tempo completo, pico VRAM, texto português, edição; seed/resolução/passos fixos |
| G | Qwen 2B e 0,8B para resumos/títulos | CPU, outra máquina ou execução sequencial | Tempo total com carga, omissões e fatos inventados; comparar com gpt-oss já carregado |

Esta é uma proposta; nada foi instalado, carregado ou chamado para inferência. Manter `small_model` no mesmo motor atual evita repetir a disputa de GPU registrada no handoff. Nenhum VLM recebe autorização para clicar, preencher ou pagar no SIAFI.

## Código local: contexto anunciado não garante encaixe

Para os cálculos de KV q8_0, usei `2 × camadas de atenção completa × cabeças KV × dimensão × tokens × (34/32) / 2^30` GiB E. O fator inclui escalas do bloco; em arquiteturas híbridas também existe estado recorrente. Pesos Q4_K_M são propostas de teste. As contas não comprovam que todos os kernels/backends aceitem esse KV.

**Ministral-3-3B-Instruct-2512.** Versão dezembro/2025 P: 3,4B texto + 0,4B visão P, distribuição original FP8, Apache-2.0/comercial, ferramentas e JSON. Configura 262.144 posições P com YaRN, origem 16.384 P: não confundir janela estendida com qualidade validada. Em 128K E, KV q8 ≈6,91 GiB E; total 11–14 GiB E. Geração estimada 15–45 tok/s E, confiança baixa; não encontrei benchmark primário nessa GPU. Windows: [GGUF oficial](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512-GGUF) ou `ministral-3:3b` no [Ollama](https://ollama.com/library/ministral-3). Confirmar tool parser e template antes de OpenCode. [Card e licença](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512), [config](https://huggingface.co/mistralai/Ministral-3-3B-Instruct-2512/blob/main/config.json), consulta 26/10/2026.

**Ministral-3-8B-Instruct-2512.** 8,4B texto + 0,4B visão P; FP8 original, Q4_K_M proposto; ferramentas/JSON, português e Apache-2.0/comercial. Janela configurada 262.144 P, também YaRN/origem 16.384 P. A 64K E, KV q8 ≈4,52 GiB E, total 12–15 GiB E; a 128K E, KV ≈9,03 GiB E e total 17–20 GiB E: descartar esse alvo em GPU integral. Geração a 64K: 15–40 tok/s E, confiança baixa. Windows: [GGUF oficial](https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512-GGUF) ou `ministral-3:8b`. Não transferir resultados da variante Reasoning para Instruct. [Card](https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512), [config](https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512/raw/main/config.json), consulta 26/10/2026.

**Qwen3.5-4B.** 4B P, Apache-2.0/comercial, ferramentas; janela configurada 262.144 P. Arquitetura híbrida: 8 camadas de atenção completa P, além de estado linear. A 128K E, KV q8 ≈2,125 GiB E; total 7–10 GiB E em Q4_K_M. Geração 20–60 tok/s E, confiança baixa. Windows: `qwen3.5:4b` no [Ollama](https://ollama.com/library/qwen3.5); GGUF compatível exige verificar procedência/template. É exploração de memória, sem evidência de corrigir a qualidade/lentidão do 9B já rejeitado para código. Lançamento exato: não encontrei. [Card](https://huggingface.co/Qwen/Qwen3.5-4B), [config](https://huggingface.co/Qwen/Qwen3.5-4B/raw/main/config.json), consulta 26/10/2026.

**Compatibilidade comum:** não encontrei comprovação específica na build **llama.cpp b11881** para esses checkpoints. Suporte atual, GGUF ou tag Ollama não certificam essa build nem integração OpenCode/OmniRoute. Não atualizar por presunção: verificar release e arquitetura em janela futura isolada. [Releases oficiais](https://github.com/ggml-org/llama.cpp/releases), consulta 26/10/2026. As velocidades E acima são apenas faixas de planejamento extrapoladas do tamanho/arquitetura e baseline, não benchmarks nem motivo suficiente para troca.

## APIs: separar gratuito, barato e dados internos

| ID e versão | Contexto e ferramentas P | Preço padrão USD por milhão de tokens P | Uso permitido pela regra da Central |
| --- | --- | --- | --- |
| `gemini-3.5-flash-lite`, estável, atualização julho/2026 P | Entrada 1.048.576; saída até 65.536; funções | Grátis sujeito a cotas; pago entrada 0,30 / saída 2,50 | Gratuito só `publica`; pago avaliar conforme termos de não treinamento |
| `gemini-3.8-flash`, estável, atualização setembro/2026 P | Entrada 1.048.576; saída até 65.536; funções | Grátis sujeito a cotas; pago 0,75 / 3,75 até 31/12/2026 P; depois 1,50 / 7,50 P | Mesma separação |
| `deepseek-flash`, servido por DeepSeek-V4.1-Flash-1017 | Contexto 1M; saída até 384K; funções | Entrada cache miss 0,15 fora pico / 0,30 pico; saída 0,60 / 1,20; cache hit 0,003 / 0,006 | Só `publica` enquanto não comprovado compromisso aplicável de não treinamento |

Fontes e consulta 26/10/2026: [Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite), [Flash](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash), [preços Gemini](https://ai.google.dev/gemini-api/docs/pricing), [preços e versão DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/). Saída máxima não deve ser somada livremente ao orçamento total. Aliases antigos DeepSeek podem redirecionar; não fixam revisão. O pico publicado é em dias úteis, 01–04 e 06–10 UTC P, salvo feriados chineses.

São serviços proprietários, uso comercial sujeito aos termos; tamanho, quantização e VRAM internos não publicados/N/A. No Windows, HTTPS com chave da API oficial; suporte a ferramentas ainda precisa ser validado no transporte. Não encontrei latência primária aplicável ao operador; tok/s da RTX é N/A. Começar com 64K/128K E e requisitos sintéticos, sem tratar a janela máxima como qualidade útil comprovada. Os Gemini desses IDs recebem multimídia e devolvem texto; não substituem geradores de imagem/fala.

Google declara uso de conteúdo para melhoria de produtos no gratuito e não para essa finalidade no pago; isso não elimina logs de abuso/retenção. A exceção regional europeia não se aplica automaticamente ao Brasil. [Termos](https://ai.google.dev/gemini-api/terms?hl=en), [retenção](https://ai.google.dev/gemini-api/docs/zdr?hl=en), consulta 26/10/2026. Para DeepSeek, não encontrei compromisso específico suficiente para liberar `interna` no endpoint escolhido; a [política pública](https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html) não substitui essa prova.

Usar somente chaves próprias, nunca login de assinatura reaproveitado. Não inserir modelo pago silenciosamente em `free-coding`, nem fallback entre local e gratuito. Cotas, catálogo real do OmniRoute e contratos privados não foram auditados. Flash-Lite já conhecido é candidato à janela maior; a revisão DeepSeek atual ainda precisa provar estabilidade frente ao histórico de 5xx.

## Modelos pequenos: o custo de trocar de motor importa

**Qwen3.5-0.8B** e **Qwen3.5-2B** têm Apache-2.0/comercial, ferramentas e janela configurada 262.144 P. Alvo inicial 8K–16K E; não promover a executor só por aceitar funções. Q4_K_M proposto, KV q8 em 16K ≈0,100 GiB E em ambos; total com desktop 3–5 GiB E no 0,8B e 4–6 GiB E no 2B. Em 128K E, KV ≈0,797 GiB E, totais 4–6 e 5–7 GiB E. Geração em GPU livre/contexto curto: 80–180 tok/s E e 50–130 tok/s E, respectivamente, confiança baixa; CPU Ryzen e fidelidade de resumo: não encontrei medição.

Windows: tags `qwen3.5:0.8b` e `qwen3.5:2b` no [Ollama](https://ollama.com/library/qwen3.5). Não encontrei GGUF oficial desses tamanhos nem comprovação b11881. O menor serve para títulos/classificação; o maior merece prioridade para resumos, com teste de decisões/arquivos/erros preservados. Lançamento exato não encontrei. [Card 0,8B](https://huggingface.co/Qwen/Qwen3.5-0.8B), [config 0,8B](https://huggingface.co/Qwen/Qwen3.5-0.8B/raw/main/config.json), [card 2B](https://huggingface.co/Qwen/Qwen3.5-2B), [config 2B](https://huggingface.co/Qwen/Qwen3.5-2B/raw/main/config.json), consulta 26/10/2026. Na operação atual, manter o gpt-oss já carregado também para títulos/resumos continua a escolha de menor risco de contenção.

## Visão e OCR: avaliar campos, não somente tokens

**Qwen/Qwen3-VL-4B-Instruct.** 4B P, BF16 original, Q4_K_M oficial, Apache-2.0/comercial. Janela configurada 262.144 P; alvo 8K–16K E por tela. Em 16K E, processo 5–8 GiB E incluindo mmproj/encoder, KV q8 ≈1,20 GiB E; somar desktop. A 64K E, processo 9–12 GiB E; a 128K E, 13–17 GiB E antes do desktop: não prometer esse alvo em 16 GB. Windows: [GGUF oficial](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF), modelo e mmproj em runtime multimodal. Capacidade de agente visual anunciada; parser de ferramentas OpenCode não verificado. [Card](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct), [config](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct/raw/main/config.json), consulta 26/10/2026.

**PaddlePaddle/PaddleOCR-VL-1.6.** Publicado em 28/05/2026 P, 0,9B P, BF16, Apache-2.0/comercial. Configura 131.072 posições P; alvo 8K E por página/região. Processo pequeno 3–6 GiB E, incluindo encoder/layout/buffers; KV q8 teórico ≈0,075 GiB E. Suporte desse KV no backend: não encontrei; BF16 pode consumir mais cache. Pipeline `PaddleOCRVL(pipeline_version="v1.6")`, PaddleOCR ≥3.6.0 P e PaddlePaddle ≥3.2.1 P. Windows tem restrições nos servidores: prever ambiente isolado/WSL2 compatível com Blackwell. Sem GGUF oficial da versão confirmado; ferramentas N/A, serviço OCR. [Card](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6), [config](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6/raw/main/config.json), [limitações de runtime](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PaddleOCR-VL.html), consulta 26/10/2026.

**zai-org/GLM-OCR.** 0,9B P, MIT/comercial; `glm-ocr:q8_0`, arquivo 1,8 GB P, não VRAM. Configuração 131.072 posições P; alvo 8K E. Processo 3–5 GiB E com encoder/buffers; KV q8 teórico ≈0,266 GiB E. Windows via [Ollama](https://ollama.com/library/glm-ocr); SDK pode acrescentar layout. Ferramentas N/A para o uso proposto; respeitar prompt OCR específico. [Card](https://huggingface.co/zai-org/GLM-OCR), [config](https://huggingface.co/zai-org/GLM-OCR/raw/main/config.json), consulta 26/10/2026.

Nos três, **velocidade RTX 5060 Ti: não encontrei** medição primária comparável. Suporte exato b11881: não comprovado; [documentação multimodal atual](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md) não certifica aquela build. As contas q8 são teóricas onde o backend não o confirma; KV BF16 tem aproximadamente 1,88× E esses bytes. Crops, lote e resolução alteram pico. Contexto longo não demonstra leitura de números, siglas ou tabelas do SIAFI; validar em material fictício antes de qualquer aplicação real.

## Imagem: incluir encoder, VAE e offload na conta

**black-forest-labs/FLUX.2-klein-4B**, distilled, 4B P, BF16/variantes FP8, Apache-2.0/comercial, geração e edição. O [card](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) anuncia cerca de 13 GB P, enquanto o [README](https://github.com/black-forest-labs/flux2) diz cerca de 8 GB P, sem condições alinhadas suficientes. Para FP8, 1024×1024 E, lote unitário e encoder em etapas/VAE tiled, orçamento do processo 9–13 GiB E, mais desktop. Não prometer BF16 inteiramente residente. Windows: ComfyUI ou stable-diffusion.cpp atual; [integração ComfyUI de 15/01/2026](https://blog.comfy.org/p/flux2-klein-4b-fast-local-image-editing) documenta fluxo destilado de 4 passos P. Velocidade nessa GPU: não encontrei; resultado de outra placa não foi extrapolado.

**Tongyi-MAI/Z-Image-Turbo.** Transformer 6B P, BF16, Apache-2.0/comercial, 8 NFEs P. O fabricante anuncia operação em 16 GB P; o [workflow ComfyUI](https://docs.comfy.org/tutorials/image/z-image/z-image-turbo) acrescenta encoder Qwen3-4B e VAE. Em 1024² E/lote unitário, descarregando encoder antes da difusão, processo BF16 ≈13–15 GiB E, mais desktop: margem insuficiente para promessa confortável. Preferir avaliar transformer quantizado/offload, processo ≈9–13 GiB E, qualidade a conferir. [Card](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo), consulta 26/10/2026; velocidade 5060 Ti não encontrei, promessa H800 não se aplica.

Ambos têm suporte no [stable-diffusion.cpp atual](https://raw.githubusercontent.com/leejet/stable-diffusion.cpp/master/README.md), consulta 26/10/2026. Não foi auditada versão instalada de ComfyUI/sd.cpp. Contexto de agente, KV q8 e ferramentas são **N/A para difusão**; encoders/ativações continuam contando. llama.cpp b11881 não é o runtime de imagem e não precisa ser atualizado para esse fim.

## Fala em português: separar janela acústica de contexto textual

| Candidato e licença comercial | Tamanho/configuração P; memória do processo E | Contexto útil, Windows e limites |
| --- | --- | --- |
| [Qwen/Qwen3-ASR-0.6B](https://huggingface.co/Qwen/Qwen3-ASR-0.6B), Apache-2.0 | 0,6B P, BF16; 3–5 GiB E incluindo encoder/cache | Português, streaming/offline P; começar 30–60 s E. Config tem 65.536 posições textuais P, não duração contínua comprovada. `qwen-asr`/Transformers isolado; Windows não certificado nas fontes, WSL2 a avaliar. |
| [openai/whisper-large-v3-turbo](https://huggingface.co/openai/whisper-large-v3-turbo), MIT | 809M P, FP16; 3–5 GiB E | Multilíngue; janela acústica 30 s P, arquivos longos por segmentação. `whisper.cpp` documenta Windows/CUDA; quantizar pesos só após medir perda. Referência madura, não lançamento novo. |
| [Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice), Apache-2.0 | 0,6B P, BF16; 3–5 GiB E incluindo codec/buffers | Português e 9 vozes P; nenhuma listada como portuguesa nativa. Começar frases 10–30 s E; máximo útil confiável não encontrei. `qwen-tts`/PyTorch isolado; Windows não certificado, WSL2 a avaliar. |

Fontes adicionais, todas consultadas em 26/10/2026: [Qwen ASR runtime](https://github.com/QwenLM/Qwen3-ASR), [config ASR](https://huggingface.co/Qwen/Qwen3-ASR-0.6B/raw/main/config.json), [whisper.cpp](https://github.com/ggml-org/whisper.cpp), [Qwen TTS runtime](https://github.com/QwenLM/Qwen3-TTS). Os projetos Qwen recomendam ambiente Python 3.12 P separado. Suporte específico b11881 para Qwen: não comprovado; Whisper usa outro runtime. Nos três, **KV q8 documentado nesse caminho: não encontrei**; as faixas são BF16/FP16, não perfil q8. Ferramentas N/A. Velocidade nessa GPU: não encontrei. Não presumir voz brasileira porque o modelo aceita português, nem contrato de áudio já integrado ao OmniRoute.

## Busca: recuperar fragmentos antes de ampliar o prompt

**Qwen/Qwen3-Embedding-0.6B.** 0,6B P, Apache-2.0/comercial, 32K P, vetores até 1.024 dimensões P; inclui recuperação de código. Windows: tag fixa `qwen3-embedding:0.6b`, 596M P, Q8_0, arquivo 639 MB P no [Ollama](https://ollama.com/library/qwen3-embedding:0.6b); evitar `latest`, que aponta para outro tamanho. Fragmentos 512–2K E, processo 1,5–3 GiB E. KV persistente N/A no forward sem geração. [Card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B), consulta 26/10/2026.

**Qwen/Qwen3-Reranker-0.6B.** 0,6B P, Apache-2.0/comercial, janela anunciada 32K P; config declara 40.960 posições P, discrepância que não libera janela adicional. BF16 via Transformers/CrossEncoder isolado no Windows, a validar; pares 2K–4K E, processo 2–4 GiB E. Avaliar logits sem cache persistente; KV q8 nesse backend não encontrei. [Card](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B), [config](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B/raw/main/config.json), consulta 26/10/2026.

**BAAI/bge-m3.** MIT/comercial, multilíngue, modos dense/sparse/multivetor, janela 8.192 P. FP16 via FlagEmbedding; fragmentos 512–2K E, processo 2–4 GiB E. Encoder sem KV autoregressivo persistente, N/A. Windows: `bge-m3:567m` no [Ollama](https://ollama.com/library/bge-m3) para dense; não presumir que o endpoint exponha automaticamente sparse/multivetor. [Card](https://huggingface.co/BAAI/bge-m3), consulta 26/10/2026.

Nos três, ferramentas são N/A, velocidade nessa GPU não encontrei; compatibilidade específica dos checkpoints/formatos com b11881 não comprovada. Não é necessário alterar llama.cpp no caminho Ollama/Transformers. Os orçamentos valem para fragmentos curtos e lote unitário, não contexto nativo cheio. CPU primeiro preserva a GPU como hipótese operacional, sem velocidade Ryzen medida. Manter busca literal como referência para nomes de funções e códigos documentais; um vetor do repositório inteiro não substitui recuperação por símbolos/seções.

## Descartes e limites da seleção

Permanecem fora da repetição imediata, conforme handoff R: gpt-oss no Ollama acima de 32K, por falha CUDA a 48K; qwen3:8b; qwen3-coder:30b, gemma4:26b, Ornith e devstral-small-2, por erros com flash attention ou lentidão; qwen3.5:9b para código; KV misto q8/q4 por pior velocidade. Isso não prova defeito universal das famílias: Qwen3-VL/OCR têm outro checkpoint e finalidade. O gpt-oss em llama.cpp a 64K continua baseline operacional; 128K tem margem pequena R, sem qualidade longa comprovada.

Ministral 8B a 128K com KV q8 fica fora do orçamento estimado. FLUX.2-klein-9B BF16 não é primeira escolha: ComfyUI registra 19,6 GB P e o [README BFL](https://github.com/black-forest-labs/flux2) informa restrição não comercial. Embeddings maiores ficam adiados por custo sem ganho demonstrado no corpus. Modelos ASR apenas ingleses não atendem português.

Monitorar **black-forest-labs/flux-3-image-klein**, sem seleção inicial: transformer 5,6B P, encoder separado e pipeline adicional; licença `flux-kommunity-license`, limites comerciais não confirmados nesta leitura, pico completo em 16 GB não encontrado. [Card](https://huggingface.co/black-forest-labs/flux-3-image-klein), [pacote ComfyUI](https://huggingface.co/black-forest-labs/flux-3-image-klein-comfy), consulta 26/10/2026. Outras utilidades futuras: classificar/ocultar dados antes de delegar, comparar versões de documentos e detectar divergências de campos; nenhuma autoriza processamento externo de dados internos.

## Handoff da pesquisa

**Objetivo:** identificar candidatos para contexto maior e funções distintas, sem executar modelos.

**Feito:** relatório e notas públicas nesta pasta; nenhum peso, GPU, configuração ou arquivo do operador alterado; sem commit.

**Falta:** somente futuros testes que o operador decidir autorizar; compatibilidade b11881, qualidade e memória real não foram comprovadas.

**Decisões:** preservar gpt-oss como baseline; priorizar OCR/busca; distinguir janela publicada de útil e gratuito de pago; `interna` só local ou provedor comprovadamente sem treinamento.

**Riscos e dúvidas:** memória e velocidades E não são medições; não encontrei benchmark primário específico da RTX para os candidatos. Fontes e preços são fotografia da data. O `RTK.md` não foi localizado pelo coordenador.

**Como verificar:** ler os links oficiais e conferir `git status --short`: somente esta pasta deve ser adicional ao estado inicial do operador. O coordenador executou `.\.venv\Scripts\ruff.exe check .`: 495 erros preexistentes fora desta entrega, sem correções. Testes não executados por ser entrega somente Markdown; `pre-commit run --all-files` não executado porque seus hooks `--fix`/formatação poderiam alterar a árvore protegida do operador. Nenhum resultado de teste de modelo foi declarado.
