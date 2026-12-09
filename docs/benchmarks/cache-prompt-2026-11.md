# Janela Chargar: diagnóstico de latência em 13/11/2026

## Evidência observada

Pedido do dono: investigar lentidão ao abrir um aplicativo pela janela. Somente
logs técnicos foram extraídos; sem prompts, respostas ou credenciais no relatório.

| Registro e5 (UTC) | Total | Descoberta | Modelo | Ferramentas | Rodadas |
|---|---:|---:|---:|---:|---:|
| 20:45:40, pergunta simples | 3,9 s | 2,7 s | 1,2 s | 0,0 s | 1 |
| 20:46:11, pedido de abertura | 17,5 s | 0,0 s | 16,8 s | 0,8 s | 2 |

O pedido de abertura aguardava cartão: os 0,8 s não são o tempo de abrir o
aplicativo no PC. Incluem o caminho de ferramenta que prepara a aprovação.
O cronômetro do runtime começa dentro da execução, portanto não mede eventual
espera na fila. A página também revela a resposta aos poucos, por até quatro
segundos; isso pode acrescentar demora percebida depois da resposta pronta.

No llama-server ativo no WSL, a sequência correspondente por ordem e duração é:

| Task | Prompt avaliado | Tempo de prompt | Geração | Total do modelo |
|---|---:|---:|---:|---:|
| 162, pergunta simples | 21 tokens | 0,605 s | 0,448 s | 1,054 s |
| 179, primeira rodada do pedido | 7.046 tokens | 14,669 s | 0,488 s | 15,157 s |
| 206, rodada após ferramenta | 66 tokens | 0,667 s | 0,652 s | 1,319 s |

Os logs dos dois serviços não compartilham um ID de requisição. A associação
dessas tasks ao pedido é uma correlação por sequência e duração; os totais e5
e as métricas do llama-server são observações diretas.

## Causa e limites da conclusão

O gargalo observado foi prefill: processar contexto antes de gerar a chamada.
Não foi o clique, a entrega da página ou a execução da abertura. A geração em si
levou aproximadamente meio segundo na primeira rodada.

`HybridTools.select_for_message` recomeça a seleção em `notion` a cada mensagem;
o pedido de abertura acrescenta ferramentas de `casa`. `definitions` muda a lista
de ferramentas enviada ao modelo, alterando o prefixo do prompt. A evidência é
compatível com perda de reaproveitamento do prefixo nessa troca: 7.046 tokens
avaliados na primeira rodada, contra 66 na seguinte. Não prova que o cache esteja
globalmente desligado: a rodada seguinte e a pergunta simples reaproveitaram contexto.

O cache de resultados de leitura não elimina esse custo de processamento do prompt.
O servidor usa o preset de 65.536 tokens, KV q8_0 e dez camadas MoE na CPU. Nenhum
parâmetro, modelo, limite de contexto ou política de nuvem foi alterado nesta investigação.

## Próxima medição

Esta é uma medição oportunística de duas mensagens, não o ensaio de vinte
mensagens/ três grupos previsto na Task 3. Ainda faltam comparar assunto estável,
assuntos alternados e histórico cheio, e então avaliar a Task 4 (seleção estável
por sessão) com antes/depois. Não há ganho de latência atribuído a essa mudança.

Fontes locais: journal técnico de `central-ia-chargar` na e5 e
`/home/usuario/llama/server.log` no WSL. Não usar o log antigo do
llama-server Windows: ele não é o processo que atende atualmente.

## Após prefixo estável + aquecimento (13/11/2026, commit a656332)

`casa`/`notion` anunciados sempre, em ordem fixa; aquecimento de 1 token no start e no `/zerar`
(`CHARGAR_WARMUP=0` desliga). Uma sequência medida logo depois do deploy:

| Mensagem | Antes | Depois | Modelo | Ferramentas |
|---|---:|---:|---:|---:|
| "Oi" | 3,9 s | 0,7 s | 0,7 s | 0,0 s |
| "abrir youtube" | 17,5 s | 3,7 s | 3,0 s | 0,8 s |
| resposta seguinte | — | 1,9 s | 1,9 s | 0,0 s |

No `server.log` do llama aparece um prefill de 6.999 tokens (16,0 s) logo após o restart, atribuído ao
aquecimento por tamanho e horário (sem ID comum). As mensagens seguintes avaliaram de 10 a 164 tokens.

Limites: uma sequência só; sem assuntos alternados, histórico cheio nem ociosidade longa. O custo é um
prompt-base maior (~7k tokens) em toda mensagem, válido enquanto o slot do llama-server não for evictado.
Task 4 (grupos acumulados por 10 min) fica dispensada para `casa`/`notion`; reavaliar só para os grupos
extras (web, obsidian) se a medição completa mostrar perda de cache.

## Medição automatizada pela janela (13/11/2026, após da1a0fc)

`scripts/medir_cache_prompt.py` fala com a janela por WebSocket (só leituras, `/zerar` entre grupos,
10 min ocioso). Tempo na parede por mensagem, uma rodada:

| Grupo | Resultado |
|---|---|
| Estável (7: oi, tudo bem?, capital da França…) | 0,82 a 1,15 s |
| Alternado: oi / agenda / oi de novo / web / valeu / tarefas / obrigado | 1,5 / 4,2 / 1,3 / **10,8** / 1,8 / 2,5 / 0,9 s |
| Depois de 10 min parado: "que horas são no PC?" / "oi" | 4,7 s (2 rodadas, ferramenta `agora`) / 0,8 s |

No `server.log` do llama durante toda a rodada (25 prefills registrados) só houve um prefill grande:
3.564 tokens, 5,9 s, compatível com a entrada do grupo `web` (única busca da rodada). Todos os outros
avaliaram de 1 a 141 tokens (0,25 a 1,4 s). O cache sobreviveu aos 10 min ociosos.

Conclusão: com `casa`/`notion` sempre anunciados e aquecimento, trocar de assunto entre casa/notion não
anula o cache. Grupos extras (web, obsidian) ainda custam um prefill parcial na primeira vez (~6 s no caso
medido); a Task 4 só valeria para eles e não é necessária agora. Limites: uma rodada, histórico curto
(zerado entre grupos), sem "histórico cheio" nem concorrência com outro cliente do llama-server.
