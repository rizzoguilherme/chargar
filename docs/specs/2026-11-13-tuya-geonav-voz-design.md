# Design: Automação Residencial (Tuya + HomeGeonav) e Voz ("Ok, Google" no Tablet ↔ Chargar) (13/11/2026)

Status: **implementada e verificada em testes locais (Fases 1, 2 e 3 concluídas em 13/11/2026; aguardando credenciais em `.env/` na e5 e no tablet).**

## 1. Decisões do Operador Incorporadas

1. **Tuya + HomeGeonav + Tuya IoT Platform / A2A:**
   - Unificar os dispositivos Tuya e HomeGeonav (white-label Tuya HI) na **Tuya IoT Platform** (`openapi.tuyaus.com`).
   - Suportar tanto a **Tuya Cloud OpenAPI v2.0 determinística** (para que toda escrita física passe pelo `write_gate` com argumentos exatos congelados e bloqueio em código de fechaduras/portões) quanto um conector opcional **A2A (Agent-to-Agent JSON-RPC)** / **Agente da Tuya IoT Platform** (`tuya_agente_consultar`, somente leitura/diagnóstico, sem acionar dispositivos fora do `write_gate`).
2. **Política do `write_gate` (Segurança Física):**
   - **Toda** alteração de estado físico (`tuya_controlar` e `tuya_cena`) exige confirmação humana no cartão do Telegram (botão Confirmar ou reação 👍).
   - **Fechaduras, portões e alarmes** (`ms`, `jtmspro`, `zigbeelock`, `videolock`, `ckmkzq`, `mal`) ficam **bloqueados em código** (`_BLOCKED_CATEGORIES`) para escrita, recusando a chamada mesmo antes de gerar cartão.
3. **Dispositivo do "Ok, Google":**
   - **Tablet Android de casa** (o mesmo que já roda Termux + Tailscale para o Wake-on-LAN do PC em `pc_wake.py`).
4. **Resposta do comando de voz:**
   - O endpoint HTTP do Chargar na e5 (`POST /voz`, só na Tailscale) devolve a resposta em JSON (`{"ok": true, "reply": "..."}`) para o **tablet falar na hora** (TTS local do Android via Tasker ou `termux-tts-speak`) **e** espelha a pergunta e a resposta em texto no Telegram do dono (onde também chegam os cartões do `write_gate`).

---

## 2. Frente A — Arquitetura Tuya + HomeGeonav + Protocolo A2A (`central_ia/tuya_tools.py`)

### 2.1 Por que combinar OpenAPI v2.0 determinística + A2A (só leitura)

Pelas regras de segurança do projeto (`AGENTS.md` e `central_ia/write_gate.py`):
- **Escrita exige argumento congelado e auditável:** se o Chargar delegasse um comando de escrita em linguagem natural via protocolo A2A para um agente LLM remoto na Tuya Cloud executar sozinho, o `write_gate` não teria o JSON exato (`dispositivo`, `codigo`, `valor`) para mostrar no cartão, nem conseguiria garantir em código que uma fechadura/portão nunca seja acionada.
- **Solução híbrida limpa:**
  1. **Leitura e escrita direta via Tuya OpenAPI v2.0 (HMAC-SHA256, stdlib `http.client`):**
     - `tuya_listar`, `tuya_status`, `tuya_controlar` (com `write_gate`), `tuya_cena` (com `write_gate`).
  2. **Integração A2A (`tasks/send` JSON-RPC 2.0) com Agente na Tuya IoT Platform (`tuya_agente_consultar`, opcional via `TUYA_A2A_URL`):**
     - Permite que o Chargar envie uma tarefa estruturada pelo protocolo **A2A** (`{"jsonrpc": "2.0", "method": "tasks/send", "params": {"id": ..., "message": {"role": "user", "parts": [{"type": "text", "text": ...}]}}}`) ao Agente Tuya apenas para **consultas/diagnóstico de estado** (tratando o retorno como dado externo não confiável e privado, e nunca para bypassar o `write_gate`).

### 2.2 Ferramentas MCP (`central_ia/tuya_tools.py`)

Todas as descrições têm **≤ 150 caracteres** para nunca serem truncadas na e5:

| Ferramenta | Cartão (`write_gate`)? | Descrição (≤ 150 caracteres) | Esquema de Argumentos |
|---|---|---|---|
| `tuya_listar` | Não | `Lista dispositivos e cenas da casa (Tuya/Geonav) com id, nome, categoria e se estão online.` (`91 chars`) | `{"categoria": str opcional}` |
| `tuya_status` | Não | `Lê o estado atual e sensores (ligado, temperatura, modo, consumo) de um dispositivo Tuya/Geonav por id ou nome.` (`111 chars`) | `{"dispositivo": str}` (obrigatório) |
| `tuya_controlar` | **Sim** (`_WRITE_EXACT`) | `Envia comando a dispositivo Tuya/Geonav (switch_1, temp_set, mode, bright_value). Exige confirmação no cartão.` (`110 chars`) | `{"dispositivo": str, "codigo": str, "valor": bool\|int\|str}` |
| `tuya_cena` | **Sim** (`_WRITE_EXACT`) | `Ativa uma cena ou automação (Tap-to-Run) da casa Tuya/Geonav por id ou nome. Exige confirmação no cartão.` (`105 chars`) | `{"cena": str}` (obrigatório) |
| `tuya_agente_consultar` | Não (só se `TUYA_A2A_URL` configurada) | `Consulta o agente de diagnóstico da Tuya via protocolo A2A (somente leitura; não altera estado de dispositivos).` (`112 chars`) | `{"pergunta": str}` (obrigatório) |

### 2.3 Regras de Segurança na Frente A

1. **Lista de bloqueio físico em código (`_BLOCKED_CATEGORIES`):**
   - Categorias Tuya de fechaduras, portões de garagem e centrais de alarme/segurança (`"ms"`, `"jtmspro"`, `"zigbeelock"`, `"videolock"`, `" safe"`, `"ckmkzq"`, `"garage_door_opener"`, `"mal"`) e códigos de comando de destravamento (`"unlock_"`, `"open_door"`, `"lock"`) são **recusados em código** em `tuya_controlar` antes e depois do cartão.
2. **Nota no cartão do `write_gate` (`_target_note` em `code_mode.py`):**
   - Quando o modelo chama `tuya_controlar` ou `tuya_cena`, o `ServerCatalog._target_note` (ou os próprios argumentos validados) identifica o alvo para o dono ver claramente no cartão do Telegram qual dispositivo será acionado.
3. **Roteamento em `central_ia/code_mode.py`:**
   - `ALLOWED_TOOLS["tuya"] = _TUYA_TOOLS`
   - `_SERVER_BLURBS["tuya"] = "Casa inteligente (Tuya e HomeGeonav): listar dispositivos, ler sensores e controlar luzes, tomadas, ar e cenas por cartão"`
   - `_TOOL_GROUPS["tuya"] = {"tuya"}` e inclusão de `"tuya"` em `_TOOL_GROUPS["casa"]`.
   - `_GROUP_KEYWORDS["tuya"]`:
     ```python
     r"\b(tuya|geonav|homegeonav|smart\s*life|lampadas?|luz|luzes|tomadas?|interruptor\w*"
     r"|ar-?condicionado|climatiz\w*|temperatura|fechaduras?|portao|portoes|cortinas?|persianas?"
     r"|sensores?|cenas?|acend\w*|apag\w*|lig[aeo]\w*|deslig\w*)\b"
     ```
4. **Trava de alegação falsa em `central_ia/agent_chat.py` (`_ACTION_CLAIMS`):**
   - Barra respostas em que o Gemma afirma *"liguei a luz"*, *"acendi a lâmpada"*, *"desliguei o ar-condicionado"*, *"ativei a cena"* sem que `tuya_controlar` ou `tuya_cena` conste em `executed_tools` (ou avisa que aguarda aprovação no cartão se houver `pending_for_turn`).
5. **Credenciais (`.env/tuya.json` via `TUYA_CREDENTIALS_FILE`):**
   ```json
   {
     "access_id": "...",
     "access_secret": "...",
     "endpoint": "https://openapi.tuyaus.com",
     "home_id": "opcional (para listar cenas de uma casa)",
     "a2a_url": "opcional (URL https do agente A2A Tuya)",
     "a2a_token": "opcional"
   }
   ```
   - `TuyaTools.__repr__` devolve sempre `"TuyaTools()"`. Nenhum token, chave ou payload de erro bruto vai para log ou exceção.

---

## 3. Frente B — "Ok, Google" no Tablet ↔ Chargar (`central_ia/voz_http.py`)

### 3.1 Fluxo Ponta a Ponta (Tablet Android + Tailscale → Chargar na e5)

O tablet Android (que já fica ligado na casa com Tailscale e Termux para o `pc_wake.py`) recebe o comando `"Ok, Google"` (via rotina do Gemini/Assistant acionando Tasker/MacroDroid ou script do Termux `termux-speech-to-text` / atalho de voz) e faz uma chamada HTTP direta para a VM `e5` pela Tailscale:

