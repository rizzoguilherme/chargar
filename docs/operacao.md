# Operação do projeto (frentes, serviços e modelos)

Referência detalhada que saiu do `AGENTS.md` em 12/11/2026, sem cortes. Estado vivo e pendências:
`HANDOFF-estado-atual.md`; detalhe de cada frente: `docs/handoffs/`. Exceções de segurança citadas
aqui: `docs/seguranca-excecoes.md`.

## Janela do Chargar no Windows

> **21/11/2026:** a e5 agora roda na VM `vm-servidor` (GCP); a e5 da Oracle está parada. Onde este documento diz "e5", leia a VM do GCP. Ver `docs/handoffs/HANDOFF-migracao-gcp.md`.


A janela compartilha histórico, ferramentas e cartões com o Telegram. Respostas de pedidos da janela
ficam nela; os cartões aparecem nos dois canais. Texto livre, `/contexto` e `/zerar` são aceitos;
GRU e os demais comandos continuam pelo Telegram. Voz e imagens na janela ficam para outra fase.

Antes do deploy, na e5: gerar `.env/janela.key` com pelo menos 32 caracteres aleatórios, modo `600`,
sem imprimir a chave; configurar `AVATAR_HOST=<IP-E5>` e `AVATAR_DECISION_PEER=<IP-PC>` em
`.env/hosts.env`. O serviço lê `AVATAR_TOKEN_FILE=/home/ubuntu/central-ia/.env/janela.key`;
sem chave/host válidos, a unidade configurada não inicia. A porta padrão é `8765`, ligada apenas ao
IP da Tailscale. No painel da Tailscale, permitir somente PC → e5:8765. Não expor na internet.

O deploy copia a árvore de trabalho: executar a partir de uma árvore limpa do commit aprovado, para
não levar WIP. Provar primeiro com bot de teste separado, sem um segundo consumidor do token de produção.

No PC, com Tailscale conectada, executar `powershell -File scripts/criar-atalho-janela.ps1` uma vez.
Depois, abrir **Chargar** no Desktop. Também funciona em `http://<IP-E5>:8765/` no navegador.
A página pede a chave da e5, que deve ser obtida pelo dono por canal privado; ela não vai na URL nem
fica salva no navegador. Recarregar pede a chave novamente. Fechar e reabrir recebe até 20 eventos
pendentes de no máximo 10 minutos; o histórico completo não é persistido.

## Frentes
- **Piloto GRU** (`pilots/`, `central_ia/gru_*.py`): mensagem, conferência humana, PagTesouro por
  Playwright, boleto em PDF. O operador aprova tudo que sai da máquina. O PDF é gerado pelo
  **trabalhador da GRU** (`gru_worker.py`, HTTP com autenticação por token na e2); o Chargar o chama por `gru_remote.py`.
