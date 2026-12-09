# Ponte de agentes (Claude e Codex no circuito do Chargar) — spec

Decisões do operador em 03/11/2026: sem API paga; usar as assinaturas pelos CLIs oficiais no PC (exceção em `AGENTS.md`);
imagens geradas e enviadas ao Telegram, ao Notion, ao Obsidian e (depois) ao Zapier; MCPs pesquisados pelo Claude; página pai do
Notion padrão; perfil do operador por entrevista; testes de ponta a ponta pelo Chrome no Telegram Web com o bot de teste.

## Arquitetura

```
Telegram → Chargar (e5, Gemma) ──ferramenta local `delegar`──▶ Ponte (PC, Tailscale, porta 8082, token em arquivo)
                                                                 ├─ kind=pesquisa/geral → `claude -p` (Sonnet 5.5, pasta temporária vazia,
                                                                 │      só ferramentas MCP liberadas: tavily, exa, firecrawl, context7, sequential-thinking)
                                                                 └─ kind=imagem → `codex exec` (ferramenta image_gen), salva PNG em var/ponte/saida/<id>/
Resposta da ponte: {"text": "...", "files": [{"name","path","b64"}]}  (path no PC; b64 só até 5 MiB)
Chargar: Telegram `sendPhoto`; Notion (página com imagem) e Obsidian (anexo) pelo MCP do PC, SEMPRE pelo CONFIRMO ESCRITA.
```

Os conectores externos ficam só no Claude do PC (um cliente, não seis); o Chargar ganha uma ferramenta, `delegar`.

## Contrato (arquivo `central_ia/bridge_types.py`, já na `main`)

- `TaskRequest(kind: "pesquisa" | "geral" | "imagem", prompt: str, timeout_s: float)`
- `TaskResult(text: str, files: tuple[BridgeFile, ...])`; `BridgeFile(name: str, path: str, size: int)`
- `Runner = Callable[[TaskRequest, Path], TaskResult]` (o `Path` é a pasta de saída da tarefa, já criada)
- `BridgeError(RuntimeError)`: falha sanitizada, mensagem fixa, sem prompt nem saída do CLI.

## Requisitos

1. **Ponte** (`central_ia/agent_bridge.py`): HTTP `POST /v1/tasks`, JSON, token Bearer em arquivo (`BRIDGE_TOKEN_FILE`),
   comparação em tempo constante, antes de ler o corpo. Corpo até 64 KiB; `prompt` até 8000 caracteres; `kind` validado.
   Admissão como o ASR: no máximo `MAX_PENDING = 3` pendentes (4ª recebe 503 `{"error":"ocupado"}` sem ler o corpo), uma
   execução por vez, espera máxima de 120 s. Resposta com no máximo 2 arquivos e 5 MiB por arquivo em `b64`. Log só com
   `kind`, duração e resultado (`ok`/`erro`/`recusada`). Nunca prompt, saída do CLI ou caminho completo no log.
2. **Executores** (`central_ia/bridge_runners.py`): `run_claude(request, out_dir)` e `run_codex_image(request, out_dir)`.
   `subprocess.run` com lista de argumentos, `shell=False`, `cwd` em pasta temporária vazia, `timeout`, ambiente reduzido.
   Claude: `claude -p <prompt> --model claude-sonnet-5-5 --output-format json` com Bash, Edit, Write e leitura de arquivos
   NEGADOS e só `mcp__*` dos conectores permitidos liberados. Codex: `codex exec` com instrução fixa "gere a imagem com
   image_gen e salve em <out_dir>". O prompt do usuário vai delimitado como dado. Exit code diferente de zero, timeout ou
   saída inválida levantam `BridgeError`. Arquivos aceitos: só `.png`/`.jpg`/`.jpeg`/`.webp` dentro de `out_dir`.
3. **Cliente e ferramenta local** (`central_ia/bridge_client.py`, `central_ia/agent_tools.py`): ferramenta local `delegar(tipo, pedido)`
   no padrão de `pc_wake.py` (`local_tools`). Env: `BRIDGE_URL`, `BRIDGE_TOKEN_FILE` (na e5). Se a ponte não responde, devolve
   texto pedindo `/ligar`. Imagens da resposta vão ao dono por `TelegramClient.send_photo(chat_id, name, data) -> int`
   (novo, multipart, limite 5 MiB). Regra de privacidade em `code_mode.py`: no mesmo `execute_code`, depois de qualquer
   chamada aos servidores `casa` ou `memoria`, `delegar` é recusada (`CallRefused`), para dado privado não ir a terceiros.
4. **Notion e Obsidian**: `notion_criar_pagina` aceita `pai` vazio e usa `NOTION_DEFAULT_PARENT_ID` (env do MCP do PC; valor
   lido de `.env/notion-pai.txt` (fora do git; placeholder `<ID-PAGINA-PAI>`)); aceita `imagem` (caminho dentro de `var/ponte/saida`) e a anexa à página
   pela API de upload de arquivos do Notion. `obsidian_criar` aceita `imagem` e a grava em `Anexos/` do cofre com link na nota.
   Os dois continuam atrás do `CONFIRMO ESCRITA` e a revisão mostra o nome do arquivo. Caminho fora de `var/ponte/saida` é recusado.
5. **Prompts** (`code_mode.py`): não perguntar página pai; usar `delegar` para busca na web, documentação, pesquisa e imagem; ler a
   nota de perfil `Perfil/Quem sou eu.md` (via `memoria_buscar`/`obsidian_ler`) no começo de conversas pessoais.
6. **Conectores no Claude do PC** (`scripts/configurar-mcp-claude.ps1`): `claude mcp add` para tavily, exa (chave de
   `~/.oci/keys/exa` por `--header`, sem ecoar), firecrawl, context7 e sequential-thinking. Idempotente, sem imprimir chave.
7. **Execução da ponte no PC**: `scripts/iniciar-ponte-pc.ps1` e unidade documentada para a tarefa agendada
   "Central IA - Ponte do PC" (o operador cria a tarefa). Sem PATH do venv, como o ASR.
8. **Perfil**: entrevista feita pelo orquestrador com o operador; resultado em `Perfil/Quem sou eu.md` no cofre. Dado pessoal fica
   só no cofre e no Gemma local.

## Fora deste ciclo ou depois

Zapier (aguarda URL do operador, sempre pelo `CONFIRMO ESCRITA`); voz de volta (Kokoro no PC, `tts_server.py`, `sendVoice`);
navegador pelo kind `navegar` (Playwright, perfil descartável, bloqueio de rede interna); receber reações (inviável na API).

## Restrições globais

`AGENTS.md` (type hints, docstrings, `logging`, sem `shell=True`, sem segredo e sem dado pessoal em log, testes). Sem push, sem
merge, sem ssh/scp pelos agentes. Teste nunca digita `CONFIRMO ESCRITA`, `CONFIRMO` nem `REINICIAR`: essas confirmações são do operador.
Teste real só com o bot de teste, nunca o token de produção.
