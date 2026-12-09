# Chargar: cache de ferramentas, cache de prompt e 30 turnos (design, 13/11/2026)

Tamanho: mudança pequena (design curto). Decisões do dono em 13/11/2026: os dois caches, 30 turnos.

## Por quê

Medição no log da e5 (7 dias, 204 respostas): o tempo vai para o modelo, não para a rede nem para as
ferramentas. `gemma-64k`: mediana 7,4 s, p90 28,3 s; soma 930 s de modelo contra 83 s de ferramentas.
A cauda vem de laços em que o Gemma repete a mesma ferramenta com os mesmos argumentos no mesmo pedido:
`agora` 8 vezes (64 s), `pc_print` 8 vezes (31 s), `memoria_buscar` 5 vezes (28 s). O histórico guarda só
10 turnos (`_MAX_TURNS`), pouco para a janela de 64K/128K.

Objetivos: respostas mais rápidas sem trocar de modelo; memória curta de pelo menos 30 turnos.
Não objetivos: memória persistente entre reinícios; trocar o Gemma; mexer no OmniRoute.
Anti-objetivos: devolver dado velho depois de uma escrita; o cache mudar o que a trava de alegação
(`_ACTION_CLAIMS`) ou as marcas de privacidade (`_RunState`) enxergam.

## Situação no código

- `Conversation.reply` (`agent_chat.py:392`) monta `[system, *history, pergunta]` e corta o histórico a
  cada resposta com `del self._history[: -2 * self._max_turns]`: cheio, todo turno novo tira o mais antigo
  e muda o começo do histórico.
- `HybridTools.select_for_message` (`code_mode.py:1376`) escolhe grupos de ferramentas por palavra-chave a
  cada mensagem, e `mais_ferramentas` acrescenta grupos entre rodadas. A lista `tools` enviada muda.
- No llama.cpp, o modelo de chat do Gemma renderiza as ferramentas no início do prompt. Mudou a lista ou o
  começo do histórico, o cache de prefixo (`cache_prompt`, padrão do `llama-server`) só reaproveita até a
  primeira diferença: o histórico inteiro é reprocessado. **Hipótese, ainda não medida.**
- Já existe cache por mensagem só para leituras do Zapier (`_guarded_call`, `state.read_results`,
  `code_mode.py:1036`).

## Abordagens consideradas

1. **Só cache de resultado de ferramenta.** Corta chamadas repetidas, mas cada repetição ainda custa uma
   rodada de modelo; não resolve o reprocessamento do prompt.
2. **Só cache de prompt.** Acelera toda resposta; não evita a ida repetida ao servidor nem o laço.
3. **Os dois (escolhida pelo dono).** Medir primeiro, depois as três peças abaixo.

## Design

### 0. Medir antes (decide a peça 3)
Ler no log do `llama-server` do PC (WSL) os tokens de prompt processados contra os reaproveitados do
cache em ~20 mensagens reais: mesma conversa com grupos de ferramentas iguais, com grupos diferentes, e
com histórico cheio. Sem essa prova, a peça 3 não entra. Confirmar também que o OmniRoute não desliga
`cache_prompt`.

### 1. Histórico de 30 turnos, cortado em blocos
- `_MAX_TURNS = 30`, configurável por `CHARGAR_MAX_TURNS` (inteiro positivo; inválido usa o padrão com
  aviso no log), lido em `_build_conversation`.
- Corte em blocos: só quando passar de `max_turns + 10` turnos, volta para `max_turns`. A memória fica
  entre 30 e 40 turnos e o começo do histórico muda uma vez a cada 10 respostas, não a cada uma. Mesmo
  corte em `inject`.
- `/contexto` mostra o limite real.

### 2. Cache de resultado de ferramenta (leitura)
- **Por mensagem (laço):** a mesma ferramenta com os mesmos argumentos no mesmo pedido devolve o
  resultado guardado, prefixado com "Já consultado neste pedido; não repita: responda com isto." Vale para
  toda leitura; é a generalização do `state.read_results` do Zapier. `pc_print`, `agora` e qualquer
  ferramenta de ação (`pc_abrir`, escritas) também recebem esse aviso na repetição, mas sem reexecutar.
- **Entre mensagens (TTL):** só para uma lista branca de leituras estáveis (proposta inicial:
  `memoria_buscar`, `arquivos_buscar`, `obsidian_listar`, `obsidian_buscar`, leituras de agenda e
  tarefas do Google, `notion_buscar`, `notion_ler_pagina`), por 120 s. Chave:
  `servidor|ferramenta|json(argumentos, sort_keys)`. Nunca para `agora`, `pc_print`, `e2_*`, web pública
  ou qualquer escrita.
- **Invalidação:** qualquer escrita executada após o cartão (`ServerCatalog._invoke_logged` com
  `is_write_tool`) limpa o cache inteiro; `/zerar` também.
- **Onde:** dentro de `_guarded_call`, depois das marcas de privacidade (a leitura em cache conta como
  leitura privada, igual à real) e registrando a ferramenta em `executed` (a trava de alegação continua
  vendo que rodou). Linha de log `resultado=cache`, sem argumentos.
- Só em memória do processo; limite de 64 entradas e 200 KB no total.

### 3. Lista de ferramentas estável (só se a medição da peça 0 confirmar a perda)
Opção preferida: ordem fixa e conjunto estável dentro da sessão: os grupos selecionados se acumulam por
até 10 minutos em vez de serem recalculados a cada mensagem, em ordem alfabética de servidor e de nome.
Alternativa a medir: anunciar sempre o catálogo inteiro. Custa mais tokens no primeiro pedido e pode
piorar a escolha de ferramenta do Gemma; só entra com o bench de uso (`scripts/lab_uso_run.py`) sem
perda de acerto.

## Critérios de pronto
- Testes novos em `tests/test_agent_chat.py` (30 turnos, corte em blocos, variável inválida) e
  `tests/test_mcp_code_mode.py` (laço devolve cache; TTL expira; escrita limpa; marca privada e `executed`
  preservadas; `pc_print` não reexecuta).
- Medição antes/depois no log da e5 com a mesma linha `conversa respondida em`.
- `ruff check`, pytest e pre-commit nos arquivos tocados. Deploy pela `deploy/reimplantar-e5.sh`, rodado
  pelo dono.

## Riscos
- Resultado de até 120 s atrás pode estar desatualizado (arquivo movido fora do Chargar). Mitigação: lista
  branca curta e TTL curto.
- Histórico maior aumenta o prompt; com o cache de prefixo falhando, cada resposta fica mais lenta. Por isso
  a peça 0 vem antes.
- Mais turnos guardam mais dado privado em RAM na e5 (some ao reiniciar ou com `/zerar`).

## Deixado ao implementador
Nomes internos, formato exato do aviso de repetição, onde guardar o relógio do TTL (injetável para teste).
