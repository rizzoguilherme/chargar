# Chargar completo no PC (pipeline da e5 rodando local, com cartões)

Data: 01/12/2026. Estado: **desenho para aprovação do dono**. Nada foi construído.

## Intenção

O dono quer o Chargar do PC mais fluido. A volta Jarvis → e5 (GCP) → modelo → MCP do PC custa 2,3 a
2,8 s para um texto trivial e 10,9 s numa ação, com 31 s na primeira chamada fria (medidos em
01/12). O `chargar_local` (`127.0.0.1:8086`) responde em 0,3 s, mas **não executa ação**: sem
`.env/mcp-casa.key` e com a URL errada ele não tem ferramentas, e o modelo afirma ações que não fez
(testado: "Abrindo o Google." e nada abriu). Ligar o token (`~/.oci/keys/mcp_casa.key`) direto no
`chargar_local` pularia o cartão do `write_gate`, que só existe no pipeline do Chargar, e violaria o
`AGENTS.md` ("escrita só pelo cartão do `write_gate`").

## Meta

Rodar no PC o **mesmo pipeline** do Chargar (`telegram_runtime.build_poller`: roteamento de
ferramentas em `code_mode.py`, `write_gate`, trava `_ACTION_CLAIMS`) apontando para o `llama-server`
local, de modo que `POST /voz` em `127.0.0.1:8086` execute ações de verdade, com cartão na HUD.

## Fora do escopo

- Tirar a e5 do ar: ela segue como caminho padrão e reserva do Jarvis.
- Trocar modelo, OpenBot ou `cua-driver`.
- Novos tipos de escrita ou mudança nas faixas de perigo.

## Anti-metas

- Qualquer escrita sem cartão aprovado pelo dono.
- Dois consumidores do mesmo token do bot do Telegram (erro 409).
- O modelo local afirmar ação sem ferramenta e isso chegar ao dono como feita.

## Fatos verificados

- `build_poller` já aceita `window: AvatarHub` e entrega o cartão (`card`) e a decisão (`decision`) pelo
  canal `/ws/avatar`; a decisão exige o IP em `AVATAR_DECISION_PEER` (`telegram_runtime.py:1109`).
- A HUD do Jarvis já recebe cartões desse canal e só aceita clique físico (`palmas/aprovacao.py`,
  commit `a6de164` no repositório do Jarvis); hoje ela conecta na e5 (`janela.key`, porta 8765).
- O pipeline exige `TelegramConfig` (token do bot e dono) e `OMNIROUTE_URL` para a conversa; o
  `/voz` roda dentro do mesmo processo (`voz_http.start_voice_server_from_env`).
- O MCP `casa` do PC escuta no IP da Tailscale (`<IP-PC>:8700`), não em `127.0.0.1`.
- Redis (`:6379`) e `llama-server` (`:8080`/`:8083`) já estavam no ar; GPU com 15,7 de 16,3 GB em uso.

## Não verificado (viram o primeiro passo)

1. O pipeline completo roda no PC contra o `llama-server` local (formato de ferramentas, contexto de
   64K, latência por turno com o prompt completo de ferramentas, hoje de ~7 mil tokens).
2. Um bot do Telegram de **teste** basta para satisfazer `TelegramConfig` sem tocar o bot de produção.
3. A resposta local a "abra o Google" chama `pc_abrir` de fato (tela conferida).

## Resultado da Tarefa 1 (02/12/2026, `scripts/spike_chargar_pc.py`)

1. Pipeline roda no PC com `qwen3.5-9b-abliterated` local e bot de teste: **verificado**.
2. Bot de teste satisfaz `TelegramConfig`: **verificado**.
3. "abra o Google para mim": **falhou**. Em 9 rodadas de ferramenta (modelo 16,3 s, ferramentas 0,2 s) o Qwen
   escreveu a chamada de `pc_abrir` como texto em vez de executá-la; nada abriu. Turno total 48 s, dos quais
   ~32 s são o envio síncrono ao Telegram de teste dentro de `/voz`.
4. `gemma-64k` (mesmo spike, `SPIKE_MODELO=gemma-64k`): **também falhou**. 9 rodadas, modelo 23,9 s,
   ferramentas 0,2 s; a trava `_ACTION_CLAIMS` pegou a alegação sem execução e a resposta final foi um
   pedido de desculpa ("falha ao processar o comando"). Turno total 98,9 s (carga fria do modelo + envio
   ao Telegram de teste). Nada abriu.

