# Chargar: janela no Windows (design, 13/11/2026)

Tamanho: projeto. Decisões do dono em 13/11/2026: canal novo no próprio Chargar da e5 (opção A);
aprovação de escrita na janela; o Telegram recebe só os cartões das conversas feitas na janela.

## Intenção

O dono quer conversar com o Chargar numa janela própria no PC, com o personagem visível e animado, e
aprovar escritas ali, sem depender do Telegram. A janela é o mesmo Chargar: mesmo histórico, mesmas
ferramentas, mesmas travas e o mesmo portão de escrita. O Telegram continua funcionando igual e serve de
reserva para aprovar longe do PC.

Objetivos:
- Conversar pela janela com o mesmo `Conversation` do Telegram (histórico compartilhado).
- Ver o estado do Chargar no personagem (ocioso, ouvindo, pensando, falando, aguardando aprovação,
  offline/erro).
- Aprovar ou recusar o cartão de escrita na janela.

Não objetivos (MVP): voz (TTS/ASR), janela transparente sempre por cima, sprites gerados por IA, boca
animada, imagens na janela, GRU pela janela, histórico persistente.

Anti-objetivos: um token vazado aprovar escrita de fora do PC; dado da GRU ou pessoal aparecer na tela
sem pedido; a janela virar um segundo agente com memória ou regras próprias; mudar o comportamento do
Telegram para quem só usa o Telegram.

## Situação no código

- O Chargar roda na e5 (`deploy/central-ia-chargar.service`, `python -m central_ia.telegram_runtime`).
  `build_poller` (`telegram_runtime.py:214`) cria uma única `Conversation`, um `WriteGate` e a fila de
  conversa (`chat_queue`, uma por vez). O histórico só existe em RAM.
- `build_poller(on_speak=...)` já repassa cada texto enviado ao dono; `run()` não o usa.
- `avatar_ws.py`: servidor WebSocket só com biblioteca padrão, autenticação pelo primeiro frame
  (`{"type":"auth","token":...}`, `hmac.compare_digest`), página servida em `/`, frames do cliente até
  1024 bytes, só servidor→cliente (`speak`). `gateway.py` (e2, antigo) não serve de base.
- Cartão: `WriteGate.request` chama `send_card`, que manda a mensagem com botões ao Telegram e devolve o
  `message_id`; `TelegramPoller._decide(card_id, confirm)` (`telegram.py:650`) chama
  `write_gate.handle_decision`, manda o resultado ao dono, tira os botões e chama `after_decision`.
  Decisão só vale para o cartão pendente exato.
- `dispatch` (`telegram_runtime.py:829`) liga indicadores do Telegram (ação de digitar, reação 🤔,
  "Pensando…", GIF de espera) e chama `handle(sender, text, defer=True)`.
- Rede: e5 aceita só SSH e Tailscale; PC↔e5 pela Tailscale com 11 ms de ida e volta (medido em 13/11).

## Abordagens consideradas

| Abordagem | Compartilha histórico/ferramentas | Por que não (ou sim) |
|---|---|---|
| **A. Canal novo no Chargar da e5** | sim, mesmo processo | **Escolhida.** Reaproveita `avatar_ws.py`, `on_speak` e `_decide`. |
| B. Agente separado no PC (Gemma + MCP `casa`) | não | Duplica histórico, ferramentas, travas e portão. |
| C. Cliente Telegram com a conta do dono (TDLib/Telethon) | sim | Sessão de usuário dá acesso total à conta do Telegram. |
| D. Só avatar espelhando o Telegram | sim | Não é janela de conversa. |

Casca da janela: MVP no Edge em modo app (`msedge --app=http://<IP-E5>:8765/`), sem instalar nada.
Tauri 2 (transparente, sempre por cima, bandeja) fica para uma fase 2, com
`hypothesi/mcp-server-tauri` para testes.

## Design

### Componentes
```
PC: Edge --app ── ws:// pela Tailscale ──▶ e5: avatar_ws (porta 8765, IP da Tailscale)
                                              │ say ─▶ fila do chat (mesma Conversation/WriteGate)
                                              │ ◀─ state / speak / card / decided / error
Telegram ◀── só cartões dos pedidos da janela ─┘ (conversas do Telegram seguem iguais)
```

