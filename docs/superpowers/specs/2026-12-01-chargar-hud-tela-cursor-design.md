# Chargar no PC: cursor próprio, ação fluida e aprovação sem Telegram

Data: 01/12/2026. Estado: **rascunho reescrito para aprovação do dono** (a versão anterior previa um
espelho da tela dentro da HUD; o spike derrubou essa premissa, ver abaixo). Nada foi construído.

## Intenção

O dono usa o PC enquanto o Chargar age nele. Quer ver o Chargar clicar em lugares diferentes com um
cursor **diferente do dele**, com a ação rápida, e sem depender do canal do Telegram. Hoje (print de
01/12) a voz já não passa pelo Telegram, mas o cartão de aprovação de ação perigosa sim ("aguarda seu
👍 no Telegram"), e cada pedido faz a volta Jarvis → `receptor.py` → e5 (GCP) → Gemma → MCP do PC →
agente do OpenBot.

## Metas

1. **Cursor do Chargar visível** e separado do cursor do dono, na tela real, durante as ações.
2. **Fluidez:** pedido de PC falado vira ação visível em poucos segundos (hoje: 2,3 a 2,8 s só de ida
   e volta pela e5 para um texto trivial, 31 s com a e5 fria).
3. **Aprovação sem Telegram:** o cartão de ação perigosa aparece num cartão pequeno e sempre no topo
   e se decide com clique físico.
4. **Aviso de controle:** antes de o Chargar tomar mouse e teclado, o dono é avisado para não digitar.

## Fora do escopo

- Espelho da tela dentro da HUD (descartado pelo spike; o dono vê a tela real).
- Segundo monitor, tablet ou transmissão para fora do PC.
- Trocar o modelo, o OpenBot ou o `cua-driver`.
- Mudar as faixas de perigo (`POLITICA_PC`): o que é perigoso continua pedindo cartão.
- Reescrever a HUD (`vivo/`, `holo.js`, `hud.js`).

## Anti-metas (falha mesmo que "funcione")

- O agente aprovar o próprio cartão (Risco 1).
- Aprovação por voz: áudio tocando no PC aprovaria sozinho.
- Frame da tela sair do PC (a captura segue só por `pc_print`, com o dono ciente).
- Afirmar ação que não ocorreu: a trava `_ACTION_CLAIMS` continua valendo.

## Restrições

- Duas árvores: `central_ia`/`scripts`/`docs` neste repositório; `palmas/` e `vivo/` em
  `C:\dev\jarvis` (repositório à parte; commit lá).
- `AGENTS.md`: sem segredo em log, entrada externa validada, exceção de segurança registrada em
  `docs/seguranca-excecoes.md`, merge na `main` só do operador, sem push sem pedido.
- O receptor só atende loopback para tudo que não seja `/palmas`.

## Resultado do spike (01/12/2026, `scripts/spike_cua_hud.py`)

| # | Item | Resultado |
|---|------|-----------|
| 1 | Cursor do agente visível e distinto | **Sim.** Seta azul própria (`cua.default`), por cima de janela comum e do desktop; o cursor do dono não se mexe. Acima da HUD em tela cheia não provado (a HUD perdeu o primeiro plano), mas deixou de importar. |
| 2 | Clique/digitação em segundo plano | **Não funciona** em Chrome, Electron e UWP. Chrome: clique voltou "Sent, effect not verified" e a página não mudou; digitação recusada (`Chrome_WidgetWin_1`). Calculadora (UWP) falhou igual. |
| 2b | Clique/digitação em `foreground` | **Funciona.** `SendInput`: o campo recebeu o texto e o botão disparou. O cursor real do dono voltou ao mesmo ponto; o foco muda por um instante. |
| 3 | Captura de janela | ~4 quadros/s por conexão persistente (1,3 pelo CLI `call`). Sem uso depois do descarte do espelho. |
| 4 | `ChargarPC` do OpenBot liga o cursor do agente | **Não verificado.** |
| 5 | Latência da voz | e5 (`POST /voz`, texto trivial, 5 rodadas): 31,6 s (frio), depois 2,3 a 2,8 s, mediana 2,48 s. `chargar_local` (`:8086`) não estava rodando: sem medida local. |

**Verificações da Parte 1 (01/12, `scripts/spike_gancho_mouse.py`):**
- **(c) Gancho de mouse: passou.** Clique físico do dono: `injetado=False` (várias vezes). Clique do
  `cua-driver` no centro do botão (1960, 230) em `foreground`: `injetado=True`. A Parte 5 é viável.
  Houve também um clique `injetado=True` em outro ponto durante `bring_to_front`: qualquer ação do
  driver pode gerar cliques injetados, o que só reforça a regra "injetado nunca aprova".
- **(a) `ChargarPC` no OpenBot: funcionou, cursor azul não confirmado.** Tarefa real pelo
  `openbot-cli`: o agente tentou `background` (sem efeito), caiu sozinho para `foreground`, clicou
  em (1960, 230) e a página mudou para `CLICADO`; tarefa `completed`, ~1 min. O OpenBot mostrou um
  balão próprio ("Concluído: clique único realizado...") com seu mascote. Se a seta azul do driver
  apareceu durante o clique depende do olho do dono; a captura periódica não a pegou.
- **(b) Latência do `chargar_local`: medida (Redis e modelo já estavam no ar; subido pelo
  `iniciar-chargar-local.ps1` a partir do checkout principal).** Texto trivial, 5 rodadas: local
  9,2 s frio e depois **0,3 s** (mediana 0,31 s) contra e5 31,6 s frio e depois 2,3 a 2,8 s
  (mediana 2,48 s). "abra o Google para mim": local **0,38 s**, resposta "Abrindo o Google."; e5
  **10,9 s**, e o agente entendeu "bloco de notas".
  **Repetição (01/12, 23:20):** o local respondeu "Abrindo o Google." em 19 s e **nada abriu** (sem
  janela do Google, tela conferida); os 0,38 s da primeira vez eram cache. Causa: o `chargar_local`
  carrega as ferramentas do `casa` só se existir `.env/mcp-casa.key` (não existe aqui) e aponta para
  `127.0.0.1:8700`, enquanto o MCP do PC escuta no IP da Tailscale (`<IP-PC>:8700`). Sem
  ferramentas, o modelo afirma ações que não fez e não há trava `_ACTION_CLAIMS`. Conclusão: os 0,3 s
  só valem para conversa; **para ação, o caminho local não funciona hoje** (débito 47). A Parte 2 sai
  deste ciclo.
- **(a) revisada:** o dono confirmou que viu a seta azul durante o clique. O cursor já funciona;
  a Parte 3 fica só como ajuste de tema.

Fatos do driver: `click` exige a mesma `session` do `get_window_state` anterior; a HUD não é
sempre-no-topo; protocolo do daemon por pipe: `{"method":"call","name":...,"args":...}` por linha.
O spike deixou abertos uma Calculadora, um Bloco de Notas (restaurado do dono) e janelas do Chrome.

## Abordagens consideradas

- **A. Cursor + cartão sobre a tela real (escolhida).** O dono vê a tela real, o cursor azul e um
  cartão pequeno no topo. Pouco código e nenhuma captura contínua.
- **B. Faixa lateral da HUD.** Dispensada: a HUD já não precisa cobrir a tela.
- **C. Espelho dentro da HUD.** Descartada pelo spike: sem segundo plano em apps comuns, o app alvo
  vai para a frente e cobre a HUD; o espelho não seria visto.

## Desenho

Cinco partes, nesta ordem; cada uma entrega valor sozinha.

**Parte 1, verificações e medição.** Fechar os itens abertos do spike: (a) o agente `ChargarPC` do
OpenBot mostra o cursor do agente em uma tarefa real; (b) latência do `chargar_local` contra a e5;
(c) o gancho de mouse de baixo nível do Windows (`WH_MOUSE_LL`) marca como injetado (`LLMHF_INJECTED`)
o clique que o `cua-driver` faz por `SendInput` e não marca o clique físico.

**Parte 2, caminho rápido.** O `receptor.py` tenta o `chargar_local` (`127.0.0.1:8086`) e cai para a
e5. Só entra se a medição mostrar ganho.

**Parte 3, cursor.** Configurar de forma persistente tema e movimento do cursor do agente para as
tarefas do Chargar (`set_config` do driver ou parâmetros de `serve`: `--cursor-theme`, `--glide-ms`),
conforme o que a Parte 1 mostrar. Se o OpenBot já mostra o cursor, a parte vira só ajuste de tema.

**Parte 4, aviso de controle.** Antes de uma tarefa do `pc_agente`, a HUD mostra "Chargar vai usar
mouse e teclado" (e fala), e remove o aviso ao terminar. O envio é do `openbot_tools.py` para
`127.0.0.1:8790/agente`, sem bloquear a tarefa se a HUD estiver fechada.

**Parte 5, cartão de aprovação.** Janela pequena do Chrome (`--app`), colocada no topo por
`SetWindowPos(HWND_TOPMOST)`, com a ação e Aprovar/Recusar. A decisão só vale se o último clique
visto pelo gancho de mouse **não** for injetado e estiver dentro do botão nos 800 ms anteriores.
Telegram segue como canal reserva quando o cartão não abre. Exige exceção em
`docs/seguranca-excecoes.md`.

## Riscos

1. **Autoaprovação.** O agente clica em qualquer janela. O `cua-driver` em `foreground` usa
   `SendInput`, que **atualiza `GetLastInputInfo` e o Chrome vê como evento confiável**; só a flag
   `LLMHF_INJECTED` do gancho de baixo nível distingue o clique físico. Se a Parte 1(c) mostrar que
   o driver não é marcado como injetado, a Parte 5 não entra e a decisão volta ao dono. Reforços:
   PID da janela do cartão proibido como alvo do `ChargarPC`, e o cartão exige o clique dentro do
   retângulo do botão.
2. **Foco roubado.** No `foreground`, digitar junto com o Chargar pode cair na janela errada. O
   aviso da Parte 4 reduz o risco, não o elimina.
3. **Gancho de mouse.** Um gancho global pode ser visto como keylogger por antivírus; só registra
   o flag e a posição do clique, nunca teclas, e fica só em memória.

## Entregas e verificação

- Parte 1: tabela de números neste documento.
- Partes 2 a 5: teste vermelho que fica verde, `ruff check`, `pre-commit run --all-files`; Parte 5
  com teste de autoaprovação (clique do driver deve ser recusado) e prova com o mouse físico.
- Fim: `docs/handoffs/HANDOFF-chargar-hud.md` e `HANDOFF-estado-atual.md`.

## Decisões minhas (o dono confere)

- Descartar o espelho e mostrar a tela real.
- Aprovação por clique físico distinguido por `LLMHF_INJECTED`; sem voz.
- Medir antes de trocar o caminho para o `chargar_local`.
- Parte 5 só entra se a Parte 1(c) passar.

## O que fica para quem constrói

Tema visual e velocidade do cursor, texto do aviso e do cartão, tamanho e posição do cartão,
como o `write_gate` recebe a decisão (reaproveitar `avatar_ws.py` ou canal novo).
