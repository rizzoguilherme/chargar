# Chargar: janela no Windows — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Conversar com o Chargar e aprovar escritas numa janela no PC, usando o mesmo processo, histórico e portão do Telegram.

**Architecture:** `avatar_ws.py` (e5, porta 8765 na Tailscale) ganha frames do cliente (`say`, `decision`) e
eventos (`state`, `speak`, `card`, `decided`, `error`) com fila para janela ausente. `telegram_runtime.py`
roteia a resposta pelo canal de origem (`ContextVar`), filtra o que a janela pode pedir e chama o mesmo
caminho de decisão do botão. Página nova sem CDN, aberta pelo Edge em modo app.

**Tech Stack:** Python 3.11+ só biblioteca padrão; HTML/CSS/JS sem bibliotecas; Playwright (MCP) para testar a página.

**Spec:** `docs/superpowers/specs/2026-11-13-chargar-janela-windows-design.md`

## Global Constraints

- Sem dependência nova no Python. Página sem CDN; CSP `default-src 'none'; script-src 'unsafe-inline';
  style-src 'unsafe-inline'; connect-src ws: wss:; img-src data:; base-uri 'none'; frame-ancestors 'none'`.
- Frame do cliente até 8256 bytes (revisão de 13/11: UTF-8 de quatro bytes + JSON); `say` até 2000 caracteres, no máximo 1 por segundo por conexão.
- Servidor sobe só com `AVATAR_TOKEN_FILE` (arquivo, ≥ 32 caracteres); `AVATAR_HOST` = IP Tailscale da e5,
  `0.0.0.0` é recusado; `AVATAR_PORT` padrão 8765; `AVATAR_DECISION_PEER` = IP Tailscale do PC.
- Janela aceita: texto livre, `/contexto`, `/zerar`. Todo o resto que começa com `/`, GRU (`looks_like_gru`),
  frases de `pc_wake._REQUEST_PHRASES` e `e2_restart._REQUEST_PHRASE` recebem textos fixos:
  `"Este comando só funciona pelo Telegram."` e, para GRU, `"GRU só pelo Telegram."`.
- Fila de janela ausente: até 20 eventos, 10 minutos.
- Três decisões inválidas seguidas na conexão: `write_gate.handle_reply("CANCELAR ESCRITA")` e fecha com 1008.
- Texto na página sempre por `textContent`. Token só na memória da página.
- Commit como em `AGENTS.md` (gitleaks pelo script, `SKIP=gitleaks git commit`, sem push).

## Review Focus

- Pedido da janela durante uma resposta do Telegram em andamento: entra na mesma fila e responde na
  janela, não no Telegram (teste na Tarefa 3).
- Decisão no Telegram de cartão pedido pela janela: continuação volta à janela (teste na Tarefa 3).
- Texto com `<script>` vindo do modelo aparece literal na página (teste na Tarefa 5).
- Duas janelas abertas recebem o mesmo `speak`; nenhuma aberta → entregue ao reconectar (Tarefas 2 e 5).
- Cartão expirado decidido na janela recebe o texto do portão, sem cancelar outro pedido (Tarefa 4).

---

### Task 1: Protocolo do cliente e fila no `avatar_ws`

**Files:**
- Modify: `central_ia/avatar_ws.py`
- Test: `tests/test_avatar_ws.py`

**Interfaces:**
- Produces:
  - `AvatarHub.emit(event: dict[str, Any]) -> int` (difunde a todos; sem conexão, enfileira até 20 por 600 s; devolve entregues).
  - `AvatarHub.speak(text, emotion="neutral")` passa a usar `emit`.
  - `create_avatar_server(host, port, hub, token, *, on_say: Callable[[str], None] | None = None, on_decision: Callable[[int, bool, str], str | None] | None = None, on_cancel: Callable[[], None] | None = None, auth_timeout=5.0, clock: Callable[[], float] = time.monotonic)`;
    `on_decision(card, confirm, peer_ip)` devolve o texto de resultado ou `None` para inválida;
    `on_cancel()` roda na terceira inválida seguida, antes de fechar com 1008.
  - Constantes `_MAX_CLIENT_PAYLOAD = 8256`, `_MAX_SAY_CHARS = 2000` (ajuste da revisão).

