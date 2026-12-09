# Fala, embeddings e reranker

## Quais modelos de fala valem testar em português?

### Takeaway

Prioridade: Whisper turbo para referência Windows; Qwen3-ASR-0.6B como alternativa nova; Qwen3-TTS-12Hz-0.6B-CustomVoice para síntese. Pesquisa somente em páginas públicas, consultadas em **26/10/2026**. Nenhum peso, processo local ou configuração foi tocado. **FP** = verificado em fonte primária; **E** = estimativa minha, não medida. Não usei relatos de terceiros como evidência.

### Cited Findings

- **`Qwen/Qwen3-ASR-0.6B`**: ASR de **0,6B (FP)**, português explícito, offline/streaming, licença **Apache-2.0** (permite uso comercial sob seus termos). Caminho oficial: `qwen-asr`, Transformers ou vLLM; o projeto recomenda ambiente isolado Python **3.12 (FP)**. Fonte oficial: [model card](https://huggingface.co/Qwen/Qwen3-ASR-0.6B), [runtime](https://github.com/QwenLM/Qwen3-ASR), consulta 26/10/2026. Configuração tem limite posicional textual **65.536 (FP)**; isso não prova duração útil contínua de áudio. [Configuração](https://huggingface.co/Qwen/Qwen3-ASR-0.6B/raw/main/config.json).
- **`openai/whisper-large-v3-turbo`**: **809M (FP)**, checkpoint multilíngue, licença **MIT**, campo acústico de **30 segundos (FP)**; áudios longos exigem segmentação/janela. FP16 é o caminho mostrado na documentação. [Model card oficial](https://huggingface.co/openai/whisper-large-v3-turbo), consulta 26/10/2026. `whisper.cpp` documenta Windows MSVC/MinGW, CUDA e quantização dos pesos; é runtime separado do llama.cpp. [Runtime oficial](https://github.com/ggml-org/whisper.cpp), consulta 26/10/2026.
- **`Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice`**: **0,6B**, codec **12 Hz**, **10 idiomas**, português e **9 vozes** predefinidas (**FP**); licença **Apache-2.0**. Exemplo oficial usa BF16 e `qwen-tts`. Nenhuma das vozes listadas tem português como idioma nativo. [Model card](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice), consulta 26/10/2026. O projeto recomenda ambiente Python **3.12 (FP)** separado; FlashAttention é otimização recomendada, não certificação Windows. [Runtime oficial](https://github.com/QwenLM/Qwen3-TTS), consulta 26/10/2026.

### Inferences

| Candidato / configuração proposta | Memória total do processo, GPU livre | Contexto útil proposto × nativo | KV q8 / ferramentas | Windows e velocidade RTX 5060 Ti |
| --- | --- | --- | --- | --- |
| Qwen3-ASR-0.6B BF16, batch unitário | **3–5 GiB (E)**, incluindo encoder, cache e buffers; pesos nominais ~**1,2 GB (E)** | Começar com trechos de **30–60 s (E: desenho do teste)**; limite posicional textual 65.536 FP não equivale a áudio contínuo | Não encontrei suporte oficial ao KV q8 no backend proposto; estimativa é BF16, não uma alegação de q8. Ferramentas: N/A, ASR | Transformers em ambiente isolado no Windows é candidato experimental; WSL2 é alternativa a avaliar. Não encontrei certificação nativa Windows nem velocidade nessa GPU. Compatibilidade llama.cpp **b11881 não comprovada**; não propor atualização cega. |
| Whisper large-v3-turbo FP16, batch unitário | **3–5 GiB (E)**; pesos ~**1,62 GB (E)**; quantizar pesos depois somente se medir perda | **30 s (FP)** por janela; duração de arquivo útil maior por segmentação | KV q8 não encontrado como opção documentada equivalente ao llama-server; não confundir pesos q8 com KV q8. Ferramentas: N/A | `whisper.cpp` Windows/CUDA documentado; confirmar build apropriada à GPU depois. Velocidade nessa GPU: **não encontrei**. Não depende de atualizar llama.cpp. |
| Qwen3-TTS-12Hz-0.6B-CustomVoice BF16 | **3–5 GiB (E)**, inclui tokenizer/codec e buffers; pesos principais ~**1,2 GB (E)** | Começar por frases de **10–30 s (E: desenho do teste)**; limite útil máximo confiável: **não encontrei** | KV q8 no `qwen-tts`: **não encontrei**; estimativa BF16. Ferramentas: N/A | `qwen-tts`/PyTorch em ambiente isolado; Windows não certificado nas fontes consultadas, WSL2 a avaliar. Velocidade RTX 5060 Ti: **não encontrei**. llama.cpp b11881: **não comprovado**. |

As faixas de memória são orçamentos conservadores de planejamento, não medições: bytes de pesos mais runtime/cache/buffers para batch unitário e trechos curtos. Não incluem o desktop nem o gpt-oss já residente; não significam coexistência autorizada. Números de latência promocionais dos fabricantes foram omitidos porque não representam essa máquina.

Ordem: Whisper primeiro; comparar Qwen ASR com o mesmo áudio público/fictício; só depois TTS. Medir WER/CER em português, erros em siglas e números, silêncio/ruído, latência inicial, tempo total/tempo do áudio, pico de memória e custo de carregar/descarregar. Para TTS, conferir inteligibilidade, números monetários e sotaque, sem pressupor voz brasileira só porque aceita português.

### Gaps

- Não encontrei benchmark primário específico RTX 5060 Ti 16 GB para esses pipelines, nem garantia Windows dos runtimes Qwen, nem perfil oficial com KV q8. Não transformei velocidade de outro hardware em previsão numérica.
- Não encontrei prova de que a fala deva entrar pelo OmniRoute atual; o contrato de áudio precisaria de avaliação futura. Não são substitutos de agente OpenCode e não precisam de tool calling.
- Descarte de **modelos apenas ingleses** para transcrição portuguesa e de Qwen TTS como voz brasileira certificada: requisito não demonstrado. Whisper turbo entra como referência madura, não como lançamento novo. Nenhuma razão para retestar os LLMs de código já descartados do handoff para resolver fala.

## Quais embeddings e reranker cobrem código e documentos?

### Takeaway

Começar com `Qwen3-Embedding-0.6B` e `Qwen3-Reranker-0.6B`; comparar `bge-m3` só se busca híbrida/dados multilíngues justificar. São modelos de recuperação, não agentes: tool calling é N/A, e não faz sentido exigir contexto maior que o gpt-oss para cada fragmento indexado.

### Cited Findings

- **`Qwen/Qwen3-Embedding-0.6B`**: **0,6B**, contexto **32K**, vetores de até **1.024 dimensões**, redução permitida entre **32 e 1.024**; suporte a idiomas e recuperação de código, licença **Apache-2.0** (**FP**). [Model card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B), consulta 26/10/2026. Tag exata `qwen3-embedding:0.6b`: **596M**, pesos **Q8_0**, arquivo **639 MB (FP)**; `latest` aponta para outro tamanho, portanto fixar tag. [Ollama](https://ollama.com/library/qwen3-embedding:0.6b), consulta 26/10/2026.
- **`Qwen/Qwen3-Reranker-0.6B`**: **0,6B**, contexto anunciado **32K**, classificação de relevância query/documento, mais de **100 idiomas** incluindo linguagens de programação; **Apache-2.0 (FP)**. Há exemplos oficiais Transformers e Sentence Transformers `CrossEncoder`. [Model card](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B), consulta 26/10/2026. Config declara **40.960 posições (FP)**, mas manter limite anunciado de 32K até prova, sem vender a discrepância como capacidade extra. [Config](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B/raw/main/config.json).
- **`BAAI/bge-m3`**: dense/sparse/multivetor, mais de **100 idiomas**, até **8.192 tokens**, licença **MIT (FP)**. `FlagEmbedding` expõe os três modos; uso comercial permitido sob os termos. [Model card](https://huggingface.co/BAAI/bge-m3), consulta 26/10/2026. Tag Ollama `bge-m3:567m`, aproximadamente **1,2 GB**, contexto **8K (FP)**. [Ollama](https://ollama.com/library/bge-m3), consulta 26/10/2026. Não presuma que a API de embedding denso expõe automaticamente sparse e multivetores.

### Inferences

| Candidato / configuração | VRAM do processo, GPU livre | Nativo × alvo útil | KV q8 / Windows / velocidade |
| --- | --- | --- | --- |
| Qwen3-Embedding-0.6B Q8_0, batch unitário | **1,5–3 GiB (E)** com fragmento de até **2K tokens (E: alvo)** | **32K (FP)** × **512–2K (E: alvo)**; fragmentar código por símbolo/seção | KV persistente é N/A para um forward de embedding sem geração; não confundir Q8_0 dos pesos com KV. Tag Ollama Windows existe; não executar ao lado do llama-server ativo. Compatibilidade exata b11881 sem teste/GGUF fixado não comprovada. Velocidade: **não encontrei** nessa GPU. |
| Qwen3-Reranker-0.6B BF16 via Transformers, batch unitário, sem cache persistente | **2–4 GiB (E)** para par query+documento de até **4K tokens (E: alvo)** | **32K (FP)** anunciado × **2–4K (E: alvo)** por par | Não precisa de geração longa; use avaliação de logits sem cache persistente. KV q8 disponível nesse caminho: **não encontrei**. Transformers no Windows a validar; b11881 não certificado para esse checkpoint/formato. Velocidade pares/s RTX 5060 Ti: **não encontrei**. |
| BGE-M3 FP16 via FlagEmbedding; alternativa densa `bge-m3:567m` | **2–4 GiB (E)** batch unitário até **2K tokens (E: alvo)**; buffers crescem com batch/contexto | **8.192 (FP)** × **512–2K (E: alvo)** | Encoder: KV autoregressivo persistente **N/A**. Ollama Windows para dense; FlagEmbedding para sparse/multivetor em ambiente isolado a validar. Não depende de atualizar b11881 no caminho Ollama. Velocidade: **não encontrei** nessa GPU. |

Se um runtime insistir em reservar KV para os Qwen 0,6B: pela configuração comum de **28 camadas, 8 cabeças KV e dimensão 128 (FP)**, KV q8 bruto para **4.096 tokens = 224 MiB (E)** e para **32.768 = 1.792 MiB (E)**, antes das escalas, alinhamento e buffers. Fórmula `2 × camadas × cabeças_KV × head_dim × tokens × 1 byte`; não prova suporte q8 nem prevê pico de atenção. [Config embedding](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/raw/main/config.json), [config reranker](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B/raw/main/config.json), consulta 26/10/2026.

Ordem: indexar corpus pequeno público/fictício com Qwen embedding; medir Recall@k/MRR e consultas por símbolo, nome de função, português e trechos exatos. Adicionar reranker apenas aos melhores resultados e medir ganho de nDCG@k contra latência/pico de RAM/VRAM. Comparar BGE-M3 se houver busca híbrida útil. **CPU primeiro é uma hipótese operacional** para preservar a GPU; velocidade no Ryzen também não foi medida. Manter busca literal como referência para identificadores/códigos de documento.

### Gaps

- VRAM de contexto nativo cheio não foi medida; não afirmar que os alvos longos cabem pelos bytes dos pesos. Em especial, batch e implementação da atenção dominam o pico.
- Não há qualidade comprovada para o corpus privado da Central nem compatibilidade b11881 comprovada só pela existência de uma arquitetura na versão atual do llama.cpp.
- Adiar variantes **4B/8B**: custo de pesos/runtime maior e sem ganho demonstrado no corpus local; não são impossíveis, apenas não primeiras escolhas. Descartar **contexto de 32K como estratégia de indexar o repositório inteiro num vetor**: o objetivo aqui é recuperar fragmentos relevantes; ampliar contexto do executor é outro problema.
- Todos os valores de memória são **E**, com desktop/modelo principal fora do orçamento, e todas as velocidades específicas da máquina permanecem **não encontrei**. Nada foi instalado nem testado.
