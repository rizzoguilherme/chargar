# Alternativas de visão para o `pc_print` (04/12/2026)

Contexto: o Gemma 4 26B (visão certa, mas `n-cpu-moe = 10` e mmproj na CPU) leva 25 a 51 s por print e, com o chat em
Qwen e `--models-max 1`, força troca de modelo. Detalhe em `visao-concorrencia-qwen-2026-12-04.md`.

## Medido hoje (GPU livre, servidor avulso na porta 8090, mesmos 4 prints e mesma pergunta dirigida)

**Correção:** a primeira versão deste documento citava 74 a 84 s para o Qwen3.5-9B com mais tokens de imagem. Estava errada:
o script do servidor avulso não exportava `LD_LIBRARY_PATH` (libs CUDA) e o modelo rodou só na CPU. Refeito com a GPU, e com o
Chargar local pausado (vigia `Central IA - llama-server WSL` desativado e reativado depois, roteador reiniciado).

| Config | Título do PDF (4) | Msgs novas (4) | Título da conversa (4) | s por print |
|---|---|---|---|---|
| Qwen3.5-9B abliterated, mmproj Q8, 1024 a 4096 tokens | 0 | 4 | 0 | ~7 |
| Qwen3.5-9B, padrão | falhou (1ª chamada estourou 300 s, as outras vieram vazias) | | | |
| Qwen3-VL-4B Q4, mmproj F16, padrão | 4 | 4 | 0 (leu `WhatsApp`) | ~3,6 |
| Qwen3-VL-4B, 1024 a 4096 | 4 | 4 | 1 (às vezes "não há título") | ~3,7 |
| **Gemma 4 12B QAT 4 bits, padrão** | **4** | **4** | **4** | **~1,8 a 2,4** |
| Gemma 4 12B QAT, 560 a 1120 tokens | 4 | 4 | 4 | ~1,8 a 2,4 |

Gemma 4 12B acertou 12/12 e foi o mais rápido, 10 a 15 vezes mais rápido que o Gemma 26B atual (25 a 51 s) e mais certo
que o Qwen3.5-9B e o Qwen3-VL-4B. Mais tokens de imagem não mudaram nada nesta cena. O Qwen3.5-9B abliterated com mmproj Q8 é o
mais fraco em localização. Dados: `dados/visao-concorrencia-2026-12-04/candidatos-visao.json`.
Limites: 1 cena, 4 prints, 3 perguntas, sem verdade-base automática (conferi o print 1 e as respostas coerentes entre modelos).
Ainda não avaliei o Gemma 4 12B como modelo de chat com ferramentas (corpus `modelo.jsonl`), nem a concorrência com ele.

## Pesquisa (fontes web, não medidas aqui)

Local, cabem na GPU de 16 GB com o `llama-server` b12233 (aceita `--image-min/max-tokens` e `--mmproj-offload`):

| Candidato | Q4 + mmproj | Observação |
|---|---|---|
| Qwen3-VL-4B Instruct | ~3,3 GB | Melhor OCR/UI por tamanho nos comparativos; Qwen-VL pede ≥1024 tokens de imagem para localizar |
| Qwen3-VL-8B Instruct | ~6,2 GB | Mais forte em OCR; não coexiste com o chat Qwen 9B |
| Gemma 4 12B (unificado, QAT 4 bits) | ~7 GB, mmproj mínimo | Visão empatada com o Qwen3.5 9B (MMMU-Pro 69,1 contra 70,1); cabe sozinho, dispensa o 26B |
| Gemma 4 E4B | ~6 GB | Relatos de OCR fraco |
| Qwen3.5-9B oficial + mmproj F16 | ~6,6 GB | Troca só o arquivo; elimina a dúvida abliterated/Q8 |

Gemma 4 e Qwen-VL usam orçamento de tokens de imagem baixo por padrão (Gemma 280); `--image-max-tokens 1120` no Gemma
melhora texto pequeno. O Gemma atual já roda com o padrão, então ainda há ganho de qualidade a testar.

Nuvem (grátis, sem cartão; todas usam o print fora do PC):

| Provedor | Visão | Limite grátis | Nota |
|---|---|---|---|
| Gemini 3.1 Flash-Lite (já no combo `mcp-codemode-nuvem`) | sim | 500 req/dia, 10 a 15 RPM | Conteúdo do plano grátis é usado para melhorar produtos Google; modelo sai do ar em 07/05/2027 (substituto 3.5 Flash-Lite) |
| Groq Llama 4 Scout | sim | ~30 RPM, cota diária baixa de tokens | Cada imagem conta 2048 tokens |
| NVIDIA NIM (Llama 3.2 90B Vision, Nemotron VL) | sim | ~40 RPM | Chave nova às vezes dá 404 |
| OpenRouter `:free` | rotativo | 50 req/dia | Lista muda; fora do combo por decisão do dono |

Regra do projeto: `LocalMedia` só fala com destino local ("sem rota alternativa") e o modo nuvem de 05/11 cobre texto do chat,
não imagem de tela. Print vai com dado pessoal (extratos, conversas). **Mandar print à nuvem é exceção nova** e exige
aprovação do dono registrada em `docs/seguranca-excecoes.md`.

## Gemma 4 12B QAT como modelo único (chat + visão), medido em 04/12

Servidor avulso na 8090 (`--parallel 2`, ctx 65536, KV q8_0, GPU livre). Dados: `dados/avaliacao-chargar-2026-12-04/gemma12b-qat.json`
e `dados/visao-concorrencia-2026-12-04/concorrencia-gemma12b.json`.

| Teste | Gemma 4 12B QAT | Referência |
|---|---|---|
| Corpus `modelo.jsonl` (36 execuções) | 36/36, 0 alegação falsa, 0 lacuna, mediana 1,66 s | Gemma 26B 36/36; Qwen 9B 33/36 |
| Visão, 4 prints, pergunta dirigida | 12/12, ~2 s por print | Gemma 26B 25 a 51 s |
| Concorrência texto+texto, texto+visão, visão+visão (3 rodadas) | 0 erro; pior caso 2,05 s | roteador atual: texto preso 9 a 10 s |

Ressalvas: `mod-sem-01` chamou `pc_buscar_arquivo` 8 vezes em laço (passou, mas é gasto de ferramenta); a visão repetida caiu abaixo
de 1 s por cache do prompt da imagem, então vale o solo (2,3 s); Telegram e Jarvis reais não foram testados; o teste usou
`--reasoning off` e um único modelo, sem o roteador `models.ini`.

**Conclusão:** serve como modelo único. Troca recomendada: `models.ini` com o 12B QAT + mmproj no lugar do `gemma-64k`/`gemma-128k`,
sem Qwen no caminho da visão. Falta a decisão do dono e a validação real no Telegram.

## Próximos passos

1. (Feito, ver acima: serviu.) Falta aprovar a troca no `models.ini` e validar no Telegram.
2. Se a troca for rejeitada, a visão no Gemma 12B (~7 GB) não coexiste com o Qwen 9B (~10 GB) nos 16 GB; avaliar `--models-max 2`
   só com o Qwen3-VL-4B (2,5 GB + 0,84 GB), que lê bem texto de documento mas erra títulos de janela.

Nota (04/12, fim do dia): os GGUF do Qwen3-VL-4B foram apagados do `~/llama/models` depois da decisão pelo Gemma 12B; os dados acima ficam como registro.