- [ ] **Step 1: Testes que falham**

```python
def test_say_is_delivered_to_callback()           # {"type":"say","text":"oi"} -> on_say("oi")
def test_say_over_2000_chars_gets_error_event()   # recebe {"type":"error",...}; on_say não chamado
def test_say_rate_limited_to_1_per_second()       # 2 frames em 100 ms -> 1 on_say + 1 error
def test_frame_up_to_8256_accepted_8257_closed_1009()
def test_decision_passes_peer_ip()                # on_decision(7, True, "127.0.0.1")
def test_three_invalid_decisions_close_1008()     # on_decision devolve None 3x -> close 1008 e callback de cancelamento
def test_emit_fans_out_to_all_clients()
def test_emit_without_clients_is_queued_and_flushed_on_auth()
def test_queue_drops_after_600s_and_keeps_last_20()   # relógio injetável
def test_unknown_type_ignored()
```

- [ ] **Step 2:** `python -m pytest tests/test_avatar_ws.py -q` → FAIL nos novos.
- [ ] **Step 3:** Implementar no `_listen`: frames de texto JSON tratados por `type`; taxa por conexão com
  `clock`; IP do par em `self.client_address[0]`; a terceira inválida seguida chama `on_cancel` e fecha
  com 1008; uma decisão válida zera a contagem.
- [ ] **Step 4:** PASS; testes antigos do arquivo continuam passando.
- [ ] **Step 5:** commit `feat(janela): avatar_ws aceita say e decision, com fila para janela ausente`.

### Task 2: Filtro do canal janela

**Files:**
- Create: `central_ia/janela_canal.py`
- Test: `tests/test_janela_canal.py`

**Interfaces:**
- Produces: `window_refusal(text: str, *, is_gru: Callable[[str], bool]) -> str | None` (texto fixo de recusa ou `None` se permitido).

- [ ] **Step 1: Testes que falham** — parametrizar:
  permitidos `"oi"`, `"/contexto"`, `"/zerar"`, `"/ZERAR"`, `"procure final v5"`;
  recusados com `"Este comando só funciona pelo Telegram."`: `/sessoes`, `/sessao x`, `/enviar a b`,
  `/aprovar a`, `/recusar a`, `/encerrar a`, `/claude oi`, `/codex oi`, `/agy oi`, `/salvar`, `/video u`,
  `/desligar`, `/maestri`, `/start`, `"ligar o pc"`, `"reiniciar a e2"`;
  `"GRU só pelo Telegram."` para uma linha `cnpj 00...` (`looks_like_gru`).
- [ ] **Step 2:** `python -m pytest tests/test_janela_canal.py -q` → FAIL.
- [ ] **Step 3:** Implementar `window_refusal(text: str, *, is_gru: Callable[[str], bool]) -> str | None`.
  `is_gru` é passado pelo runtime (`looks_like_gru`), para não importar `telegram_runtime` daqui (ciclo).
  Frases: importar `pc_wake._REQUEST_PHRASES` e `e2_restart._REQUEST_PHRASE`. Os testes passam
  `is_gru=looks_like_gru`.
- [ ] **Step 4:** PASS.
- [ ] **Step 5:** commit `feat(janela): lista do que a janela pode pedir`.

### Task 3: Roteamento por canal no runtime

**Files:**
- Modify: `central_ia/telegram_runtime.py` (`build_poller`: `send_text`, `send_card`, `after_decision`; `run`)
- Modify: `central_ia/telegram.py` (`TelegramPoller`: método público `decide`)
- Test: `tests/test_telegram_runtime.py`, `tests/test_telegram.py`