### Protocolo (JSON em frames de texto)
Cliente → servidor (cada frame até 8256 bytes: 4 × 2000 para UTF-8 + 256 para JSON; ajuste da revisão de 13/11):
- `{"type":"auth","token":"..."}` (como hoje; primeiro frame, 5 s de prazo).
- `{"type":"say","text":"..."}`: até 2000 caracteres; no máximo 1 por segundo; vazio é recusado.
- `{"type":"decision","card":<int>,"confirm":<bool>}`.

Servidor → cliente:
- `ready`; `state` com `value` em `thinking|idle`; `speak` com `text` (texto puro);
  `card` com `card` (id), `text` (o mesmo texto do cartão do Telegram: servidor, ferramenta, destino,
  conteúdo); `decided` com `card` e `result`; `error` com `text` fixo e curto.

### Origem da mensagem e destino da resposta
- Um `ContextVar` de canal (`telegram` ou `janela`) é definido ao enfileirar o trabalho. `send_text`
  entrega ao Telegram quando o canal é `telegram` (como hoje) e só à janela quando é `janela`.
- Pedidos da janela não usam os indicadores do Telegram (`dispatch` não é chamado): a janela recebe
  `state thinking` ao enfileirar e `state idle` ao terminar.
- `send_card` continua mandando o cartão ao Telegram (reserva) e, se houver janela conectada, manda
  também o evento `card` com o mesmo id. Vale para cartões de pedidos vindos de qualquer canal.
- Respostas a pedidos do Telegram não vão à janela no MVP (sem espelho), exceto os eventos `card` e
  `decided`.
- Comandos literais vindos da janela (`/contexto`, `/zerar`) funcionam e respondem na janela. A GRU pela
  janela é recusada com texto fixo ("GRU só pelo Telegram"), para que CPF/CNPJ não apareçam na tela.
- Lista do que a janela aceita (chamada minha, por segurança): texto livre para o modelo, `/contexto` e
  `/zerar`. Recusados com texto fixo: comandos do Wire (`/sessoes`, `/sessao`, `/enviar`, `/aprovar`,
  `/recusar`, `/encerrar`), `/claude`/`/codex`/`/agy`, `/salvar`, frases de ligar o PC e de reiniciar a
  e2, GRU. Motivo: `/aprovar` e `/recusar` agem numa sessão do Maestri sem o `WriteGate`, e um token
  vazado não pode fazer isso. Cada comando recusado tem teste.
- O canal de origem fica guardado junto do pedido pendente do `WriteGate` (chamada minha). A continuação
  depois da decisão (`after_decision`) responde no canal de origem, decida o dono pela janela ou pelo
  Telegram.
- Janela desconectada (chamada minha): os eventos `speak`, `card` e `decided` vão a todas as janelas
  autenticadas; sem nenhuma, ficam numa fila de até 20 eventos por 10 minutos, entregue na próxima
  autenticação. Passado isso, descartados (a resposta não vai ao Telegram). Teste de reconexão no
  Playwright cobre a entrega.
- Voz pedida pela janela não existe no MVP. Sem `AVATAR_DECISION_PEER` configurado, toda decisão pela
  janela é recusada; decisão de IP errado conta entre as três inválidas.
- Imagens (`pc_print`) continuam indo ao Telegram; a janela mostra o texto da resposta. Chamada minha:
  imagem na janela fica para a fase 2.

### Aprovação na janela
- `decision` chama o mesmo caminho do botão: um método público no `TelegramPoller` que faz o que
  `_decide` faz (portão, resultado ao dono, tirar botões, `after_decision`). O resultado também vai à
  janela como `decided`. Vale a primeira decisão; a outra recebe "cartão já decidido".
- Só é aceita de conexão cujo IP de origem é o do PC na Tailscale (`AVATAR_DECISION_PEER`, lido de
  `.env/hosts.env`). De outro IP: recusada e registrada no log.
- Id que não é o cartão pendente: recusado. Três decisões inválidas seguidas na mesma conexão cancelam o
  cartão pendente (`CANCELAR ESCRITA`) e fecham a conexão.
- Na página, Confirmar e Recusar não recebem foco automático; Enter na caixa de texto nunca aprova.

