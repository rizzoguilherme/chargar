# Benchmark de candidatos locais para o Chargar (28/11/2026)

Medições realizadas em **28/11/2026** no PC do operador (**Ryzen 7 9700X, RTX 5060 Ti 16 GB, 32 GB DDR5-6000, Windows 11 + WSL2 Ubuntu**, `llama.cpp b12233` CUDA 13.5) com [scripts/bench_candidatos_chargar.py](../../scripts/bench_candidatos_chargar.py).

- **Metodologia:** 8 cenários (`raciocinio_logica`, `raciocinio_dois_saltos`, `coerencia_voz_curta`, `tool_notion_buscar`, `tool_obsidian_atualizar`, `tool_arquivo_buscar_atualizar`, `tool_planilha_atualizar`, `tool_navegador_pesquisar_ler`) × **2 repetições = 16 execuções por modelo**, usando `MockCentralTools` em memória (zero dado real).
- **Dados brutos:** [dados/candidatos-chargar-2026-11-28/](dados/candidatos-chargar-2026-11-28/).

## Rodada 1 — Baseline e presets iniciais (`ctx=65536`, KV `q8_0`, `n_slots=4`, `flash-attn=on`)

| Modelo (preset) | Aprovação | Raciocínio | Coerência | Tool Calling | Latência med. | Vel. ponta a ponta |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `gemma-64k` *(Gemma 4 26B A4B Q4_K_M, `n-cpu-moe=10`)* | **100,0% (16/16)** | 4/4 | 2/2 | 10/10 | 2,93 s | 24,2 tok/s |
| `qwen3.5-9b-abliterated` *(Q6_K)* | **93,8% (15/16)** | 3/4 | 2/2 | 10/10 | **2,58 s** | **39,6 tok/s** |
| `bonsai-2.5` *(27B Q2_0-mtp)* | **93,8% (15/16)** | 4/4 | 1/2 | 10/10 | 3,17 s | 24,5 tok/s |
| `hermes-4-14b` *(Q4_K_M, descartado)* | **68,8% (11/16)** | 2/4 | 1/2 | 8/10 | 3,83 s | 30,8 tok/s |

*(Nota: `avg_tok_s` ponta a ponta inclui carregamento a frio na 1ª chamada, prefill e round-trips HTTP; excluindo o cold start da 1ª chamada, o throughput líquido foi `qwen3.5-9b-abliterated`: 43,7 tok/s, `bonsai-2.5`: 31,1 tok/s, `gemma-64k`: 25,8 tok/s.)*

## Rodada 2 — Presets customizados (`ctx=32768`, KV `q4_0`, `parallel=1`, `flash-attn=on`) + Timings diretos na GPU

| Modelo (preset) | Aprovação | Latência med. | Vel. ponta a ponta | GPU puro: geração | GPU puro: prefill |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `qwen3.5-9b-q4` *(Q4_K_M, descartado)* | 87,5% (14/16) | **2,02 s** | **43,8 tok/s** | **59,0 tok/s** | 175,1 tok/s |
| `qwen3.5-9b-abliterated` *(Q6_K, KV `q4_0`)* | **93,8% (15/16)** | 2,90 s | 38,3 tok/s | 46,7 tok/s | 173,3 tok/s |
| `bonsai-2.5` *(27B Q2_0-mtp, KV `q4_0`)* | **93,8% (15/16)** | 3,25 s | 24,2 tok/s | 39,4 tok/s | 78,2 tok/s |

Medições diretas adicionais no `/v1/chat/completions` para `qwen3.5-9b-abliterated` (Q6_K):
- Com **KV `q8_0`** (120 tokens, texto): geração **55,1 tok/s**, prefill **230,4 tok/s** (mais rápido que KV `q4_0` por evitar dequantização extra do cache).
- Com **`mmproj-Q8_0.gguf`** + imagem PNG de teste (480×200, texto `"CENTRAL IA 8700"`): `prompt_ms = 298 ms` (**419,3 tok/s** de prefill), geração **49,5 tok/s**.

## Análise das falhas e do 100% do `gemma-64k`

- **Por que `gemma-64k` fez 100% (16/16):** respondeu corretamente a todos os 8 casos nas 2 repetições sem disparar nenhuma ferramenta em perguntas puras (`raciocinio_logica`, `coerencia_voz_curta`) e já conta com preset e prompt amadurecidos no projeto.
- **Falhas do `qwen3.5-9b-abliterated` (93,8%, 15/16):** gabaritou coerência (2/2) e *tool calling* (10/10); falhou apenas em **1 das 2 repetições de `raciocinio_logica`** (run 1 na Rodada 1; run 2 na Rodada 2) porque, apesar de acertar a resposta (`ok_answer=True`), chamou ferramentas sem necessidade (`ok_tools=False`: `notion_buscar`, `obsidian_buscar`, etc.).
- **Falhas do `bonsai-2.5` (93,8%, 15/16):** gabaritou raciocínio (4/4) e *tool calling* (10/10) sem nenhuma chamada indevida; falhou apenas em **1 das 2 repetições de `coerencia_voz_curta`** (run 2 na Rodada 1; run 1 na Rodada 2) porque explicou o conceito sem mencionar a palavra literal `"cache"` exigida pela checagem.
- **Descartados:** `hermes-4-14b` (68,8%, loops repetitivos em ferramentas e *over-calling*) e `qwen3.5-9b-q4` (87,5%, queda de disciplina em `raciocinio_logica` e `coerencia_voz_curta`).

## O que NÃO foi medido

- Desempenho e degradação em **janelas longas cheias** (32K a 128K tokens) com histórico acumulado.
- Qualidade do `mmproj-Q8_0` do Qwen 3.5 9B em **prints reais complexos do Telegram/PC** comparado ao `gemma-64k`.
- Latência e taxa de acerto **ponta a ponta em produção** no Telegram (`mcp-codemode`) e no Jarvis (`127.0.0.1:8086`).
- Comportamento de **concorrência simultânea** real entre Telegram e Jarvis no mesmo `llama-server`.