**Interfaces:**
- Consumes: `AvatarHub.emit`, `create_avatar_server(..., on_say, on_decision, on_cancel)` (Tarefa 1); `window_refusal` (Tarefa 2).
- Produces:
  - `build_poller(environ=None, *, on_speak=None, thinking_after=4.0, background_chat=False, window: AvatarHub | None = None) -> TelegramPoller`.
  - `TelegramPoller.decide(card_id: int, confirm: bool) -> str | None` (o corpo atual de `_decide`, devolvendo o resultado; `_decide` passa a chamá-lo).
  - `TelegramPoller.window_say: Callable[[str], None] | None` e `TelegramPoller.window_decision: Callable[[int, bool, str], str | None] | None`, atribuídos por `build_poller` quando `window` existe.
  - `ContextVar` `_CHANNEL` em `telegram_runtime.py` com valores `"telegram"`/`"janela"`.

- [ ] **Step 1: Testes que falham**

```python
def test_window_say_answer_goes_to_window_not_telegram()   # cliente Telegram dublê sem send_message; hub recebe speak
def test_window_say_emits_thinking_then_idle()
def test_window_refused_command_answers_fixed_text_on_window()   # "/aprovar x" -> speak com o texto fixo; wire não chamado
def test_card_from_window_request_goes_to_telegram_and_window() # send_plain_message com botões + emit card com o mesmo id
def test_window_decision_from_pc_ip_executes_and_clears_buttons()
def test_window_decision_from_other_ip_is_refused()             # devolve None; execute não chamado
def test_decision_without_peer_config_is_refused()
def test_continuation_after_telegram_decision_returns_to_window() # pedido da janela, decisão por _decide do Telegram -> speak na janela
def test_telegram_flow_unchanged_without_window()                # build_poller(window=None) igual ao atual
def test_run_starts_window_only_with_token_file()               # sem AVATAR_TOKEN_FILE: create_avatar_server não chamado; host 0.0.0.0 -> ValueError
```

- [ ] **Step 2:** `python -m pytest tests/test_telegram_runtime.py tests/test_telegram.py -q -k "window or decide"` → FAIL.
- [ ] **Step 3:** Implementar:
  - `window_say(text)`: recusa por `window_refusal` → `emit speak`; senão enfileira em `chat_queue` um job que
    define `_CHANNEL="janela"`, emite `state thinking`, roda `handle(owner, text, defer=True)` (e o trabalho
    devolvido), emite `state idle`. Sem `dispatch` nem indicadores do Telegram.
  - `send_text`: se `_CHANNEL.get()=="janela"`, `window.emit({"type":"speak","text":text})` e não chama o Telegram.
  - `send_card`: guarda `card_origin = _CHANNEL.get()` numa variável do `build_poller`; envia ao Telegram como hoje
    e, com janela, `emit card` com o id devolvido e o texto do cartão.
  - `after_decision`: o job da continuação define `_CHANNEL = card_origin`.
  - `window_decision(card, confirm, peer)`: `None` se `peer != AVATAR_DECISION_PEER` (vazio também);
    senão `poller.decide(card, confirm)`; com resultado, `emit decided`.
  - `run()`: lê `AVATAR_TOKEN_FILE`, `AVATAR_HOST`, `AVATAR_PORT`; sobe o servidor em thread daemon.
- [ ] **Step 4:** PASS; suíte de runtime e telegram inteira sem falha nova.
- [ ] **Step 5:** commit `feat(janela): resposta pelo canal de origem e aprovação pela janela`.

### Task 4: Página da janela e personagem

**Files:**
- Create: `central_ia/janela_client.html`
- Create: `assets/janela/chargar-recorte.webp`, `assets/janela/chargar-linhas.webp` (a partir de `ChargarWindows.jpg`)
- Create: `scripts/gerar-sprites-janela.py` (gera os dois WebP e embute como data URI na página; ferramenta de autor, roda no PC)
- Modify: `central_ia/avatar_ws.py` (`/` serve `janela_client.html`; `/avatar` serve `avatar_client.html`)
- Test: `tests/test_avatar_ws.py` (rotas e cabeçalhos)

