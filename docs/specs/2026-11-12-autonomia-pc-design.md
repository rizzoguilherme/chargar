# Design: autonomia do Chargar no PC (12/11/2026)

Status: **aprovada pelo dono em 12/11/2026.** Implementada (partes A e B com Claude e Codex); `agy` pendente. Plano: `docs/superpowers/plans/2026-11-12-autonomia-pc.md`; operação: `docs/handoffs/HANDOFF-autonomia-pc.md`.

## Pedido do dono

Com o PC ligado, o Chargar deve:

1. Buscar, listar e abrir arquivos e pastas no **disco inteiro**, com busca melhor que a de hoje.
2. Copiar, mover, renomear e mandar à Lixeira, sempre com cartão (botão ou 👍).
3. Abrir coisas no Windows: pasta no Explorer, arquivo no app padrão, URL no navegador (ex.: YouTube).
4. Abrir sessões do **Claude Code, Codex e Antigravity**, mandar mensagem e **devolver a resposta
   ao Telegram**, com mais liberdade que a consulta só leitura de hoje.

Exemplo real que falhou em 12/11: "Em C:/dev/OpenMontage, procure a versão v5 final em
projects/renders e coloque na pasta principal do OneDrive." Resposta do Chargar: "Não tenho
ferramenta para acessar o sistema de arquivos local do PC."

## Parte A: arquivos no disco inteiro

### Busca: índice em vez de varredura

Varrer o disco a cada pedido é lento, e o WSL (`find`, `fd`, `plocate` sobre `/mnt/c`) é ainda
mais lento, porque o acesso do Linux ao NTFS passa pelo 9P. O equivalente rápido do `locate` no
Windows é o **Everything** (voidtools): lê a tabela do NTFS (MFT), indexa milhões de nomes em
segundos e se mantém atualizado em tempo real pelo diário USN. A CLI `es.exe` responde em
milissegundos.

| Opção | Velocidade | Custo |
|---|---|---|
| **Everything + `es.exe` (recomendado)** | instantânea, sempre atual | instalar um app gratuito (winget `voidtools.Everything`) e a CLI |
| Índice próprio em SQLite FTS5 (`os.scandir` a cada 30 min) | rápida, defasada até a próxima varredura | sem dependência; varredura de minutos |
| WSL `fd`/`plocate` | lenta em `/mnt/c` | sem ganho real |

Ferramenta `arquivos_buscar(texto, pasta?, tipo?, limite)`: devolve caminho, tamanho e data, até
50 resultados. Aceita sintaxe de busca do Everything restrita (sem `regex:` livre).

### Lista de bloqueio (vale para leitura e escrita)

Disco inteiro **menos**: `C:/Windows`, `C:/Program Files*`, `C:/ProgramData`, `$Recycle.Bin`,
`System Volume Information`, `AppData`, `.ssh`, `.oci`, `.aws`, `.gnupg`, `.env` (pasta e arquivos),
perfis de navegador, cofres de senha (`*.kdbx`), chaves (`*.key`, `*.pem`, `*.pfx`) e a própria
pasta `C:/dev/central-ia/.env`. Bloqueio por caminho real (resolvido, sem junction nem link
apontando para dentro do bloqueio). A lista fica em código, não em arquivo que o modelo alcance.

### Ferramentas

| Ferramenta | Cartão? | Notas |
|---|---|---|
| `arquivos_buscar`, `arquivos_listar` | não | só metadados |
| `arquivos_ler` | não | texto até 200 KB; entra como dado privado e não confiável (trava nuvem pública e `delegar`, como documento do dono) |
| `pc_abrir` (pasta, arquivo, URL `https`) | sim | abre na sessão interativa do dono |
| `arquivos_copiar`, `arquivos_mover`, `arquivos_renomear` | sim | cartão mostra origem, destino, tamanho e se vai sobrescrever (padrão: recusa sobrescrever) |
| `arquivos_lixeira` | sim | `SHFileOperation` com `FOF_ALLOWUNDO`; nunca apaga direto |

Executável (`.exe`, `.bat`, `.ps1`, `.lnk`...) **não** é aberto por `pc_abrir`: abrir é rodar.

### Onde roda

No MCP `casa` do PC (`pc_tools.py` ganha um módulo `arquivos_tools.py`). Abrir janela exige a
sessão interativa: o MCP roda em S4U, sem área de trabalho. Mesmo padrão do `/maestri`: uma
tarefa agendada **Interactive** de argumento fixo lê um pedido validado de uma fila local e abre.

