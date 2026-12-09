# Visão do Qwen (mmproj) e concorrência no roteador local, 04/12/2026

Débito 48. Script: `scripts/avaliar_visao_concorrencia.py`. Servidor: `llama-server` em modo roteador (`--models-max 1`,
`parallel = 1`), porta 8080. Prints **reais** da tela do PC, tirados pela ferramenta `pc_print` do MCP `casa` (cliente
do projeto). Os PNG ficam em `var/visao-prints/` (fora do git: mostram a tela do dono). Dados: `dados/visao-concorrencia-2026-12-04/`.

## Visão: Qwen 3.5 9B (mmproj Q8_0) contra Gemma (`gemma-64k`)

4 prints da mesma tela densa (conversa do Claude à esquerda, Telegram `ChargarPC` no meio, PDF de extrato à direita).
Verdade-base conferida por mim no print 1.

**Pergunta aberta** (a padrão do `pc_print`, teto de 700 tokens): os dois estouram o teto e a descrição para na primeira
janela. Qwen 19 a 26 s, Gemma 25 s (51 s na primeira, com a troca de modelo). Cobertura de textos visíveis em 15 itens
contados por palavra-chave: Qwen 4 a 5, Gemma 2 a 8 (média 4,75 contra 4,25). Empate; o Qwen nunca chegou ao PDF.

**Pergunta dirigida** (3 itens curtos):

| Item | Qwen | Gemma |
|---|---|---|
| Título do PDF à direita ("Account Statement") | 0/4 (devolveu o título da janela) | 3/4 (uma vez só "investment..." do cartão do arquivo) |
| Contagem de mensagens novas do chat (5, 6, 7) | 4/4 coerente | 4/4 coerente |
| Título da conversa à esquerda | 0/4 (devolveu `central-ia`, do menu) | 4/4 |
| Tempo | 6 a 15 s | 9 a 31 s |

Só o print 1 foi conferido por mim; as contagens 6 e 7 dos prints 3 e 4 são as que os dois modelos deram e coincidem.

**Leitura:** o mmproj do Qwen lê texto e UI, mas localiza pior (confunde painel e título) e é mais rápido. Para o `pc_print`
("o que a tela mostra"), o Gemma é mais confiável nesta amostra; o Qwen só vale se a pergunta for sobre texto simples.
Amostra: 1 cena, 4 prints, 3 perguntas. Não cobre foto nem print pequeno.

## Concorrência (Telegram + Jarvis), 3 rodadas por cenário

Dois pedidos simultâneos; o primeiro é texto curto no Qwen (segundos).

| Cenário | Pedido de texto | Segundo pedido |
|---|---|---|
| Qwen texto + Qwen texto | 1,2 a 2,9 s | 1,2 a 2,8 s (serializa, sem erro) |
| Qwen texto + Qwen visão | 1,2 a 1,5 s | 15 a 21 s (o texto não ficou preso atrás da visão) |
| Qwen texto + **Gemma** visão | 1,3 s, depois **9 a 10 s** | **51 s** em todas as rodadas |

Nenhum erro nem timeout (300 s). O cenário ruim é o atual de produção: `LocalMedia` (`telegram_media.py`) fixa a visão em
`gemma-64k` enquanto o chat usa Qwen; com `--models-max 1` cada print força trocar de modelo, e o texto que chega durante a
troca espera 9 a 10 s. Com a visão no próprio Qwen não há troca (visão 15 a 21 s contra 51 s).

## Decisão pendente do dono

- **Manter Gemma na visão** (acerto maior, custo de ~50 s por print e 9 a 10 s de espera do texto concorrente), ou
- **Trocar a visão para o Qwen** (sem troca de modelo, 3x mais rápido, mas erra título/painel em pergunta dirigida).
- Meio-termo não testado: `--models-max 2` se couber na VRAM (16 GB; Gemma MoE com CPU-MoE e Qwen Q6_K), ou `qwen-16k` com mmproj dedicado.

Não testei Telegram real, Jarvis real nem a VM e5; a concorrência foi simulada com dois clientes diretos no roteador do PC.