**Interfaces:**
- Consumes: protocolo da Tarefa 1.
- Produces: elementos com `id` `personagem`, `estado`, `cartao`, `confirmar`, `recusar`, `historico`, `texto`, `enviar`;
  atributo `data-estado` no `body` com `ocioso|ouvindo|pensando|falando|aguardando|offline`.

- [ ] **Step 1:** Teste Python: `GET /` devolve a página nova com a CSP das Global Constraints e sem
  `cdn.`; `GET /avatar` devolve a antiga. Rodar → FAIL.
- [ ] **Step 2:** Gerar os recortes: fundo branco removido (o script usa Pillow, ferramenta de autor que só roda no PC,
  instalada à parte com aprovação do dono e fora dos requisitos do Chargar; limiar de cor no branco), camada das linhas por matiz verde.
  Conferir visualmente; WebP ≤ 200 KB cada.
- [ ] **Step 3:** Página: tela de token (campo `password`, sem salvar); estados pela tabela do spec;
  `prefers-reduced-motion` só cor; texto do Chargar revelado a ~0,02 s/caractere com teto de 4 s;
  cartão âmbar com Confirmar/Recusar sem foco automático; Enter só envia texto; reconexão com espera
  exponencial até 30 s; 1008 volta à tela de token.
- [ ] **Step 4:** Teste Python PASS.
- [ ] **Step 5:** commit `feat(janela): pagina do Chargar com estados animados`.

### Task 5: Teste da página no navegador

**Files:**
- Create: `tests/janela/test_pagina.md` (roteiro reprodutível) e capturas em `var/` (fora do git)

- [ ] **Step 1:** Subir `create_avatar_server` local com dublês de `on_say`/`on_decision` (script em `scripts/janela-dev.py`).
- [ ] **Step 2:** Pelo MCP Playwright, verificar: token errado volta à tela de token; `speak` com
  `<script>alert(1)</script>` aparece literal; `state thinking` muda `data-estado` para `pensando`;
  `card` mostra o painel e Confirmar envia `decision` com o id certo; Enter no campo não envia `decision`;
  queda do servidor → `offline` → volta e recebe o evento enfileirado.
- [ ] **Step 3:** commit `test(janela): roteiro e servidor de desenvolvimento da pagina`.

### Task 6: Implantação e prova real

**Files:**
- Modify: `deploy/reimplantar-e5.sh` (copiar `janela_client.html`, `janela_canal.py`)
- Modify: `deploy/central-ia-chargar.service` (`Environment=AVATAR_TOKEN_FILE=/home/ubuntu/central-ia/.env/janela.key`)
- Create: `scripts/criar-atalho-janela.ps1` (atalho `msedge --app=http://<IP-E5>:8765/ --window-size=420,720`, IP lido de `.env/hosts-tailscale.txt`)
- Modify: `docs/operacao.md`, `docs/seguranca-excecoes.md`, `docs/adiados/ideias-adiadas-whatsapp-avatar.md`

- [ ] **Step 1:** Escrever os comandos para o dono rodar (o assistente não escreve na e5): gerar
  `.env/janela.key` (600), `AVATAR_HOST`/`AVATAR_DECISION_PEER` em `.env/hosts.env`, regra de acesso na Tailscale
  (só o PC → e5:8765), deploy com o bot de teste, aviso sobre o WIP de `telegram_media.py`/`video_pipeline.py`.
- [ ] **Step 2:** Prova com o dono: pergunta pela janela; escrita aprovada na janela (botão some no Telegram);
  recusada na janela; decidida no Telegram (janela atualiza e a continuação aparece na janela); `/aprovar`
  pela janela recusado; janela fechada durante "pensando" e reaberta recebe a resposta.
- [ ] **Step 3:** `ruff check .`, suíte, pre-commit; revisão por modelo diferente do autor; handoff da frente.
- [ ] **Step 4:** commit `chore(janela): implantacao e documentacao da janela do Windows`.
