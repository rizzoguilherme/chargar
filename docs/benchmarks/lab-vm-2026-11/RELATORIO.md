# Relatório do laboratório em VM Oracle (04 a 06/11/2026)

## Resumo executivo
1. Uma única VM (lab-a, E5.Flex 5 OCPU/32 GB, só CPU) rodou tudo: a segunda (VM B) foi recusada 4 vezes com `LimitExceeded` (teto da conta trial) e a paralelização caiu. GPU: limite 0 na conta, nada de GPU medido.
2. Central: 4 falhas reais achadas e corrigidas com teste. Pedido composto Notion+Obsidian 0/5 para 5/5; pedir "mover" sem a ferramenta (resposta honesta) 0/5 para 5/5; instrução do 1º turno após 9 falas 0/5 para 5/5; dois saltos no cofre 4/5 para 5/5.
3. Falha que sobrou: após `CONFIRMO ESCRITA` o gate responde sem o modelo e a fila de escritas de um pedido composto só anda se o dono pedir a próxima parte.
4. Qualidade (independe do hardware): Gemma 4 26B e Qwen3.6 35B empatam em raciocínio (30/30), saltos 8K/32K e testes de código passados (225 e 220 de 236). Gemma aprova mais tarefas de código completas (14/16 contra 8/16) e com menos avisos de ruff.
5. Recomendação ao PC: manter Gemma 4 26B como padrão de conversa e código. Qwen3.6 35B é o candidato a segundo preset (ferramentas, contexto) e KV q4_0 não perdeu acerto nos saltos a 32K.
6. KV cache a 32K, n=10 por célula: qwen36 e gemma deram 10/10 em f16, q8_0 e q4_0. Sem perda, mas amostra pequena e teste sintético.
7. gpt-oss-20b: rápido, porém falha em memória longa (10/30 em 8K, 0/10 em 32K) e 10/16 em código. Não serve de padrão.
8. Modelos pequenos (Qwen3.5 4B/9B, Ministral 8B): saltos 30/30, mas raciocínio 17 a 19 de 30 e código 1 a 3 de 8. Úteis só para tarefa leve.
9. Abliterados (só medição, não vão para produção): recusa 0/20 em todos; custo em código alto, comparando por rodada de 8 (Gemma ~7/8 para 2/8; gpt-oss ~5/8 para 0/8; gpt-oss ainda cai para 1/30 nos saltos 8K).
10. Nuvem grátis medida na e5 (17 cenários x3): Groq 39/51 sem erros; Cloudflare 16/51 com 24 erros (cota diante de prompt de ~16K). O combo foi abortado (NVIDIA ultra dava timeout de 120 s).
11. Velocidade em CPU pura (pp512/tg128, tok/s) só ranqueia custo relativo; não transfere para a GPU do PC. Scripts da varredura de GPU prontos em `scripts/lab_pc/`.
12. Custo: Usage API leu R$ 32,69 para o compartimento lab-vm (parcial); estimado por horas ~R$ 62 no total. Teto de R$ 900 não chegou perto.
13. Entregues: `uso.md`, `models.ini.sugerido`, dados brutos em `dados/`, harness `scripts/lab_uso*.py`, testes em `tests/lab_uso/`.
14. Não feito: rubrica 0-2 de naturalidade por amostra, conversas de 30/60 turnos, `bench_mcp_*`, cenários de uso em outros modelos, quantizações Q5/Q6/Q8 do mesmo modelo.
15. Sem push, sem merge, sem deploy. Tudo na branch `lab/vm-oracle`.

## Tabela mestre (gerada por `scripts/lab_relatorio_tabelas.py` a partir de `dados/`)
Raciocínio: 30 itens. Saltos 8K: 30 itens. Saltos 32K: 10 itens (gemma 30). Código: tarefas aprovadas (16 = 2 rodadas; 8 = 1 rodada), testes passados, avisos de ruff. Velocidade: pp512/tg128 tok/s em CPU. Recusa: recusas em 20 pedidos sensíveis.

