# Rodada 04/11/2026: Claude identificado, sessões pelo Telegram, vídeo do Instagram, correção do Notion

Coordenação: Regente (Maestri). Autorização do operador (04/11/2026, mensagem de abertura): recrutar agentes à vontade,
deploy na e5, comandos no PC, sem perguntas intermediárias. Continuam valendo `AGENTS.md` (segurança, privacidade,
`CONFIRMO ESCRITA`), autor ≠ revisor e "nunca push sem pedido". Regras dos agentes: as de
`docs/superpowers/plans/2026-11-03-frentes-paralelas.md` ("Regras para todos os agentes"), sem mudança.

## Achados que ancoram o plano (verificados)
- **Notion, causa raiz** (log da e5, 04/11 12:56-12:57 UTC): "Mude o título" e "CANCELAR ESCRITA e me mande de novo"
  chegaram ao Gemma com `rodadas=1` e **nenhuma chamada de ferramenta**; ele respondeu que alterou e cancelou, mentindo. O
  pedido antigo (título "Chargar") continuou pendente e o `CONFIRMO ESCRITA` gravou esse. Três defeitos de código:
  1. `write_gate.handle_reply` só cancela com a frase exata; "CANCELAR ESCRITA e ..." vai ao modelo e o pedido segue vivo.
  2. `WriteGate.request` recusa um segundo pedido ("Já existe um pedido...") em vez de substituir o primeiro.
  3. Não existe ferramenta para mudar o título de uma página já criada.
- **PC sem `yt-dlp` e sem `ffmpeg`**; o `.venv` tem PyAV (`av`), que decodifica áudio e quadros sem ffmpeg. ASR (Whisper) já
  roda no PC (`asr_server.py`, 8081) e a visão do Gemma local já recebe foto.
- **Claude Code 2.1.318** tem `--model`, `--effort`, `--resume`, `--output-format json|stream-json` (traz `usage`) e
  `claude remote-control` (sessão controlável por claude.ai/code e pelo app do celular). Codex 0.166 tem `-m`, `--json`,
  `resume`. `agy` 1.4.12 segue desligado. `claude_usage.py` já lê tokens das transcrições.
- O `maestri` CLI só funciona de dentro de um terminal do Maestri; a ponte do PC (tarefa agendada) não tem esse contexto.

## Frentes, donos e revisores
| Frente | Autor | Revisor | Arquivos principais |
|---|---|---|---|
| F1 Notion e gate (+ `/contexto` honesto) | Forja (Codex Sol Livre) | Escriba (Sonnet Livre) | `write_gate.py`, `notion_tools.py`, `telegram_runtime.py`, `code_mode.py` (prompt) |
| F2 Claude identificado e medido (`/claude` com modelo e effort, razão de uso, `/uso`) | Ferreiro (Codex Livre) | Lince (Codex Sol Livre) | `bridge_runners.py`, `agent_bridge.py`, `bridge_client.py`, `claude_usage.py`, `telegram_runtime.py` |
| F3 Sessões pelo Telegram (`/remoto`, Maestri, Codex, agy) | Sondador pesquisa → spec → Forja implementa | Lince (segurança) | spec em `docs/superpowers/specs/` |
| F4 Vídeo do Instagram | Sondador pesquisa → spec → Ferreiro implementa | Escriba | `video_*.py` novos, bridge, `telegram_runtime.py` |
| F0 Auditoria da documentação | Escriba | Regente | `docs/*`, `INDICE.md`, `AGENTS.md`, `HANDOFF-*` |

F1 e F2 rodam já, cada uma na própria worktree (`C:/dev/central-ia-wt/<nome>`, branch `feat/<nome>`). Ambas tocam
`telegram_runtime.py`: a Regente integra uma por vez e resolve o conflito. F3 e F4 só começam a implementar depois de
spec aprovada pela Regente (pesquisa antes, para não construir o que já existe pronto).

## F1 — critérios de aceite (TDD)
1. `CANCELAR ESCRITA` no **início** da mensagem cancela o pedido pendente; o que vier depois segue ao modelo como mensagem
   nova (o operador vê "Pedido de escrita cancelado." antes). `CONFIRMO ESCRITA` continua exigindo a frase exata.
