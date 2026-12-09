# Plano: qual modelo ocupa a GPU em cada situação (atualizado em 07/11/2026)

Máquina: RTX 5060 Ti 16 GB, llama.cpp b11881. Regra: **um modelo grande por vez na GPU**; o Gemma usa ~15,8 GB de VRAM, então nada coexiste com ele. A troca do llama-server leva ~13 s (seção "Tempo de troca" de [benchmark-modelos-locais.md](benchmarks/modelos-locais.md)). Base das escolhas: o mesmo documento. Itens sem medição estão marcados **proposta**.

## Plano

| Situação | Quem ocupa a GPU | Como | Base |
|---|---|---|---|
| Padrão: agente do bot, código, resumos, fotos e vídeos | **Gemma 4 26B**, 128K, KV q4_0, raciocínio desligado | `start-llama.ps1` (preset `gemma-128k`); Chargar pelo combo `mcp-codemode` | Histórico a 128K: q4 gerou 35,3 tok/s contra 27,8 em q8; memória 79–80/80 |
| Alternativa explícita de 64K | Gemma 4 26B, 64K, KV f16 | chamada explícita a `gemma-64k` | Preset preservado; não é mais o padrão e sua chamada provoca troca do modelo carregado |
| Gemma indisponível ou GPU ocupada | Fallback do combo `agente-whatsapp` (nuvem, cerebras gpt-oss-120b) | automático no OmniRoute | Já configurado, primeira resposta ~41–44 s |
| Local mais rápido, tarefa simples | gpt-oss-20b, 64K f16 | chamada a `gpt-oss-64k` | Medido: 118 tok/s, mas 67% no código e falha em memória longa |
| Ler imagem / OCR | Qwen3.6-35B com mmproj, contexto 16K | sob demanda; **proposta** | Medido: 100% em 32 imagens (Gemma 99,3%) |
| Busca semântica (embeddings) | **CPU**, Qwen3-Embedding-0.6B (já baixado) | **proposta** | Pesquisa: 3–5 GiB estimados; não medido |
| Transcrição, voz, geração de imagem | GPU exclusiva, um por vez, com o llama-server parado | **proposta**, nada instalado | Pesquisa de 26/10 (estimativas, não medições) |
| Modelo pequeno (títulos, resumos curtos) | O mesmo Gemma do padrão | ver abaixo | Evita disputa de GPU |

## O que é "modelo pequeno"

É o segundo modelo que ferramentas como o OpenCode usam para tarefas baratas e frequentes: gerar o título da conversa, resumir/compactar histórico, classificar. A configuração se chama `small_model`; o modelo "principal" faz o trabalho de verdade. Em modelos como Qwen3.5-0.8B/2B ele é pequeno de fato; aqui o nome vem do papel, não do tamanho.

Por que importa: se `small_model` aponta para outro motor (o Ollama, no caso registrado), a GPU recebe duas cargas concorrentes. Foram 26 eventos "Load failed" e execuções de 109–280 s contra 24–41 s com o mesmo motor do modelo principal. Por isso o plano deixa o pequeno no **mesmo servidor do padrão (Gemma)**. Um Qwen3.5-2B próprio só vale em CPU ou noutra máquina; **não foi testado**.

## Como chamar cada um

O servidor é um roteador (`models.ini`): `model` = `gemma-64k`, `gemma-128k`, `gpt-oss-64k` ou `gpt-oss-128k` carrega o preset certo. Padrão: Gemma 128K com KV q4_0. Os presets 64K mantêm f16 e o gpt-oss 128K mantém q8_0. O Chargar usa `mcp-codemode` com `gemma-128k` sozinho; fotos e vídeos pedem o mesmo preset diretamente. `agente-whatsapp` é legado adiado; sua configuração não define o padrão do Chargar. O alias `gpt-oss-64k` aponta para o gpt-oss de verdade.

## OmniRoute local (OpenCode)

Combos `local-gemma-64k`, `local-gemma-128k`, `local-gptoss-64k` e `local-gptoss-128k` (provedor `llama-cpp`, `http://<IP-PC>:8080/v1`), todos liberados na chave `opencode-local-coding`. O OpenCode usa `local-gemma-128k` como `model` e `small_model` desde 07/11/2026. Verificado em 27/10/2026: os quatro responderam com o preset certo (6 a 10 s quando há troca). Dois acertos que eram necessários: a URL do provedor ainda era `127.0.0.1:8080`, onde o servidor não escuta mais (o `local-gptoss-64k` estava quebrado desde essa mudança), e o catálogo do provedor precisou ser sincronizado para conhecer os presets. O painel local registra janela de 262144 para os Gemma, valor do modelo e não do preset; vale o limite do `opencode.json` (64K e 128K). Backups da mudança para 128K/q4: sufixo `.bak-gemma128-q4-20261107-013215`.

## Riscos e pendências

- Os combos `local-*` exigem a chave `operador-modelos-locais`; a chave do bot não os vê (403). Quem chamar outro preset faz o bot pagar a troca (6 a 10 s) na próxima mensagem.
- Troca de preset sob carga: com `--models-max 1`, duas chamadas simultâneas a presets diferentes disputam a GPU; não testei esse caso.
- Visão no Gemma (28/10/2026): os presets `gemma-*` carregam o mmproj com `no-mmproj-offload` (o projetor roda na CPU, como no teste de OCR, sem custo de VRAM). Foi preciso também marcar `gemma-64k` e `gemma-128k` como "vision" no provedor `llama-cpp` do OmniRoute local (`POST /api/provider-models` com `supportsVision`); sem isso o OmniRoute recusa a imagem com `capability_mismatch` mesmo com o servidor aceitando. Teste: imagem com "NOTA 4821-XK R$ 137,50" transcrita certo, direto e pelos dois combos. O OCR de 99,3% foi medido com contexto de 16K; a precisão dentro do OpenCode a 64K não foi medida. Na VM o mesmo ajuste de visão não foi feito.
- Dois saltos (seguir "o mesmo do documento B"): Gemma 0/9, gpt-oss acerta parte. Não medido no bot real.
- Bateria de código: 24 execuções por modelo.