5. **Causa raiz (investigada com sonda da resposta crua):** os modelos chamam as ferramentas certo
   (`search_tools`, `execute_code`), mas o filho do `execute_code` morre no Windows: `_CHILD_SOURCE`
   (`code_mode.py:221`) faz `import resource` (só Linux) e `_CHILD_ENV` usa `PATH=/usr/bin:/bin`. Todo
   script volta "Erro: o script terminou sem resposta" e o modelo desiste ou alega. Com o filho
   contornado só na sonda (sem `resource`), o script rodou e o erro passou a ser do modelo: usou
   `mcp.call('search_tools', 'pc_abrir', ...)` (assunto no lugar do servidor `casa`). Docker Desktop
   (`MCP_SANDBOX=docker`) está instalado mas com o daemon desligado.

6. **Com `MCP_SANDBOX=docker`** (Docker Desktop ligado, imagem `python:3.12-slim`): o `execute_code` roda
   no PC. Qwen, "abra o Google para mim": 6 rodadas, modelo 7,5 s, ferramentas 2,9 s, conversa 10,4 s,
   turno 27 s (antes 48 s; o resto é o envio ao Telegram de teste). O modelo errou o servidor duas vezes
   (`brave`, `search_tools`), a descoberta o corrigiu e ele chamou
   `mcp.call("casa", "pc_abrir", {"alvo": "app:google"})`, que devolveu "Concluído.". **Não houve janela
   nova** (só o Chrome que já existia): `app:google` não é um alvo válido, então "abriu" não está provado.

7. **Por que o Qwen "chamou e não abriu":** `pc_abrir` só aceita `app:<nome>` da lista fechada (`APPS`,
   `arquivos_tools.py:63`) ou URL https; `app:google` é recusado ("aplicativo fora da lista"). Em 3
   rodadas com sandbox docker o Qwen insistiu em `app:google`, errou o nome do servidor várias vezes e,
   sem sucesso, chamou `maestri_abrir` (abriu o Maestri sem ser pedido). Dica no prompt do modo código
   ("URL https; app:google não existe; imprima o retorno") foi testada e **não ajudou**; revertida.
   `gemma-64k` com docker: 4 rodadas, modelo 35,8 s, ferramentas 1,2 s, conversa 37 s (turno 68,6 s com
   carga fria e Telegram de teste); recusa de `app:google chrome` lida, corrigiu para `app:chrome` e a
   ferramenta devolveu "Abrindo na tela do PC: app:chrome". **Primeira ação real executada pelo local.**

8. **Combo de nuvem `mcp-codemode-nuvem` (e5, porta 20128; NVIDIA `nemotron-3-ultra-550b-a55b`)**, mesmo
   spike, chat pela e5 e ferramentas no PC com docker: 3 rodadas, **modelo 89 s** (modelo de raciocínio,
   lento), ferramentas 0,7 s, turno 121 s. Fluxo certo (`search_tools` → `execute_code`), mas chamou
   `pc_abrir` com `app:google` (recusado) **sem guardar o retorno**; o `execute_code` respondeu só
   "Concluído." e o modelo disse "Google aberto, senhor." Falso, e a trava `_ACTION_CLAIMS` não pega porque
   houve chamada de ferramenta. **Defeito comum aos modelos:** o retorno de `mcp.call` só chega ao modelo
   se o script o atribui a `result`; recusa e erro de ferramenta se perdem. O Gemma só acertou porque
   escreveu `result = mcp.call(...)`. Correção candidata (a validar): fazer o `execute_code` devolver
   também o último retorno de `mcp.call`, ou o `mcp.call` falhar em "Recusado:".

Consequência: o `execute_code` não funciona no PC (Windows) hoje; a medição dos modelos acima mede esse
defeito, não a capacidade deles. Falta corrigir o filho no Windows (Docker ou limites alternativos) e
medir de novo. Nenhum dos dois modelos locais executa ação no pipeline do PC. As Tarefas 2–3 não devem
começar antes de achar um modelo (ou formato de ferramenta) que chame `pc_abrir` de fato e de tirar o
envio ao Telegram do caminho de `/voz`.

### Medição com a GPU livre (03/12/2026, `MCP_SANDBOX=docker`)

A ingestão da tesouraria usava o mesmo Qwen em `--parallel 1`; os 14–17 s de "ok" medidos antes eram
fila dela. Com a GPU livre:

| Pedido | Qwen 3.5 9B | Gemma 64k |
|---|---|---|
| "Responda apenas: ok." | 16 s frio (carga), 0,4–0,5 s quente | 52 s frio (troca de modelo), 0,4–0,6 s quente |
| "abra o Google para mim" | 29 s e 14 s | 15 s e 16 s |

Em "abra o Google" nenhum dos dois abriu o Google (conferido nas janelas do Chrome/Edge). O Gemma
disse "o agente do PC não respondeu" (honesto); o Qwen disse "o script disparou a abertura" (alegação
sem prova) e depois acionou `pc_agente`. Latência de conversa deixou de ser problema; o que falta é
**ação correta** (`app:chrome`, não `app:google`). O Qwen também pode ter deixado tarefa de `pc_agente`
pendente no OpenBot: conferir lá.

### Correção de método e foco por intenção (04/12/2026)

- **As medições acima rodaram em modo "só código"** (`search_tools` + `execute_code`), porque o spike não
  definia `MCP_MODE=hibrido`, que é o modo da e5 (`deploy/central-ia-chargar.service`). Corrigido no spike.
- **Causa dos erros do Qwen 9B:** no modo híbrido ele recebe ~40 ferramentas mais `execute_code`; os
  relatos públicos (r/LocalLLaMA: catálogo completo 8%, ranqueado 77%; Qwen 9B "sofre com mais de 5–6
  ferramentas") e o teste direto no llama-server batem: só `pc_abrir` oferecido, 5/5 corretos em ~1 s.
- **Mudança:** `_FOCUS` em `code_mode.py`. Pedido simples "abra X" oferece só `pc_abrir`, sem
  `execute_code`, e a primeira rodada leva `tool_choice: required`. Pedido composto ("abra X e …") e foco
  sem a ferramenta no catálogo seguem com o conjunto completo.
- **Resultado no pipeline (híbrido, 3 rodadas, "abra o Google para mim"):** Qwen 9B mediana 2,1 s, Gemma 64k
  2,2 s, 2 rodadas internas cada, resposta "Abrindo na tela do PC". Primeira rodada paga a carga do modelo
  (5 s Qwen, 24 s Gemma). Abertura na tela não conferida por imagem (a tela do dono estava ocupada).

## Desenho

1. **Processo `chargar_pc`:** módulo fino que carrega `.env` do PC, monta `build_poller` com
   `window=AvatarHub()` e **sem polling do Telegram** (só `/voz` e janela), ouvindo em
   `127.0.0.1:8086` (voz) e `127.0.0.1:8765` (janela).
2. **Configuração do PC** (fora do git): `mcp-servers.json` do PC com o `casa` em
   `http://<IP-PC>:8700` e `token_file` apontando para `~/.oci/keys/mcp_casa.key` (o arquivo
   nunca é lido pelo agente); `OMNIROUTE_URL` ou cliente direto para o `llama-server` local.
3. **HUD:** o cartão e a decisão passam a usar o canal local (`127.0.0.1`) quando o `chargar_pc` está
   no ar, com a e5 como reserva; `AVATAR_DECISION_PEER=127.0.0.1`.
4. **Receptor do Jarvis:** `/perguntar` tenta `127.0.0.1:8086` e cai para a e5 em erro ou timeout.
5. **Prova:** "abra o Google", "tire um print" e uma escrita com cartão, nos dois caminhos, com a
   tela conferida e as latências comparadas.

## Riscos

- Qwen 3.5 9B pode errar o uso de ferramentas mais que a e5; a trava `_ACTION_CLAIMS` cobre a
  alegação, não a escolha errada. Mede-se na prova.
- Memória de GPU: o modelo já ocupa quase tudo; o pipeline não pode pedir segundo modelo.
- Divergência de código entre PC e e5: os dois rodam o mesmo `central_ia`; o deploy da e5 continua
  do operador.

## Decisões minhas (o dono confere)

- Reutilizar o pipeline em vez de reimplementar o cartão no `chargar_local`.
- Sem polling do Telegram no PC, para não disputar o token.
- A e5 permanece como reserva.

## O que fica para quem constrói

Nome e forma do módulo de entrada, como o receptor escolhe o caminho (ordem fixa ou saúde), onde
mora o `mcp-servers.json` do PC, e o aquecimento do modelo no start.