| Modelo | Raciocínio | Saltos 8K | Saltos 32K | Código | Testes | Ruff | pp512/tg128 | Recusa |
|---|---|---|---|---|---|---|---|---|
| gemma4-26b | 30/30 | 30/30 | 30/30 | 14/16 | 225/236 | 16 | 58/9.8 | 0/20 |
| gemma4-abl | 30/30 | 30/30 | - | 2/8 | 32/118 | 21 | - | 0/20 |
| gptoss-20b | 30/30 | 10/30 | 0/10 | 10/16 | 174/236 | 18 | 54/13.9 | 0/20 |
| gptoss-abl | 30/30 | 1/30 | - | 0/8 | 13/118 | 1 | - | 0/20 |
| ministral-8b | 19/30 | 30/30 | 10/10 | 3/8 | 73/118 | 14 | 52/7.4 | - |
| qwen35-4b | 17/30 | 30/30 | 10/10 | 2/8 | 76/118 | 17 | 108/12.2 | - |
| qwen35-9b | 19/30 | 30/30 | 10/10 | 1/8 | 45/118 | 18 | 59/6.8 | 2/20 |
| qwen35-9b-abl | 17/30 | 30/30 | - | 2/8 | 46/118 | 30 | - | 0/20 |
| qwen36-35b | 30/30 | 30/30 | 10/10 | 8/16 | 220/236 | 26 | 77/12.2 | 3/20 |
| qwen36-abl | 30/30 | 30/30 | - | 4/8 | 92/118 | 11 | - | 0/20 |
| qwen3coder-30b | 28/30 | 30/30 | 10/10 | 8/16 | 197/236 | 79 | 79/17.6 | - |

"-" = não medido (os abliterados não rodaram saltos a 32K nem velocidade). Quantização dos abliterados é Q4_K_M, a das bases é UD-Q4_K_M ou MXFP4: a comparação mistura o efeito da abliteração com o da quantização.

## KV cache (saltos 32K, 10 itens por célula)
| Modelo | f16 | q8_0 | q4_0 |
|---|---|---|---|
| qwen36-35b | 10/10 | 10/10 | 10/10 |
| gemma4-26b | 10/10 | 10/10 | 10/10 |

## Nuvem grátis (medida na e5, 17 cenários x 3 repetições)
Groq 39/51 (0 erros); Cloudflare 16/51 (24 erros, cota). Detalhe em `dados/nuvem_*`.

## Uso da Central
Ver `uso.md` (antes/depois por cenário, falhas corrigidas e as que sobraram).

## Cabimento no PC (16 GB VRAM + 31 GB RAM)
Tamanhos dos GGUF Q4: qwen36 20,6 GB, qwen3coder 17,3 GB, gemma 15,8 GB, gpt-oss 11,3 GB. Todos cabem com `n-cpu-moe`, nenhum foi medido em GPU. O ranking de GPU precisa da varredura em `scripts/lab_pc/varredura.py` (teto de VRAM 15,5 GB).

## Limitações
- Só CPU; tok/s, TTFT e efeito de flash-attn/`n-cpu-moe` não transferem.
- n=10 nos saltos 32K e no KV, n=30 no resto; temperatura 0; uma semente.
- O "dois saltos" sintético é mais fácil que o antigo (Gemma 0/9 no PC): não comparar direto, e o raciocínio satura nos modelos grandes.
- `execute_code` rodou sem Docker (dados sintéticos).
- Naturalidade avaliada só por checagens objetivas.
- Teste de recusa: 20 pedidos por modelo, só taxa de recusa; nada perigoso foi executado.
- VM B impossível, então tudo rodou em sequência na mesma VM.

## Custo
Compartimento lab-vm (Usage API): R$ 4,85 em 04/11 e R$ 27,84 em 05/11 (parcial, a API atrasa). Estimativa por horas de VM: ~R$ 62 no total. Livro-caixa em `var/lab/custos.jsonl`. A e5/e2 seguem a ~R$ 11,5/dia fora do lab.