### Janela e personagem
```
┌─ Chargar ─────────────────┐
│   [chibi, ~60% da altura] │
│   ● Pensando…             │
├───────────────────────────┤
│ [cartão âmbar quando há]  │
│ você: ...                 │
│ Chargar: ...              │
├───────────────────────────┤
│ [ digite…        ] [Enviar]│
└───────────────────────────┘
```
- Personagem: recorte de `ChargarWindows.jpg` sem o fundo branco, mais uma camada só com as linhas
  verdes (extraída por cor), animadas por CSS. Embutidas na página como WebP em data URI (chamada minha:
  evita servir arquivos e manter `img-src data:` na CSP).
- Estados:

| Estado | Gatilho | Movimento |
|---|---|---|
| ocioso | sem atividade | respiração leve; linhas pulsam devagar |
| ouvindo | foco e digitação na caixa | leve inclinação; linhas mais fortes |
| pensando | `state thinking` | pulso verde rápido; brilho cruzando os óculos |
| falando | `speak` | balanço leve; texto revelado aos poucos (~0,02 s por caractere, teto de 4 s) |
| aguardando aprovação | `card` | tom âmbar; painel do cartão |
| offline/erro | WebSocket fechado ou `error` | tons de cinza; linhas apagadas |

- `prefers-reduced-motion`: só troca de cor, sem movimento.
- Página sem CDN e sem bibliotecas externas; texto sempre por `textContent`; nada salvo no navegador
  (o token fica só na memória da página e é pedido de novo ao recarregar).
- A página nova fica em `/`; o avatar 3D antigo passa para `/avatar` (não é apagado).

### Configuração e implantação
- `run()` em `telegram_runtime.py` sobe o servidor da janela numa thread quando existir
  `AVATAR_TOKEN_FILE` (arquivo em `.env/`, 600, ao menos 32 caracteres); sem ele, nada muda.
- `AVATAR_HOST` = IP da Tailscale da e5 (de `.env/hosts.env`); nunca `0.0.0.0`. `AVATAR_PORT` 8765.
- Regra de acesso na Tailscale: só o nó do PC alcança `e5:8765` (feita pelo dono no painel).
- `deploy/reimplantar-e5.sh`: acrescentar a página nova à lista copiada. Unidade do Chargar: acrescentar
  `AVATAR_TOKEN_FILE`.
- PC: `scripts/criar-atalho-janela.ps1` cria o atalho do Edge em modo app (tamanho 420×720).

## Critérios de pronto
- Testes: protocolo (`say`, limites, taxa, `decision` com id certo/errado, IP de origem errado, três
  inválidas cancelam), roteamento por canal (resposta da janela não vai ao Telegram; cartão vai aos dois),
  GRU recusada pela janela, servidor desligado sem `AVATAR_TOKEN_FILE`.
- Página testada no navegador (Playwright): estados, cartão, reconexão, texto com HTML aparece literal.
- Prova real com o bot de teste: pergunta pela janela; pedido de escrita aprovado na janela e o botão do
  Telegram some; recusado na janela; decidido no Telegram e a janela atualiza.
- `ruff check`, pytest, pre-commit; revisão por modelo diferente do autor (regra do `AGENTS.md`).

## Riscos
- **Token = dono.** Quem o tiver conversa com o Chargar e pede ações; aprovar exige ainda o IP do PC.
- **Tela como vazamento.** A conversa da janela aparece na tela (gravação de reels, pessoas por perto).
  A GRU fica fora; o resto do conteúdo é o que o dono pediu.
- **`ws://` sem TLS**: aceitável só dentro da Tailscale (WireGuard). Não expor em outra rede.
- Histórico compartilhado: uma conversa pela janela muda o contexto do Telegram e vice-versa (é o
  desejado, mas pode surpreender).
- Reiniciar a e5 apaga o histórico dos dois canais (já é assim).
- O deploy copia a árvore de trabalho: o WIP em `telegram_media.py` e `video_pipeline.py` iria junto.

## Deixado ao implementador
Nomes internos, estrutura da página, curvas e tempos exatos das animações (dentro da tabela), formato das
mensagens fixas de erro, como recortar o fundo (rembg ou edição manual) desde que o resultado fique
versionado em `assets/`.

## Fase 2 (fora deste design)
Tauri transparente sempre por cima; imagens na janela; voz (ElevenLabs/ASR já existentes); folha de
sprites no formato hatch-pet gerada com o Dreamina; espelhar no Telegram por opção.