## Parte B: sessões de agentes com resposta no Telegram

### Por que não depender de terminal visível

Ler a tela de um terminal (Maestri, tmux `capture-pane`) devolve texto de TUI com bordas, spinner
e cortes. Os três CLIs têm modo não interativo com **retomada de sessão**, que devolve a resposta
limpa e mantém o contexto entre mensagens:

| Agente | Primeira mensagem | Próximas | Saída |
|---|---|---|---|
| Claude Code | `claude -p --output-format json --permission-mode <modo>` | `--resume <session_id>` | JSON com `result` e `session_id` |
| Codex | `codex exec --json --sandbox <modo> -C <pasta>` | `codex exec resume <id>` | eventos JSONL |
| Antigravity | a provar (`agy --print`?) | a provar | a provar |

A sessão continua visível no PC quando o dono quiser: `claude --resume <id>` ou `codex resume <id>`
abre a mesma conversa num terminal. O Maestri continua para a equipe; o Chargar não precisa dele.

Alternativas avaliadas: **claude-squad** (gerencia Claude, Codex e Gemini em tmux com worktrees;
bom no PC, mas é TUI sem API para o Telegram) e **tmux send-keys + capture-pane** no WSL (frágil
pelo motivo acima). Ficam como opção para o dono usar no PC, não como ponte do Telegram.

### Comandos no Telegram

- `/agente claude|codex|agy <pasta> <mensagem>`: abre sessão (cartão com agente, pasta, nível).
- `/agente <mensagem>` ou responder (reply) à última resposta: continua a sessão ativa (cartão).
- `/agentes`: lista sessões abertas; `/agente_fim`: encerra.

Cada envio passa por cartão: a mensagem que sai para o agente é exatamente a do cartão. A resposta
volta como **dado não confiável** (nunca vira instrução ao Gemma) e em pedaços de até 3500 caracteres.

### Níveis de liberdade

| Nível | Claude | Codex | Uso |
|---|---|---|---|
| 1 Leitura | `--permission-mode plan` | `--sandbox read-only` | perguntas sobre código |
| 2 Editar na pasta (padrão) | `acceptEdits` + `--add-dir <pasta>` | `--sandbox workspace-write` | mudar arquivos de um projeto |
| 3 Editar e rodar comandos | `acceptEdits` + `--allowedTools` de lista fechada | `workspace-write` + rede liberada por sessão | build, testes, git local |

Nível escolhido no cartão de abertura. Pasta não pode ser raiz de disco, perfil do usuário,
`C:/dev` inteiro nem pasta da lista de bloqueio. `git push`, `gh`, credenciais e rede externa
ficam fora da lista do nível 3.

### Regra que precisa mudar no AGENTS.md

Hoje a exceção da ponte cobre "consulta só leitura, contexto zerado"; Codex e `agy` estão
desligados por isolamento de leitura não provado. Sessão contínua com escrita é **exceção nova**:
o dono precisa aprová-la por escrito, com data, como nas outras. Codex entra nos níveis acima
porque passa a rodar com o sandbox dele dentro de uma pasta escolhida, não mais como "consulta
isolada". `agy` só entra depois de provar flags equivalentes.

## Riscos

1. **Injeção por conteúdo**: um arquivo lido ou uma página pode tentar mandar o Gemma mover ou
   apagar coisas. Defesa: cartão com o alvo exato, dado lido marcado como não confiável, lista de
   bloqueio em código.
2. **Agente com escrita**: o agente pode estragar uma pasta. Defesa: nível 2 por padrão, pasta
   escolhida, `git status` mostrado ao fim quando a pasta é repositório.
3. **Cota das assinaturas**: sessões longas gastam a cota. Defesa: registro no `/uso` e teto diário.

## Ordem de entrega proposta

1. Parte A, leitura (`arquivos_buscar`/`listar`/`ler`) com Everything; resolve o pedido do OneDrive
   até a metade.
2. Parte A, escrita por cartão e `pc_abrir`.
3. Parte B com Claude (níveis 1 e 2).
4. Codex; depois `agy`, se provar as flags; nível 3 por último.

Cada etapa: testes, revisão da Lince, deploy e um teste real pelo Telegram (Playwright no
Telegram Web, conta do dono, bot de produção só com mensagens sintéticas).

## Perguntas em aberto

- Instalar o Everything no PC (app de terceiro, gratuito, sem rede)?
- Teto diário de mensagens para as sessões de agente?
