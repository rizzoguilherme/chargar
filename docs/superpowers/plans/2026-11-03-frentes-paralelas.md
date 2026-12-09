# Frentes paralelas do Chargar (coordenação da Regente)

Decisões do operador em 03/11/2026 (nesta sessão):
- Deploy na e5 pela Regente, com a regra `allow` já em `.claude/settings.json`; sem chamar o operador.
- Bots: nenhum agente lê o token nem manda mensagem real, **exceto** o agente barato "Navegante"
  (Haiku Livre), que usa o Telegram Web num portal do Maestri para os testes ao vivo, com a lista
  fechada da seção "Navegante". Registro de comandos no BotFather é pelo Navegante, no navegador.
- Ponte: headless, tarefa avulsa, só leitura (exceção de 03/11 do `AGENTS.md`, estendida a
  Claude Code, Codex e Antigravity, todos CLIs oficiais). Sem conversa contínua, sem escrever em arquivo.
- Astra adiadas que entram: voz de volta, receber reações, navegador (leitura, sem login).

## Regras para todos os agentes
1. Leia `AGENTS.md` e este arquivo. Trabalhe só na sua worktree e branch; **nunca** no `main`, nunca push,
   nunca deploy, nunca `git add .`.
2. TDD: teste que falha, implementação mínima, teste passa. `python -m pytest <arquivos> -q`,
   `ruff check`, `ruff format --check` nos arquivos que você tocou. Arquivos em CRLF: edite por bytes
   ou confira com `python -c "import ast; ..."`; `chr(92)` para barra invertida em comandos.
3. Nunca imprima nem grave segredo; IPs só como `<IP-PC>`, `<IP-E5>`, `<IP-E2>`.
4. Commits pequenos na branch. Ao terminar: escreva `.tarefa/resultado.md` na worktree (o que mudou,
   testes, riscos) e avise o **revisor** direto: `maestri ask "<Revisor>" "Revise a branch <b> em <caminho>; resultado em .tarefa/resultado.md"`.
5. O revisor lê o diff, roda os testes, **corrige P1/P2 ele mesmo na worktree** (commit separado
   `review: ...`) e só depois avisa a Regente: `maestri ask "Regente" "<frente>: aprovada, branch <b>, resumo em 3 linhas"`.
6. Só chame a Regente quando terminar ou travar de verdade. Dúvida de código se resolve entre vocês.
7. `maestri ask` não aprova prompt de terminal de ninguém; não use `--raw` para isso.

## Equipe e pareamento (autor ≠ revisor)
| Frente | Autor | Revisor |
|---|---|---|
| A — Indicador de trabalho | Forja (Codex Sol Livre) | Escriba (Sonnet Livre) |
| B — Ponte de agentes | Escriba (Sonnet Livre) | Lince (Codex Sol Livre) |
| C — Astra (reações, voz, navegador) | Forja, depois da A | Escriba / Lince (segurança) |
| Testes ao vivo | Navegante (Haiku Livre) | Regente confere o log da e5 |

A e B rodam ao mesmo tempo (arquivos diferentes: A em `telegram.py`/`telegram_runtime.py`, B em
`bridge_*.py`, `agent_bridge.py`, `code_mode.py`). C espera a A, porque mexe em `telegram.py`.
Integração: a Regente funde branch por branch no `main` local, roda a suíte (13 falhas conhecidas
do Windows, listadas em `INDICE.md`) e faz o deploy.

## Frente 0 — validar `params` do Zapier antes de gastar task (Regente, já no `main`)
O Gemma erra o primeiro `execute_zapier_*` e acerta o segundo: cada erro custa task. Antes de chamar,
comparar as chaves de `params` com o que o `inspect` listou para a ação (chave desconhecida ou
obrigatória faltando → devolver ao modelo as chaves válidas, sem chamar o Zapier).

## Frente A — Indicador de trabalho uniforme
Hoje: reação 👀 ao receber (`telegram.py:set_reaction`) e a mensagem "Pensando..." depois de um tempo.
Alvo, igual em texto, foto e áudio:
- Ao receber: reação 👀 e `sendChatAction` (`typing`; `record_voice` não, é só para o que o bot grava),
  repetida a cada ~4 s enquanto trabalha (a ação expira em 5 s), sem bloquear o chat nem vazar thread.
