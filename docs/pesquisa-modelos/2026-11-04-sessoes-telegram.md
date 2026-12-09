# F3 — Sessões de Claude Code, Codex e Antigravity no Maestri, controladas pelo Telegram

Autor: Sondador · Data: 04/11/2026 · Escopo: pesquisa; nada foi instalado, ligado, pareado nem alterado no projeto.
Legenda: **[F]** fato verificado (fonte ou comando rodado) · **[P]** palpite ou inferência, não verificado.

## Versões e estado do PC (comandos rodados em 04/11/2026)
- Claude Code **2.1.318** (`claude --version`). Codex CLI **0.166.0** (`codex --version`). `agy` **1.4.12** (`agy --version`).
- Maestri **0.30.0** (`appVersion` do `manifest.json` do diretório de dados do app).
- Plugin `telegram@claude-plugins-official` **0.0.7**, instalado e habilitado no escopo `user` (`installed_plugins.json` e `settings.json`). A pasta `~/.claude/channels/telegram/` está **vazia**: não há token nem pareamento.
- **`bun` não está instalado** (`bun --version`: comando não encontrado). O plugin exige Bun.
- Servidor Wire do Maestri **desligado**: nenhum processo escuta na porta 7434 (`netstat -ano`).

## Pergunta (a): `claude remote-control` e o canal oficial do Claude Code para Telegram

### Remote Control
- **[F]** Controla uma sessão local pelo claude.ai/code e pelo app Claude do celular. Não é Telegram. `claude remote-control --help` mostra: `--name`, `--permission-mode <acceptEdits|auto|bypassPermissions|default|dontAsk|plan>`, `--spawn <same-dir|worktree|session>`, `--capacity <N>` (padrão 32), `--continue`, `--session-id`.
- **[F]** Fonte: https://code.claude.com/docs/en/remote-control (lido em 04/11/2026): exige assinatura Pro/Max/Ultra/Team/Enterprise, "API keys are not supported"; "makes outbound HTTPS requests only and never opens inbound ports"; "the session transcript, including your messages, Claude's responses, and tool activity, is stored on Anthropic servers"; "Claude Code keeps permission prompts … open until you answer them"; se o notebook dorme, reconecta sozinho ao voltar.
- **[F]** O `agy` também tem `--remote-control` e `agy remote-control start|status|stop` (daemon), conforme `agy --help` e `agy remote-control --help`. Não testei.
- **[P]** Serve ao operador que quer usar o app Claude no celular em vez do Telegram. Para o Chargar abrir a sessão e devolver o link pelo Telegram seria preciso ler o que o comando imprime; não verifiquei se o link sai em texto estável.

### Canal oficial para Telegram (Channels)
- **[F]** Fonte: https://code.claude.com/docs/en/channels e `/channels-reference` (lidos em 04/11/2026). É "research preview": a sintaxe de `--channels` e o contrato "may change"; `--channels` não aparece em `claude --help`. Exige login claude.ai (ou chave de Console) e não existe em Bedrock/Vertex/Foundry. Pro/Max sem organização não passam por controles de admin.
- **[F]** Funcionamento (README e `server.ts` do plugin 0.0.7): servidor MCP em Bun, bot em polling, um bot por token; sessão iniciada com `claude --channels plugin:telegram@claude-plugins-official`; pareamento por código de 6 caracteres e `dmPolicy: allowlist` por ID numérico; ferramentas `reply`, `react`, `edit_message`; fotos baixadas para `~/.claude/channels/telegram/inbox/`. O servidor declara `claude/channel` e `claude/channel/permission`.
- **[F]** **Permission relay**: o prompt de permissão da sessão vai ao Telegram com botões; a doc diz: "Anyone who can reply through the channel can approve or deny tool use in your session, so only allowlist senders you trust with that authority". O diálogo local continua aberto.
- **[F]** A sessão só recebe mensagens enquanto o processo `claude` interativo está aberto ("for an always-on setup you run Claude in a background process or persistent terminal").
- **[F]** `reply` aceita `files` com caminhos absolutos e recusa só o estado do canal (`assertSendable`, `server.ts:144-152`): a sessão pode mandar qualquer arquivo legível ao chat do dono. Para o dono isso é aceitável; vale registrar.
- **[F]** O código do plugin mata o processo anterior que segurar o mesmo token (`bot.pid`, `server.ts:56-75`). Token em uso pelo Chargar de produção daria 409 (regra do `AGENTS.md`). **Precisa de bot próprio**, nunca o token de produção.

## Pergunta (b): o Maestri tem API, socket ou chat nativo com Telegram? O CLI funciona fora de um terminal?