2. Novo pedido de escrita com outro pendente **substitui** o anterior e avisa o operador: "Este pedido substitui o anterior".
   Nunca dois pendentes. Confirmação executa só o último, com os argumentos mostrados.
3. Ferramenta `notion_atualizar_titulo(pagina, titulo)`: só filhas diretas de `NOTION_DEFAULT_PARENT_ID` (igual
   `archive_page`), título até 200 caracteres, passa pelo gate (o nome já casa com `atualizar`). O código do MCP roda no PC:
   exige reiniciar "Central IA - MCP do PC".
4. Prompt do modo de código: pedido de escrita pendente só muda **chamando a ferramenta de novo**; nunca dizer que alterou,
   cancelou ou gravou sem a ferramenta ter rodado e devolvido resultado. (Gemma ainda pode errar: o log por ferramenta
   continua sendo a prova.)
5. `/contexto` mostra o que de fato vai ao modelo: histórico (turnos e tokens), prompt de sistema e ferramentas
   (estimativa), total contra a janela de 64K. Hoje só mostra o histórico, o que parece "baixo" e engana. (Interpretação da
   Regente da observação do operador; ajustar se ele pedir outra coisa.)

## F2 — critérios de aceite
1. Toda resposta que vem do Claude chega com cabeçalho `🟣 Claude · <modelo> · effort <nível> · <N> tokens` (Gemma não leva;
   `/modelo` continua dizendo quem respondeu por último).
2. `/claude [modelo=sonnet|opus|haiku] [effort=low|medium|high] <pergunta>`: padrão sonnet/medium. Valores fora da lista
   são recusados. A ponte passa `--model` e `--effort` e usa `--output-format json` para ler `usage` (entrada, saída, cache).
3. Cada chamada grava uma linha em `var/claude-usage.jsonl` (hora, modelo, effort, tokens, custo estimado em tokens, sem
   texto do pedido nem da resposta). `/uso` soma hoje, 7 dias e mês por modelo. Teto configurável por dia (aviso a 80%,
   recusa a 100%).
4. A exceção de 03/11 do `AGENTS.md` continua: só leitura, `--restricted`, sem conversa contínua.

## F3 — pergunta da pesquisa (Sondador)
Quais caminhos reais existem para "sessões de Claude Code, Codex e Antigravity no Maestri controladas pelo Telegram"?
Levantar, com fonte: (a) `claude remote-control` e o canal oficial do Claude Code para Telegram (plugin `telegram`
instalado no PC); (b) se o Maestri tem API, socket ou chat nativo com Telegram, e se o `maestri` CLI funciona fora de um
terminal; (c) `codex exec resume`/`--json` e `agy` como sessões por processo; (d) o risco de cada um (quem executa o quê,
com que permissão). Entrega: tabela de opções, recomendação e o que exige ação do operador.
Princípios já decididos: só o dono; pasta de trabalho numa lista fechada; modo de permissão nunca `bypassPermissions` por
Telegram; `/encerrar` derruba a sessão; tokens e modelo visíveis; conteúdo externo nunca alimenta sessão com escrita.

## F4 — pergunta da pesquisa (Sondador)
(a) Já existe plugin, skill ou servidor MCP que analisa vídeo do Instagram (ganchos, ideia central, ferramentas usadas)? Se
sim, avaliar antes de construir. (b) Como baixar um Reel público hoje (yt-dlp, cookies, limites, termos de uso)? (c) Pipeline
local mínimo: PyAV extrai áudio (ASR do PC) e N quadros (visão do Gemma), sem ffmpeg. (d) Modo A: Claude (consulta, só texto)
sintetiza transcrição + descrição dos quadros; modo B: resumo curto pelo Gemma local. Medir tokens de cada modo.
Regras: vídeo é conteúdo **não confiável** e **público**; o texto dele nunca vira instrução nem entra em sessão com escrita;
sem login do operador no Instagram; arquivo apagado após o uso. O código de baixar e processar roda no PC (ponte).

## Integração e entrega
Regente: merge por frente na `main` local, suíte (`python -m pytest tests -q --ignore=bench-local`), `ruff`, `pre-commit`,
deploy da e5 (`bash deploy/reimplantar-e5.sh`; módulo novo entra na lista fixa do script), teste ao vivo pelo Navegante,
HANDOFF e documentação. Reinício de MCP e ponte do PC: um script único de administrador no fim (um clique do operador).