- Passou de N s sem resposta (N = o mesmo tempo da mensagem "Pensando..."): reação 🤔.
- Resposta enviada: reação 👍. Falha: 👎. `setMessageReaction` substitui a anterior.
- Falha de reação ou de chat action nunca derruba a conversa: log de aviso e segue.
- Fora de escopo: GIF.
Testes em `tests/test_telegram_runtime.py` (e `tests/test_telegram.py`) com cliente falso e relógio falso.

## Frente B — Chargar chama Claude, Codex ou Antigravity
Ponte do PC (`agent_bridge.py`, porta 8082, hoje só `imagem` por Codex). Acrescentar a tarefa
`consulta` com `agente` em {`claude`, `codex`, `agy`}:
- Execução só leitura, cwd num diretório temporário vazio (nunca o repositório), env limpo (`_clean_env`),
  timeout, saída limitada, sem chave de API (login da assinatura feito pelo próprio CLI). O agente
  descobre as flags nas versões instaladas (`claude -p`, `codex exec`, `agy`); registrar no
  `.tarefa/resultado.md` o comando exato de cada um e o que ficou travado em só leitura.
- Chargar: a ferramenta `delegar` ganha `agente`; comandos diretos `/claude`, `/codex`, `/agy` (sem
  passar pelo modelo, só o dono). A guarda de privacidade existente vale: `delegar` fica bloqueada
  depois de ler dado privado na mesma mensagem; tarefa `interna` nunca vai.
- Contexto zerado a cada pedido. Resposta longa é dividida por `split_plain_message`.
- Atualizar `AGENTS.md` (exceção de 03/11) e `HANDOFF-ponte-de-agentes.md`.
Atenção: o código da ponte roda no PC e exige reiniciar a tarefa "Central IA - Ponte do PC" (elevada);
isso é passo do operador depois do deploy: a Regente apenas avisa no final.

## Frente C — Astra adiadas (depois da A)
- **Receber reações:** `allowed_updates` ganha `message_reaction`; a reação do dono a uma resposta do
  bot é registrada no log e confirmada em silêncio; **nunca** vale como `CONFIRMO ESCRITA`.
- **Voz de volta:** TTS local no PC (servidor como o `asr_server.py`, com token em arquivo), áudio
  `ogg/opus` via `sendVoice`, só quando o dono mandou áudio ou pediu "responda em áudio". O agente
  descobre o motor disponível no PC (SAPI pt-BR, Piper, ffmpeg) e registra a escolha.
- **Navegador:** ferramenta de leitura no PC com Playwright: contexto novo sem cookies, sem login,
  sem formulário, só páginas de uma lista em `.env/navegador-dominios.txt` (começa vazia + docs
  públicas de programação), texto extraído e cortado, tratado como conteúdo não confiável e como
  fonte pública de nuvem (bloqueada depois de ler dado privado).

## Navegante (Haiku Livre) — testes ao vivo
Abre o Telegram Web num portal do Maestri (o operador faz o login por QR uma vez, se pedir) e
conversa com o @SeuBot. **Só pode enviar:** `/contexto`, `/ferramentas`, `/zerar`, `/modelo`, pedidos
de leitura curtos ("que horas são no PC?", "use o exa para ...") e, na frente B, `/claude`, `/codex`,
`/agy` com perguntas públicas. **Nunca envia:** `CONFIRMO`, `CONFIRMO ESCRITA`, `/desligar`, `/ligar`,
`/maestri`, pedido de gravação, e-mail, GRU, nada com dado pessoal. Cada teste registra hora, texto
enviado e resposta numa nota; a Regente cruza com o log da e5. Também usa o portal para registrar
os comandos no BotFather (`/setcommands`) com a lista que a Regente passar.

## Como verificar cada frente
`python -m pytest tests -q --ignore=bench-local` (esperado: só as 13 falhas conhecidas),
`ruff check .`, `ruff format --check` nos arquivos tocados, e o roteiro ao vivo do Navegante.