- **[F] CLI fora do terminal: não.** `env -u MAESTRI_PIPE -u MAESTRI_TERMINAL_ID -u MAESTRI_WORKSPACE_ID -u MAESTRI_CLI -u MAESTRI_DATA_DIR maestri list` respondeu: "maestri: only available inside Maestri terminals (MAESTRI_PIPE not set)". Dentro do terminal o CLI usa uma variável `MAESTRI_PIPE`; **[P]** a ponte do PC (tarefa agendada) não herda isso. `maestri say`/`recall` são "Maestri Chat only" (`maestri say --help`), e `maestri list` desta sessão mostrou só o agente "Regente" conectado.
- **[F] Existe API oficial: Maestri Wire** (beta). Fonte: https://themaestri.app/en/docs/wire (lida inteira em 04/11/2026).
  - HTTPS/WSS na porta **7434** por padrão, certificado autoassinado com chave pública fixada (SHA-256); `Host` só IP, `localhost`, `.local` ou `.ts.net`; sem CORS; "Private network only" aceita só Tailscale.
  - Pareamento: `POST /pair` com código de 6 dígitos (válido 5 min, uso único, só emitido com a aba aberta) ou senha; devolve **token de 64 hex**; o host guarda só o SHA-256; ocioso por 30 dias é esquecido; cada pareamento gera notificação no host e aparece em "Devices" com nome editável e revogação.
  - Papéis: `owner` (tudo) e `guest` (só leitura; toda escrita dá 403).
  - Rotas úteis: `POST /api/terminals/{id}/prompt` (texto), `POST .../approve` e `.../reject` (responde prompt Y/n pendente), `POST .../kill`, `.../restart`, `.../unload`; `GET .../chat` e `WS .../chat/stream` (histórico e respostas do agente como **texto limpo**, com `status`: `idle|working|needsAttention|notRunning|unloaded`); `GET /api/workspaces/{ws}/feed` (prévia das últimas linhas); `POST /api/workspaces/{ws}/terminals` (cria terminal com `presetId`, `command`, `roleId`...); `GET|PUT /api/terminals/{id}/settings` (`command`, `workingDirectory`, `roleId`).
  - Anexos: `POST .../attachments` (até 8 MiB, 15 min de vida).
  - "Anything a paired device can do, a leaked token can do until it is revoked."