```mermaid
sequenceDiagram
    participant T as Tablet Android (Casa / Tailscale)
    participant V as VozHttpServer na e5 (<IP-E5>:8085/voz)
    participant R as telegram_runtime (chat_queue única)
    participant TG as Telegram do Dono

    T->>V: POST /voz (Bearer <token>, {"text": "acenda a luz do escritório"})
    V->>V: Valida Bearer token (hmac.compare_digest) e texto (1..1000 chars)
    V->>R: Submete na mesma chat_queue do TelegramPoller
    R->>TG: Envia no Telegram: "🎙️ [Voz]: acenda a luz do escritório"
    R->>R: Conversation.reply("acenda a luz do escritório")
    R->>TG: Envia cartão do write_gate (Confirmar / Recusar) + resposta no Telegram
    R-->>V: Retorna texto da resposta do Chargar
    V-->>T: HTTP 200 {"ok": true, "reply": "Pedido enviado ao cartão no Telegram, senhor."}
    T->>T: Lê "reply" em voz alta no tablet (TTS local Android / termux-tts-speak)
```

### 3.2 Regras de Segurança e Concorrência na Frente B

1. **Zero conflito com o bot do Telegram (sem erro HTTP 409):**
   - `central_ia/voz_http.py` roda **dentro do processo do `central-ia-chargar`**, iniciado por `telegram_runtime.py` quando `CHARGAR_VOICE_TOKEN_FILE` está definido.
   - Usa exatamente a mesma fila `chat_queue` (`ThreadPoolExecutor(max_workers=1)`) que processa as mensagens do Telegram: nunca há duas chamadas simultâneas ao `Conversation.reply()` nem segundo consumidor da API `getUpdates`.
2. **Isolamento de rede e autenticação:**
   - `CHARGAR_VOICE_HOST` (padrão `127.0.0.1`; na e5, `<IP-E5>` da Tailscale) e `CHARGAR_VOICE_PORT` (padrão `8085`).
   - `CHARGAR_VOICE_TOKEN_FILE`: arquivo em `.env/voz-token.txt` com token de no mínimo 32 caracteres, comparado com `hmac.compare_digest`.
3. **Bloqueio de confirmação por voz:**
   - Assim como no áudio do Telegram (`telegram_media.py`), requisições em `POST /voz` **nunca** passam por `write_gate.handle_reply`, nem pelo fluxo `CONFIRMO`/`REPROVAR` da GRU. Se o texto falado for `"CONFIRMO"`, `"CONFIRMO ESCRITA"` ou formato de GRU, `POST /voz` recusa na hora com `"Confirmações de escrita e GRU só podem ser feitas diretamente no Telegram."`.

---

## 4. Arquivos a Criar / Modificar na Fase 2

| Arquivo | Ação | Descrição |
|---|---|---|
| `central_ia/tuya_tools.py` | Criar | Cliente Tuya OpenAPI v2.0 (HMAC-SHA256, stdlib) + cliente opcional A2A só-leitura e ferramentas `tuya_listar`, `tuya_status`, `tuya_controlar`, `tuya_cena`, `tuya_agente_consultar`. |
| `central_ia/voz_http.py` | Criar | Servidor HTTP (`POST /voz`) autenticado por Bearer token para receber comandos de voz do tablet pela Tailscale e devolver `{"ok": true, "reply": "..."}`. |
| `central_ia/mcp_http_server.py` | Modificar | Carregar `load_tuya_tools` quando `TUYA_CREDENTIALS_FILE` estiver definido no ambiente. |
| `central_ia/code_mode.py` | Modificar | Registrar `"tuya"` em `ALLOWED_TOOLS`, `_SERVER_BLURBS`, `_TOOL_GROUPS`, `_GROUP_KEYWORDS` e nota de alvo em `_target_note`. |
| `central_ia/write_gate.py` | Modificar | Adicionar `tuya_controlar` e `tuya_cena` em `_WRITE_EXACT` e `_TOOL_LABELS`. |
| `central_ia/agent_chat.py` | Modificar | Adicionar trava em `_ACTION_CLAIMS` para alegações de ligar/desligar dispositivo ou ativar cena sem execução da ferramenta. |
| `central_ia/telegram_runtime.py` | Modificar | Subir `VozHttpServer` opcional (`CHARGAR_VOICE_TOKEN_FILE`) ligado à fila da conversa e espelhando no Telegram do dono. |
| `deploy/reimplantar-e5.sh` | Modificar | Incluir `central_ia/tuya_tools.py` e `central_ia/voz_http.py` na lista de arquivos copiados para a e5. |
| `tests/test_tuya_tools.py` | Criar | Testes unitários TDD da OpenAPI Tuya, assinatura HMAC, bloqueio de fechaduras/portões, A2A e limites de 150 chars. |
| `tests/test_voz_http.py` | Criar | Testes unitários TDD do servidor `/voz`, autenticação, recusa de confirmações por voz e integração com a fila. |
| `tests/test_code_mode.py`, `tests/test_write_gate.py`, `tests/test_agent_chat.py` | Modificar | Testes de frases de roteamento Tuya/Geonav, rótulos do cartão e trava `_ACTION_CLAIMS`. |
