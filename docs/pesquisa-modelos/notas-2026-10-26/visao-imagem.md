# Visão, OCR e geração de imagem — consulta em 26/10/2026

## Quais modelos de visão/OCR priorizar?

### Takeaway

Testar primeiro OCR especializado em documentos sintéticos; usar Qwen3-VL para interpretação de telas. Nenhum benchmark público abaixo comprova leitura confiável de campos do SIAFI, e nenhum destes modelos deve decidir cliques ou pagamentos.

### Cited Findings

- **Qwen/Qwen3-VL-4B-Instruct**: classe 4B, BF16, Apache-2.0 (uso comercial permitido). Há [GGUF oficial Q4_K_M com instruções llama.cpp/Windows](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF). O [config oficial](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct/raw/main/config.json) confirma contexto configurado de **262.144 tokens**, **36 camadas**, **8 cabeças KV** e **head_dim 128** — números verificados em fonte primária. O modelo cobre imagens e vídeo; ver [model card](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct). O runtime multimodal exige modelo de linguagem **e mmproj**, que normalmente vai à GPU: [llama.cpp multimodal](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md).
- **PaddlePaddle/PaddleOCR-VL-1.6**: **0,9B**, BF16, Apache-2.0; versão publicada em **28/05/2026**. Pipeline `PaddleOCRVL(pipeline_version="v1.6")`, PaddleOCR **≥3.6.0**, PaddlePaddle **≥3.2.1** — verificados em [model card oficial](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6). O [config](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6/raw/main/config.json) configura **131.072 posições**, **18 camadas**, **2 cabeças KV**, **head_dim128**; isso não comprova qualidade em documentos desse comprimento. [Documentação](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PaddleOCR-VL.html) informa limitações de Windows para servidores vLLM/SGLang/FastDeploy; prever WSL2/Docker e ambiente compatível com Blackwell, sem instalar agora.
- **zai-org/GLM-OCR**: **0,9B**, MIT (comercial permitido); decoder especializado, não agente geral. O SDK acrescenta análise de layout, além do reconhecimento: [model card primário](https://huggingface.co/zai-org/GLM-OCR). A [tag oficial `glm-ocr:q8_0`](https://ollama.com/library/glm-ocr) tem **1,8GB de arquivo** e janela anunciada de **128K**, enquanto `bf16` tem **2,7GB** — verificados na distribuição, não são consumo VRAM. O [config](https://huggingface.co/zai-org/GLM-OCR/raw/main/config.json) confirma **131.072 posições**, **16 camadas**, **8 cabeças KV**, **head_dim128**. A documentação [llama.cpp atual](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md) lista GLM-OCR, com exigência de prompt específico de OCR.

### Inferences

- **Estimativas minhas**, modelo sozinho, lote único, uma página/tela por solicitação, incluem pesos, encoder/mmproj, KV e buffers; **somar ~1,7GB do desktop** informado no handoff. Qwen3-VL Q4_K_M a **16.384 tokens** com KV q8: **~5–8GiB**, dos quais **~1,20GiB** são KV. A **65.536**, KV **~4,78GiB**, total **~9–12GiB**; a **131.072**, KV **~9,56GiB**, total **~13–17GiB**: não prometer 128K em16GB com visão e desktop. Alvo útil inicial **8–16K**, não o máximo nativo.
- PaddleOCR-VL-1.6 BF16 a **8.192 tokens**: **~3–6GiB** no pipeline pequeno, KV q8 teórico **~0,075GiB**. GLM-OCR q8_0 ao mesmo alvo: **~3–5GiB**, KV q8 teórico **~0,266GiB**. O pipeline pode fazer crops, lotes e modelos de layout adicionais: limitar lote e medir pico. Alvo útil inicial **8K por região/página**, com recomposição do documento fora do modelo.
- Fórmula estimativa para GQA: `2 × camadas × cabeças_KV × head_dim × tokens × 1,0625 bytes / 2^30`; a sobrecarga **1,0625** aproxima blocos q8_0. Esses números **não demonstram que o backend escolhido aceita KV q8**. Transformers/Paddle BF16 normalmente usam KV BF16; sua memória de KV seria aproximadamente **1,88×** a calculada. Os alvos pequenos continuam candidatos plausíveis, sujeitos ao pico visual.
- Velocidade na **RTX5060Ti16GB: não encontrei** medição primária comparável para os três. Não converter benchmark de outro hardware em tok/s local. Medir segundos/página, latência da primeira resposta, campos exatos, CER e estrutura de tabelas; tok/s sozinho não julga OCR.
- Ferramentas: Qwen3-VL anuncia capacidade de agente visual; não foi verificado parser OpenCode/OmniRoute nesta pesquisa. Para PaddleOCR/GLM-OCR, uso recomendado é serviço de reconhecimento, **sem depender de tool calling**. A etiqueta `tools` da biblioteca Ollama não comprova qualidade agêntica do OCR.
- Ordem sugerida dentro desta categoria: **GLM-OCR q8_0 via runtime isolado** pela simplicidade da tag; **PaddleOCR-VL-1.6** para tabelas/layout; **Qwen3-VL-4B Q4_K_M via llama.cpp** para interpretação de tela. Preservar gpt-oss como executor e alternar modelos só em futura janela autorizada.

### Gaps

- Não encontrei comprovação pública específica de compatibilidade dos três com **llama.cpp b11881**. A documentação `master` e o GGUF oficial provam suporte atual, não aquela build; a página pública do arquivo no tag b11881 não foi recuperada. Não é necessário atualizar por presunção: validar versão em ambiente separado posteriormente.
- GGUF oficial e formato q8 KV de PaddleOCR-VL-1.6 não foram confirmados. Não confundir suporte genérico PaddleOCR-VL com suporte comprovado da versão1.6. Nenhuma execução, peso, API inferencial ou dado do projeto foi usado.

## Quais geradores de imagem cabem e o que descartar?

### Takeaway

FLUX.2-klein-4B oferece geração e edição com licença simples; Z-Image-Turbo é alternativa eficiente para geração. O modelo mais novo FLUX3 merece acompanhamento, mas não é a primeira escolha sem comprovar memória do pipeline e seus termos.

### Cited Findings

- **black-forest-labs/FLUX.2-klein-4B**, checkpoint distilled BF16, **4B**, Apache-2.0, geração/edição multirreferência: [model card primário](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B). O card anuncia **~13GB VRAM**, enquanto o [README BFL](https://github.com/black-forest-labs/flux2) fala **~8GB**: as condições não estão suficientemente alinhadas para tratar como valor único. A [ComfyUI](https://blog.comfy.org/p/flux2-klein-4b-fast-local-image-editing), em **15/01/2026**, publica **4 passos**, **8,4GB** e **~1,2s em RTX5090** — fonte primária do runtime; não é medição na5060Ti. Confirma ainda variantes oficiais FP8/NVFP4.
- **Tongyi-MAI/Z-Image-Turbo**, **6B**, BF16, Apache-2.0: o [fabricante](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) anuncia **8 NFEs** e operação em **16GB**. Sua promessa subsegundo refere-se a **H800**. O [workflow nativo ComfyUI](https://docs.comfy.org/tutorials/image/z-image/z-image-turbo) usa transformer `z_image_turbo_bf16`, encoder **Qwen3-4B** separado e VAE `ae`; exige ComfyUI atualizado. Portanto o peso do transformer não representa a memória total.
- Os dois têm suporte no [stable-diffusion.cpp atual](https://raw.githubusercontent.com/leejet/stable-diffusion.cpp/master/README.md): Z-Image desde **01/12/2025**, FLUX.2-klein desde **18/01/2026**, números verificados em documentação primária. São runtimes de imagem distintos de llama.cpp; **contexto textual em tokens e KV q8 de agente não se aplicam ao pipeline de difusão**.
- **Monitorar, fora da seleção inicial: black-forest-labs/flux-3-image-klein**, distilled, **5,6B** somente no transformer, **16 passos**, BF16/FP8/NVFP4, encoder Qwen3-VL-4B separado; licença **flux-kommunity-license**, não Apache. O [card oficial](https://huggingface.co/black-forest-labs/flux-3-image-klein) exige prompt expandido. O [pacote oficial ComfyUI](https://huggingface.co/black-forest-labs/flux-3-image-klein-comfy) inclui ainda upsampler Qwen3.5-9B; pode-se usar outro LLM. Há [exemplo Windows no sd.cpp](https://raw.githubusercontent.com/leejet/stable-diffusion.cpp/master/docs/flux3.md), mas não demonstra pico em16GB. Uso comercial dessa licença: **não encontrei confirmação dos limites aplicáveis nesta leitura**, não aprovar sem examinar os termos.

### Inferences

- **Estimativas minhas**, não benchmarks: FLUX.2-klein-4B distilled FP8, resolução **1024×1024**, lote **1**, encoder carregado em etapa e VAE com tiling: orçamento **~9–13GiB de pico**, mais desktop. BF16 depende do offload; referência de13GB deixa margem pequena. Começar por ComfyUI nativo, conferir toda a residência do encoder, não manter gpt-oss junto.
- Z-Image-Turbo BF16 a **1024×1024**, lote **1**, encoder descarregado antes da difusão: **~13–15GiB** estimados, margem apertada incluindo desktop. Para16GB preferir futura variante de transformer quantizada no sd.cpp/ComfyUI, alvo **~9–13GiB**, sem assumir igualdade de qualidade. KV q8 **N/A para geração de imagem**; o encoder e suas ativações contam separadamente.
- Velocidade na5060Ti: **não encontrei** para ambos em fonte primária comparável. Medir tempo total incluindo encode/offload/decode, imagens/minuto, pico VRAM e texto em português, com seed/resolução/passos fixos. Não prometer subsegundo.
- Prioridade: testar **FLUX.2-klein-4B distilled** primeiro por edição e Apache; depois **Z-Image-Turbo** para geração. FLUX3 depois, se oferecer ganho de layout necessário e couber com licença compatível. Nenhum desses é executor OpenCode: tool calling **N/A**.
- Descartar como primeira rodada **FLUX.2-klein-9B BF16**: ComfyUI registra **19,6GB** no distilled e licença não comercial no [README BFL](https://github.com/black-forest-labs/flux2). Não selecionar variantes maiores só porque poucos parâmetros são ativos: pesos totais, encoder e buffers continuam residentes. Os modelos de código descartados no handoff não voltam por esta pesquisa; Qwen3-VL é outro checkpoint/finalidade, e não propõe substituir o executor por Qwen3.5:9b.

### Gaps

- Não há instalação/modelo de imagem existente auditado nesta tarefa, nem garantia de versão exata ComfyUI/sd.cpp no Windows do operador. **llama.cpp b11881 não é runtime de difusão**; não atualizar sua pilha de código para instalar imagem.
- Não foram encontrados testes de qualidade em português/SIAFI, desempenho na5060Ti nem pico completo reproduzível para FLUX3. Todos os números não atribuídos a fonte primária foram explicitamente tratados como estimativas.