- **[F]** O changelog cita "Maestri Chat on Your Phone" e o app **Maestri Remote** (iPhone/iPad), que usa o mesmo Wire (https://www.themaestri.app/en/changelog).
- **[F]** Não encontrei, na documentação do Wire nem no changelog, integração do Maestri com Telegram. **[P]** Ausência na busca não prova que não exista.
- **[F]** A ponte do projeto hoje roda no PC (porta 8082) e já tem o padrão "e5 chama ponte do PC" (`docs/handoffs/HANDOFF-ponte-de-agentes.md`).

## Pergunta (c): `codex exec resume`/`--json` e `agy` como sessões por processo

- **Claude (por processo)** — **[F]** `claude --help`: `--session-id <uuid>`, `-r/--resume`, `--fork-session`, `--output-format json|stream-json`, `--input-format stream-json` (processo persistente), `--permission-mode`, `--permission-prompts <host|none>` ("none": o que pediria permissão é negado), `--max-budget-usd`, `--restricted`, `--allowedTools`/`--disallowedTools`. **Testado em 04/11/2026** (pasta temporária vazia): `--session-id` no turno 1 e `--resume` no turno 2 funcionam e o JSON traz `usage` e `total_cost_usd`.
- **Codex (por processo)** — **[F]** `codex exec resume [SESSION_ID|--last] [PROMPT]` existe; aceita `--json`, `-m`, `-i`, `--ephemeral`, `--skip-git-repo-check`, `-c chave=valor` e `--dangerously-bypass-approvals-and-sandbox`. **O `resume` não lista `-s/--sandbox`** no `--help`; só o `codex exec` raiz tem `-s`, `-C`, `--add-dir`. **[P]** o sandbox da retomada vem do `config.toml` ou de `-c sandbox_mode=...`; não testei. O projeto mantém **Codex consulta DESLIGADO** porque `read-only` não garante isolamento de leitura (`AGENTS.md`).
- **agy (por processo)** — **[F]** `agy --print`/`-p`, `--mode accept-edits|auto|plan`, `--conversation <id>`, `-c/--continue`, `--output-format text|json|stream-json`, `--input-format stream-json`, `--sandbox` ("terminal restrictions"), `--model`, `--effort`. **Continua DESLIGADO** (só leitura não provada; cota esgotada em 03/11; roteiro de prova no `docs/handoffs/HANDOFF-ponte-de-agentes.md`). Não rodei o `agy`.

## Pergunta (d): tabela de opções e riscos

| # | Caminho | Quem executa o quê | Permissão | O que precisa | Veredito |
|---|---|---|---|---|---|
| 1 | **Maestri Wire pela ponte do PC** (token na ponte, e5 só chama a ponte) | Terminais que já existem no Maestri (Claude, Codex, agy), no PC | A do terminal. `approve`/`reject` respondem pelo Telegram; **terminais com preset "Livre" não podem ser alvo** | Wire ligado, pareamento (código de 5 min), token em arquivo fora do git, rotas novas na ponte | **Recomendado** |
| 2 | Claude por processo (`-p --resume`) na ponte | Um `claude` por turno, em pasta da lista fechada | `--permission-mode default` ou `acceptEdits`, `--permission-prompts none`, `--allowedTools` explícito | Código novo no `bridge_runners.py` (fica próximo da F2) | **Reserva**; não aparece no canvas do Maestri |
| 3 | Canal oficial Telegram (`--channels`) | Um `claude` interativo, aberto num terminal do Maestri | Relay de permissão por botão; qualquer ID da allowlist aprova | Instalar Bun, bot novo, token, pareamento, sessão sempre aberta | Não agora: preview, segunda porta de entrada fora do Chargar, contorna a regra "tudo passa pelo Chargar" |
| 4 | Remote Control (app Claude/claude.ai) | `claude` no PC | `--permission-mode` na partida; prompt respondido no app | Login claude.ai; processo `claude remote-control` aberto | **Complemento sem código**, não é Telegram |
| 5 | Codex por processo (`exec resume`) | Um `codex` por turno | Sandbox a provar | Prova de isolamento + código | Depois; hoje desligado |
| 6 | `agy` por processo | Um `agy` por turno | `--mode plan` a provar | Cota + prova de leitura/escrita | Depois; hoje desligado |

### Riscos por caminho
1. **Wire** — **[F]** o token `owner` digita em qualquer terminal do Maestri: equivale a executar comandos como o usuário do Windows. Mitigações: token no PC só (nunca na e5), arquivo com ACL do usuário, "Private network only", pareamento nomeado ("Ponte Telegram"), lista fechada de terminais permitidos **no código da ponte** (o Wire não restringe por pasta nem por terminal), recusar terminais cujo comando tenha `--dangerously-skip-permissions` ou preset "Livre" (a memória do projeto registra que a equipe do Maestri roda sem permissão), beta ("shapes may still change"; `protocolVersion` marca quebra). **[P]** Resposta do agente em texto limpo vem do `chat`; o Wire diz que "terminal output is never parsed into chat messages", então só aparece o que o coordenador do Maestri registrou.
2. **Processo por Claude** — **[F]** custo: cada turno reenvia o transcrito inteiro (ver estimativa abaixo). Escrita só em pasta da lista; `--permission-prompts none` evita travar esperando um humano que não está no terminal, mas nega o que pedir permissão. `--max-budget-usd` limita o gasto por chamada.
3. **Channels** — **[F]** `reply` pode anexar qualquer arquivo legível; o relay dá poder de aprovação a toda a allowlist; preview instável; Bun ausente. **[P]** Em Windows o `ps -p` usado na limpeza de `bot.pid` pode não existir; o código está dentro de `try`, então provavelmente só pula.
4. **Remote Control** — **[F]** o transcrito vai para os servidores da Anthropic enquanto conectado. Para código aberto do projeto isso já ocorre em qualquer sessão do Claude Code; para dado privado do operador, não abrir sessão com Obsidian/Notion.
5. **Conteúdo externo** (todos): regra já decidida — conteúdo externo nunca alimenta sessão com escrita. Em Wire/processo, a ponte deve recusar `/remoto` se a última leitura do Chargar foi privada ou externa na mesma conversa (mesma trava de `delegar`).

## Princípios decididos × cada caminho
| Princípio | Wire | Processo | Channels |
|---|---|---|---|
| Só o dono | Chargar já filtra; token não sai da ponte | idem | allowlist do plugin (ID numérico) |
| Pasta numa lista fechada | por terminal permitido (id/nome) + `workingDirectory` conferido em `GET settings` | `cwd` da lista | a pasta em que o `claude` foi aberto |
| Nunca `bypassPermissions` | recusar terminal "Livre" ou com `--dangerously-skip-permissions` | argv fixo da ponte | depende de quem abriu a sessão |
| `/encerrar` derruba | `POST .../kill` (ou `unload`) | descartar o `session-id` | matar o processo `claude` |
| Tokens e modelo visíveis | modelo vem das configurações do terminal; tokens por `claude_usage.py` (lê transcritos) | `usage` do JSON | só pelo transcrito |
| Externo não alimenta escrita | trava na ponte | trava na ponte | não há trava |

## Recomendação
1. **Wire pela ponte do PC como caminho principal**, em duas etapas: (1) **leitura** com pareamento `guest` (status dos terminais, última resposta, pendências de aprovação) — baixo risco, valida o protocolo; (2) **escrita** com pareamento `owner` e só para terminais da lista fechada, com `approve`/`reject` pelo Telegram (botões "Aprovar" e "Recusar", confirmação por frase fixa para qualquer coisa que escreva).
2. **Reserva**: Claude por processo (`--resume`) no mesmo `/remoto`, para o caso de o Wire se mostrar instável em beta ou o operador não querer ligá-lo. Compartilha o código de uso da F2.
3. **Não usar Channels agora** (preview, segundo front-door, Bun). Reavaliar quando sair do preview.
4. **Remote Control**: oferecer ao operador como atalho sem código (app Claude no celular), separado do Telegram.
5. Codex e `agy`: só entram quando as provas de isolamento do `docs/handoffs/HANDOFF-ponte-de-agentes.md` forem feitas; o Wire os cobre sem provar nada novo no argv, porque quem decide o comando é o terminal do Maestri.

## O que exige ação do operador
- Ligar o servidor Wire: **Maestri → Settings → Wire** (liga o switch, marcar "Private network only") e abrir a aba "Pairing" no momento do pareamento (o código vale 5 min). Quem pareia é a ponte; o operador passa o código à Regente, que o usa uma vez.
- Decidir o papel do pareamento: `guest` para a etapa 1, `owner` para a 2. Conferir em "Devices" o nome do dispositivo.
- Criar no Maestri os **terminais dedicados** do `/remoto` (nomes fixos, pasta da lista, preset **não** "Livre") e dizer à Regente quais são.
- Opcional: informar se há iPhone/iPad (Maestri Remote nativo) e se quer o Remote Control do Claude como atalho.
- Para Channels (se ainda assim quiser): instalar Bun, criar bot novo com o BotFather e fornecer o token por arquivo.
- Reinício da ponte do PC é de administrador (um clique), como nas outras frentes.

## Estimativa de tokens por uso (medida em 04/11/2026 quando indicado)
- **[F] Claude por processo, uma resposta curta ("responda apenas: ok")**, `claude -p`, Sonnet 5.5, effort low, com a configuração normal do usuário (CLAUDE.md global, plugins, hooks): turno 1 = 7.659 de cache criado + 13.894 de cache lido + 2 de entrada, 6 de saída (custo de lista US$ 0,032); turno 2 com `--resume` = 3.919 + 17.651 + 4, 6 de saída (US$ 0,050). **Cerca de 21 mil tokens de contexto por turno só de base**, antes do pedido. Com `--restricted --tools ""` o base cai para cerca de 2,4 mil (medido na F4).
- **[F] Valor já medido pelo projeto** em sessão longa: ~167 mil tokens relidos por turno (`AGENTS.md`).
- **Wire**: o Chargar não gasta token de modelo para repassar o texto; o custo é o do agente que já roda no Maestri. **[P]** Cada `/remoto` = 1 turno do agente (21 mil a 170 mil tokens de contexto, quase todo de cache), dependendo do tamanho da sessão do terminal.
- Devolver a resposta ao Telegram: 0 token (texto do `chat`), sem Gemma.

## Fontes
- https://code.claude.com/docs/en/channels · https://code.claude.com/docs/en/channels-reference · https://code.claude.com/docs/en/remote-control (04/11/2026)
- https://themaestri.app/en/docs/wire · https://www.themaestri.app/en/changelog (04/11/2026)
- `~/.claude/plugins/cache/claude-plugins-official/telegram/0.0.7/{README.md,ACCESS.md,server.ts}`
- Comandos: `claude --help`, `claude remote-control --help`, `codex exec --help`, `codex exec resume --help`, `agy --help`, `agy remote-control --help`, `maestri --help`, `maestri list` sem as variáveis `MAESTRI_*`, `netstat -ano`, `bun --version`.

## Ficou de fora
- Não liguei o Wire, não pareei, não instalei Bun nem o bot do Channels: nenhuma rota do Wire foi exercida (todas as afirmações vêm da documentação; **[P]** podem divergir da build 0.30.0).
- Não testei `codex exec resume` com `-c sandbox_mode`, nem o `agy`, nem a saída de `claude remote-control` em modo não interativo.
- Não verifiquei se o Wire aceita `workingDirectory` na criação do terminal (a tabela de criação não lista o campo; `PUT settings` lista).