- **Chargar** (bot de produção @SeuBot) (`central_ia/{agent_chat,telegram,telegram_runtime,code_mode,mcp_*}.py`):
  Telegram em polling, conversa com o modelo local pelo combo `mcp-codemode` do OmniRoute, modo de
  código MCP (`search_tools` e `execute_code`, em Docker) e a conferência CONFIRMO/REPROVAR da GRU.
  Roda na e5. Ver `docs/handoffs/HANDOFF-chargar.md` e `docs/mcp-code-mode.md`.
  Notion F1 no ar na e5: `central-ia-mcp-notion`, porta 8706, escrita pelo cartão do `write_gate`; reiniciar esse serviço após mudar `notion_tools.py` (o deploy não o reinicia). Handoff: `docs/handoffs/HANDOFF-notion-e5.md`.
  Ferramentas leves: no ar (~80% menos contexto, comprovado); núcleo + grupos sob demanda, guardas preservadas. Ver `docs/handoffs/HANDOFF-ferramentas-leves.md`.
  Busca por datas (implantada em 08/11, e5 e MCP PC): `notion_buscar` filtra criação/alteração;
  `obsidian_buscar` filtra a última alteração disponível. Dia/intervalo em `America/Sao_Paulo`;
  criação original de nota copiada não é inferida. Operação: `docs/handoffs/HANDOFF-aprovacao-datas.md`.
  Google Agenda direto: `agenda_criar_evento` só é anunciado no MCP PC após consentimento OAuth do dono
  (`GOOGLE_CALENDAR_TOKEN_FILE`); criação na agenda principal sempre por cartão. Sem Zapier, convidados
  ou exclusão. Código integrado e serviços reiniciados em 08/11; consentimento ainda pendente.
  Setup e evidências: `docs/handoffs/HANDOFF-agenda-google.md`.
  Google ampliado (10/11; `central_ia/google_common.py`, `gmail_google_tools.py`, `drive_google_tools.py`, `sheets_google_tools.py`, `tasks_google_tools.py`, `calendar_google_*.py`): Gmail (ler e enviar), Drive, Planilhas, Tarefas e Agenda. Seis escopos (`google_common.ALL_SCOPES`): `calendar.events.owned`, `gmail.readonly`, `gmail.send`, `drive`, `spreadsheets`, `tasks`. Escrita (enviar, criar, atualizar, apagar, compartilhar, concluir) sempre por cartão do `write_gate`. Escritas só são anunciadas e executadas com o token de escrita do Chargar (`MCP_WRITE_TOKEN_FILE`, `mcp_http_server.py`); clientes MCP diretos só leem. Dado do Google: ver exceção do modo nuvem. Handoff: `docs/handoffs/HANDOFF-google-ampliado.md`.
  Roteamento por palavra-chave (`_TOOL_GROUPS` e `_GROUP_KEYWORDS` em `code_mode.py`): servidor ou ferramenta nova entra nos DOIS dicionários e ganha teste de frase. Sem isso o modelo não a vê (aconteceu com Google e Brave em 10/11).
  A e5 corta a descrição de cada ferramenta em 150 caracteres antes de mostrá-la ao modelo: o essencial vem primeiro (o `app:<nome>` do `pc_abrir` ficou de fora em 12/11 e o Gemma recusava abrir apps).
  Autonomia no PC (F5, no ar desde 12/11): arquivos pelo Everything (HTTP em `127.0.0.1:8714`), apps de lista fechada, `pc_print` e sessões Claude/Codex no MCP do PC; trava `_ACTION_CLAIMS` em `agent_chat.py`. Reiniciar o MCP do PC: administrador, parar o PID da porta 8700, esperar 5 s, iniciar a tarefa. `docs/handoffs/HANDOFF-autonomia-pc.md`.
  Gateways HTTP na e5 (10/11, `scripts/mcp_gateway_e5.py`, só loopback com Bearer): Headroom em `127.0.0.1:8710` (`central-ia-mcp-headroom`) e Brave em `127.0.0.1:8711` (`central-ia-mcp-brave`). Brave: `cloud: true`, cota de 200 buscas/mês (`mcp_budget.py`), só `brave_web_search`. Headroom: `headroom_compress`, `headroom_retrieve`, `headroom_stats`. Detalhes: `docs/handoffs/HANDOFF-mcp-gateways-e5.md`.
  Debounce de texto (10/11; `telegram_lote.py`): mensagens de texto do mesmo chat esperam `CHARGAR_DEBOUNCE_S` segundos (padrão 5; 0 desliga) e saem como um lote só. Comandos, confirmações e mídia não entram no lote. Fase 2 (mídia no lote) não iniciada: exige separar a preparação da mídia da resposta do modelo.
  Link de vídeo sem `/video` (10/11, `telegram_runtime.py`): link + pedido ligado ao vídeo (mesma janela do lote, ou comentário até 90 s antes; `_VIDEO_INTENT`) roda a análise e entrega ao modelo; link sem pedido, ou com fala sem relação, só pergunta o motivo, sem baixar, e a próxima fala (até 300 s, também por reply) vale como pedido. `/video` explícito injeta a análise na memória curta como dado externo. Memória curta: 10 turnos. `/contexto` usa `CHARGAR_CONTEXT_TOKENS` (padrão 65536). 
  `memoria_buscar` (`memoria_tools.py`, `rag.py`) busca por significado nas notas do Obsidian, na e5, sobre o cofre vivo
  `/home/ubuntu/obsidian-central`, espelhado com o PC pelo Syncthing nos dois sentidos (10/11; `scripts/instalar-obsidian-*`; a tarefa `scp` antiga foi desligada). As ferramentas `obsidian_*` rodam na e5 (`central-ia-mcp-obsidian`, 8713). `obsidian_listar` mostra pastas e árvores.
  Base RAG da Tesouraria/SEF (`tesouraria_rag.py`, `tesouraria_tools.py`, `scripts/ingerir_tesouraria.py`): índice SQLite dedicado Parent-Child fora do Obsidian (`C:\dev\tesouraria-kb\` no PC; `/home/ubuntu/tesouraria-kb/` na e5), 4 ferramentas somente leitura (`tesouraria_listar`, `tesouraria_buscar`, `tesouraria_ler`, `tesouraria_relacionados`) em `central-ia-mcp-tesouraria` (`127.0.0.1:8716`) e modo `--stdio` local no PC. Handoff: `docs/handoffs/HANDOFF-rag-tesouraria.md`.
  Documento do dono (`arquivo_sessao.py`, PDF/docx/pptx/xlsx/txt/md até 10 MB, só leitura): pasta temporária por sessão, apagada no `/zerar`, em 1 h e ao reiniciar; entra como dado privado e não confiável (trava nuvem e `delegar`), curto inteiro, longo por `arquivo_buscar`/`arquivo_ler`; `/salvar [nome]` grava em `DOCUMENTOS_DIR` pelo `write_gate`.
  Foto e voz (`telegram_media.py`): foto vai ao Gemma local (`CHARGAR_VISION_URL`); voz vai ao Whisper da e5 desde 10/11
  (`asr_server.py`, `central-ia-asr`, `ASR_HOST`/`ASR_PORT` (padrão loopback 8081); desde 10/11 a e5 escuta no IP da Tailscale, por drop-in em `/etc/systemd/system/central-ia-asr.service.d/bind.conf` com `.env/asr-bind.env`, para a Ponte do PC usar; `CHARGAR_ASR_URL` (IP da Tailscale da e5) + `CHARGAR_ASR_TOKEN_FILE` em `.env/hosts.env`; a tarefa "Central IA - ASR do PC" está desativada desde 10/11); mídia nunca confirma escrita nem GRU.
  `/ligar` (ferramenta local `pc_ligar`, `pc_wake.py`) liga o PC por Wake-on-LAN pelo tablet (Termux)
  e avisa quando o MCP do PC responde.
  `/desligar` exige aprovação pelo botão ou reação 👍 no cartão e agenda 60 s para cancelar; `/cancelar_desligar` cancela,
  `/maestri` abre pela tarefa limitada do Windows. Arquivar no Notion fica restrito a "Notas do Chargar";
  apagar no Obsidian move à lixeira datada. Operação e pendências: `docs/handoffs/HANDOFF-pc-comandos.md`.
  Indicador de trabalho (detalhes em `docs/historico/HANDOFF-sessao-2026-11-03.md`): reação 👀, depois 🤔 e 👍/👎, mais `typing`; o
  indicador encerra antes de a resposta sair. Passados 8 s sem resposta, o bot envia o GIF `assets/chargar-espera.gif` e o apaga depois
  (a resposta nunca o espera). Envio final com retry só em falha de conexão.
  Astra: reações fora do cartão pendente são recebidas em silêncio; só 👍/👎 do dono no cartão exato decidem escrita. Voz de volta pela ElevenLabs (exceção de voz em Segurança; `elevenlabs_tts.py`; o TTS local do PC deixou de ser usado)
  (legado, desligado na e5 ao ligar a ElevenLabs: `tts_server.py` na tarefa "Central IA - TTS do PC", porta 8083; na e5 `CHARGAR_TTS_URL` e `CHARGAR_TTS_TOKEN_FILE`), só quando o dono
  manda áudio ou pede; navegador de leitura `web_ler` (`web_tools.py`), **roda na e5** (unidade `central-ia-mcp-web`, `.venv-web`, Chromium; o PC não participa), só domínios de `.env/navegador-dominios.txt` **da e5**, sem login;
  o deploy copia o código mas NÃO reinicia essa unidade (`sudo systemctl restart central-ia-mcp-web`),
  tratado como conteúdo não confiável e como fonte pública (bloqueado depois de leitura privada).
  Consulta ao Claude Code (`/claude` e `delegar` tipo `consulta`, pela ponte do PC; Codex e `agy` desligados): `docs/handoffs/HANDOFF-ponte-de-agentes.md`.
  Sessões do Maestri pelo Telegram (Wire, só pelo PC): `/sessoes`, `/sessao`, `/enviar`, `/recusar`, `/encerrar`; `/aprovar` recusa de propósito; escrita sempre aprovada pelo botão ou reação 👍 no cartão; terminais só de lista fechada e comando aprovado: `docs/handoffs/HANDOFF-f3-wire.md`.
  Sessão dedicada "Sessao Chargar", `acceptEdits` em `C:/dev/chargar-sessoes`, envio validado; só publica `Sessao pronta.`. Retorno de conteúdo ao Telegram e criação/orquestração de agentes são pontos abertos; Regente fora das listas.
  Pré-requisito da Ponte do PC: Deno no PATH (runtime JS do yt-dlp para YouTube; instalado em 10/11 com `winget install DenoLand.Deno`). Sem ele o yt-dlp responde `Requested format is not available`. Mudança de código na Ponte só entra com o processo antigo encerrado (PID na porta 8082) e a tarefa iniciada de novo.
  Vídeo do Instagram e do YouTube (vídeo público único: `watch?v=`, `youtu.be/`, `shorts/`; sem playlist, canal nem cookie; URL normalizada pelo id e duração acima de 180 s recusada): `/video <link> [resumo]`, só o link, ou link + pedido na mesma mensagem (a Ponte baixa, transcreve, descreve quadros e analisa; o resultado entra no Gemma só como dado não confiável): `HANDOFF-estado-atual.md`.
  Variáveis do `/ligar` em `.env/hosts.env` da e5: `WAKE_HOST` (liga o recurso), `WAKE_PORT`, `PC_CHECK_ADDR`;
  `WAKE_KEY` na unidade. Detalhes em `docs/handoffs/HANDOFF-pc-ligar.md`.
  Comandos do dono, tratados antes do modelo (`telegram_runtime.py`): `/start`, `/modelo`, `/ferramentas`, `/contexto`,
  `/zerar`, `/desligar`, `/cancelar_desligar`, `/maestri`, `/claude`, `/uso`, `/video`, `/salvar`, os de sessão do Maestri Wire (`/sessoes`, `/sessao`, `/enviar`, `/recusar`, `/encerrar`; `/aprovar` recusa; ver `docs/handoffs/HANDOFF-f3-wire.md`), mais `/codex` e `/agy` (respondem "indisponível") e
  o pedido de ligar o PC por frase exata (`/ligar`, `ligar pc`, `ligar o pc`, `liga o pc`, `liga pc`; `pc_wake.py`).
  Ferramentas locais do modelo (`agent_tools.py`, `pc_wake.py`, `e2_restart.py`, `chamado_tools.py`): `pensar`, `delegar`, `pc_ligar`, `e2_reiniciar`,
  `chamado_criar` (cartão) e `chamado_status` (grupo `chamados`, anunciadas só quando a mensagem fala de chamado ou correção).
  Rotinas (`rotina_tools.py`, grupo `rotinas`): "todo dia às 7h me resuma a agenda" vira `rotina_criar` (cartão); `var/rotinas.json` na e5, hora de São Paulo, `dias` opcional, relido a cada 30 s; `rotina_listar` e `rotina_apagar` (cartão).
  Chamados em `.env/hosts.env` da e5: `GITHUB_CHAMADOS_REPO` (`dono/repo`), `GITHUB_CHAMADOS_WRITE_TOKEN_FILE` e
  `GITHUB_CHAMADOS_READ_TOKEN_FILE` (arquivos em `.env/`, tokens diferentes); sem os três, as ferramentas não existem.
  PC sem janela: `scripts/tarefas-pc-headless.ps1` já aplicado; Ponte em S4U (ASR do PC desativado), logon + gatilho a cada 5 min; Sincronizar documentos em S4U (intervalo atual: 10 min). TTS e Maestri continuam Interactive.
- **Runner de E2E** (`central_ia/runner_e2e.py`, tarefa "Central IA - Runner E2E" por `scripts/registrar-tarefa-runner.ps1`): no PC, consulta o GitHub a cada 60 s; comentário `/e2e` (ou `/e2e fumaca`) do dono em PR `chamado/*` roda o cenário no Telegram Web contra o **Bot de teste** e comenta o resultado no PR. Config em `.env/runner-e2e.env` (ou ambiente): `GITHUB_CHAMADOS_REPO`, `GITHUB_CHAMADOS_READ_TOKEN_FILE`, `GITHUB_CHAMADOS_WRITE_TOKEN_FILE`, `E2E_OWNER_LOGIN`, `E2E_BOT_USERNAME`, `E2E_PROD_BOT_USERNAME` (recusa se o Bot de teste for o de produção). Requer `playwright` (`pip install playwright` + `playwright install chromium`) e o login da conta de teste feito uma vez no perfil `var/e2e-profile/`. Estado: `var/runner_e2e_handled.json`.
- **SAG:** coletor na worktree `.tarefa/sag-coletor`, sem integração à main; estado e limites em `docs/handoffs/HANDOFF-sag.md`.
- **Adiados:** WhatsApp Cloud API (falta o CNPJ) e avatar. O código existe (`whatsapp*.py`,
  `avatar_*`, `gateway.py`), mas não é implantado: `docs/adiados/ideias-adiadas-whatsapp-avatar.md`.
- **Orquestração experimental** (`docs/orquestracao.md`): protocolo, SQLite, executor no OmniRoute,
  verificador Docker.

Infraestrutura: PC com RTX 5060 Ti de 16 GB rodando llama.cpp (WSL, vigiado por tarefa S4U a cada 5 min), Ponte e MCP `casa` (planilhas,
documentos, agenda de leitura, controle do PC); VM `central-ia-e5-flex` (16 GB, Tailscale <IP-E5>) com OmniRoute, **Chargar**, MCP Notion, Google (8712), Obsidian (8713) e o ASR; VM
`central-ia-gateway-gru-e2` (954 MB, Tailscale <IP-E2>) só com o trabalhador da GRU.
Os endereços da Tailscale aparecem nos documentos como `<IP-PC>`, `<IP-E5>` e `<IP-E2>`; os valores ficam em
`.env/hosts-tailscale.txt` (ignorado pelo git).


## Modelos locais (padrão atualizado em 07/11/2026)
- O `llama-server` roda em **modo roteador** (`C:\dev\llama-cpp\models.ini`, fora do repo), um modelo
  por vez na GPU. O campo `model` escolhe o preset: `gemma-64k`, `gemma-128k`, `gpt-oss-64k`,
  `gpt-oss-128k` (Gemma 128K: KV q4_0; presets 64K: f16; gpt-oss 128K: q8_0). Subir ou pré-carregar:
  `C:\dev\llama-cpp\start-llama.ps1 -Preset ...`.
- **Histórico (10/11 a 04/12; o padrão atual é o Gemma 4 12B QAT, `gemma12-64k`, nas linhas abaixo): Gemma 4 26B, raciocínio desligado (`chat-template-kwargs`), 64K, KV K/V q8_0, `flash-attn = on` (preset `gemma-64k` no `~/llama/models.ini` do WSL).** Medido: a 64K, KV f16 gerou 23 tok/s contra 43 com q8 (f16 vaza da VRAM). `gemma-128k` fica no `models.ini` (OpenCode e lançador antigo). Melhor em código
  no benchmark histórico (96% das execuções a 64K), com
  visão (mmproj na CPU). O gpt-oss é o mais rápido (118 tok/s), mas aprova 67% e falha em memória
  longa. Ponto fraco do Gemma: 0/9 em referência entre documentos ("dois saltos").
- **Padrão do chat desde 04/12 (tarde): `mcp-codemode` = `llamacpp-pc/gemma12-64k`** (Gemma 4 12B QAT, 64K, sem fallback), trocado pelo painel do OmniRoute da e5. Na e5 foram instalados `python3-pypdf` e `python3-openpyxl` pelo apt (04/12; PDF e xlsx no Telegram falhavam sem eles; versões 4.0.2 e 3.1.2, abaixo das fixadas no `pyproject.toml`). Reverter: voltar o passo do combo para `llamacpp-pc/qwen3.5-9b-abliterated`. `/trocar_modelo qwen` segue valendo.
- **Desde 04/12:** presets `gemma12-64k` (q8_0, padrão de visão e vídeo) e `gemma12-128k` (q4_0; errou um print que o 64k acertou) no `~/llama/models.ini`: Gemma 4 12B QAT Q4_0 (7 GB) com mmproj na GPU. Corpus 36/36, visão ~2 s, ver `docs/benchmarks/visao-alternativas-2026-12-04.md`. `gemma-64k`/`gemma-128k` (26B) seguem como reserva; backup `models.ini.bak-gemma12-*`. No OmniRoute da e5 já responde como `llamacpp/gemma12-64k` (sem registro nem combo); `/trocar_modelo gemma12` aponta para ele.
- **Desde 28/11:** padrão do combo `mcp-codemode` é `llamacpp/qwen3.5-9b-abliterated` (Q6_K, 32K, mmproj; 55 tok/s); `gemma-64k` continua no `models.ini` e acessível por `/trocar_modelo gemma` no Telegram (atalhos: `qwen`, `gemma`, `gemma128`, `bonsai`, `padrao`). `hermes-4-14b` e `qwen3.5-9b-q4` saíram. Medição: `docs/benchmarks/candidatos-chargar-2026-11-28.md`. Chargar completo no PC (`chargar_pc`, voz `127.0.0.1:8086`, janela `127.0.0.1:8765`, `scripts/iniciar-chargar-pc.ps1`) e Redis: `docs/handoffs/HANDOFF-chargar-local.md`.
- OmniRoute da e5 tinha `mcp-codemode` (`gemma-64k` sozinho de 10/11 a 28/11, só local, sem nuvem), usado
  pelo Chargar com chave própria; sem o PC ligado ele não tem modelo e responde isso.
- OmniRoute da VM: `agente-whatsapp` e `local-<preset>` sem fallback. OmniRoute local (OpenCode):
  `local-gemma-64k`, `local-gemma-128k`, `local-gptoss-64k`, `local-gptoss-128k`, `local-coding`,
  `free-coding`.
- Números e método: `docs/benchmarks/modelos-locais.md`. Quem ocupa a GPU em cada situação:
  `docs/plano-gpu-por-situacao.md`. Candidatos ainda não testados: `docs/pesquisa-modelos/`.

## Orquestração: o que os dados do projeto dizem
- Em sessão longa o custo é o contexto relido a cada turno (~167 mil tokens por turno medidos);
  delegar só compensa se reduzir os turnos do coordenador (`docs/missao.md`, prova F1).
- O servidor local atende uma requisição por vez: subagentes locais rodam em fila, sem paralelismo.
- Todo código do executor precisou de revisão; testes bem escritos não bastaram. Coordenador forte
  escreve spec e testes e revisa; modelo local executa tarefas pequenas e bem especificadas, ou
  trabalha sozinho numa sessão. O Gemma como orquestrador (decompor e delegar) não foi medido.
