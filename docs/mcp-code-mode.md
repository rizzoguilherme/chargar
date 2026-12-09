# Modo de código MCP: `search_tools` e `execute_code`

> **Branch:** `feat/mcp-code-mode` (a partir da `main`)
> **Status:** implementado e testado sem rede externa; ainda não ligado na VM Oracle.
> **Inspiração:** o "Code Mode" da Cloudflare: em vez de dezenas de ferramentas no contexto do
> modelo, duas ferramentas universais. O modelo escreve um script e o servidor executa.

## Por que duas ferramentas

Cada definição de ferramenta custa tokens em todo turno. Com servidores MCP com dezenas de
ferramentas, o contexto do modelo local (64K) é consumido antes da conversa começar. Aqui o modelo
vê só duas definições. Ele descobre os módulos com `search_tools` e o resto acontece no script.

| Ferramenta | Entrada | Devolve ao modelo |
|---|---|---|
| `search_tools` | `query`: termo livre | Texto curto: módulos que casam, descrição e assinatura das ferramentas |
| `execute_code` | `script`: código Python de até 8000 caracteres | Só o valor final de `result` (e a saída de `print`, se houver) |

## 1. Como a central passou a incluir as duas ferramentas

Mudanças em `central_ia/`:

- `code_mode.py` (novo): catálogo dos servidores, `search_tools`, `execute_code` e a
  definição das duas ferramentas no formato `tools` do OpenAI.
- `mcp_client.py` (novo): cliente JSON-RPC sobre HTTP, só biblioteca padrão.
- `agent_chat.py`: `ChatClient.complete_message` aceita `tools` e devolve a mensagem inteira.
  `Conversation` ganhou um laço de até 8 rodadas de ferramenta por resposta. Sem `tools`, o
  caminho é o mesmo de antes; os testes antigos continuam valendo.
- `telegram_runtime.py`: `_build_conversation` liga o modo de código só se `MCP_SERVERS_FILE`
  estiver definido. Sem a variável, o comportamento é idêntico ao da `main`.

Configuração na VM (no `.env` do gateway, fora do git):

```
MCP_SERVERS_FILE=/etc/central-ia/mcp-servers.json
```

```json
[
  {
    "name": "casa",
    "url": "http://<IP-PC>:8700/mcp",
    "description": "Comandos do PC de casa (hora, arquivos liberados)",
    "token_file": "/etc/central-ia/mcp-casa.token"
  }
]
```

O token fica em arquivo separado (mínimo de 32 caracteres, permissão 600), nunca no JSON. O
nome aceita `a-z`, dígitos, `_` e `-`. A URL não pode ter usuário, senha, query ou fragmento.
Entrada inválida faz o serviço recusar o início, com mensagem sem conteúdo de arquivo.

Fluxo de uma pergunta:

```
Telegram ─► Conversation.reply
              │  messages + tools=[search_tools, execute_code]
              ▼
           OmniRoute (combo) ── tool_call: execute_code(script)
              │
              ▼
           CodeModeTools.run ─► run_script
                                   │ processo filho: python -I -S, ambiente vazio
                                   │ stdin/stdout = canal RPC
                                   ▼
                              mcp.call("casa", "agora") ──► ServerCatalog (allowlist)
                                                              │ HTTP + Bearer
                                                              ▼
                                                  servidor MCP do PC de casa
              ◄── texto final curto ("2026-10-30T14:02-03:00")
```

## 2. Como `execute_code` roda o script de forma isolada

Está em `central_ia/code_mode.py`. Quatro camadas:

1. **Processo filho, não `exec` no processo da central.** `sys.executable -I -S -c <runner>`:
   `-I` ignora variáveis `PYTHON*` e o site do usuário; `-S` não carrega site-packages. O ambiente
   do filho é só `PATH` e `PYTHONIOENCODING`. Nenhuma chave da central chega a ele.
2. **Limites do kernel, ajustados no próprio filho:** memória virtual de 256 MB, CPU de
   `timeout + 1` segundos, 32 descritores e 1 MB de escrita em arquivo. Os limites são fixados
   nos valores soft e hard, então o script não consegue relaxá-los.
3. **Canal RPC único.** O trabalho do filho não precisa de rede: o canal é o stdin/stdout,
   lido por este processo. Nada no processo bloqueia sockets; isso fica para o contêiner (ver o
   limite abaixo). Cada `mcp.call(servidor, ferramenta, argumentos)`
   vira uma mensagem JSON. O processo pai só executa chamadas que:
   - têm servidor que está em `MCP_SERVERS_FILE`;
   - têm ferramenta que o servidor **anunciou** em `tools/list` (allowlist vinda do próprio servidor);
   - têm nome que casa com `[A-Za-z0-9_.-]{1,64}` e argumentos até 16 KB;
   - não passam de 20 chamadas por script.
4. **Prazo e descarte.** Um script tem 30 segundos. Na expiração, o filho é morto, o diretório
   temporário é apagado e o modelo recebe `Erro: o script excedeu o tempo limite.`. O `print` vai
   para um buffer, não para o canal. O modelo recebe o valor de `result` (até 2000 caracteres) e
   nunca o script, nem os resultados intermediários. Esses resultados também não entram no
   histórico da conversa.

Exemplo de script que o modelo pode escrever:

```python
hora = mcp.call("casa", "agora")
result = f"Sucesso: {hora}"
```

Resposta ao modelo: `Sucesso: 2026-10-30T14:02-03:00`.

**Limite honesto.** Essas camadas são de processo. Um script malicioso ainda pode ler arquivos
que o usuário do serviço consegue ler. Para o script ser tratado como não confiável, a execução
deve acontecer dentro de um contêiner. Antes de ligar em produção, rode o filho com
`--network none`, sistema de arquivos só-leitura e um diretório temporário gravável. Isso
substitui a rede do filho no nível do sistema, e o canal RPC continua funcionando pelo stdin.

### Contêiner (opcional)

Com `MCP_SANDBOX=docker` (imagem em `MCP_SANDBOX_IMAGE`, padrão `python:3.12-slim`) o filho roda em
`docker run` com `--network none`, `--read-only`, `--cap-drop ALL`, `--pids-limit 32`, 256 MB,
1 CPU, usuário 65534 e nenhum volume do host (o script vai pelo stdin, não pelo `argv`). Verificado no WSL:
socket, escrita em `/` e `/tmp`, leitura de arquivo do host e `sleep` além do prazo falham ou são
cortados, e nenhum contêiner sobra. Custo: ~0,4 s a mais por execução. Funciona também no Windows.

## 3. Como o servidor MCP do PC de casa escuta e responde

O servidor de referência é `central_ia/mcp_http_server.py`, que pode rodar no PC:

```
PC de casa                                   VM e5 (GCP desde 21/11)
──────────                                   ──────────────────────────────
python -m central_ia.mcp_http_server         central_ia (Telegram + modo de código)
  MCP_HOST=<IP-PC> (Tailscale)  ◄──── POST http://<IP-PC>:8700/mcp
  MCP_PORT=8700                              Authorization: Bearer <token>
  MCP_TOKEN_FILE=...                         {"jsonrpc":"2.0","id":7,
                                              "method":"tools/call",
  ─► valida token (compare_digest)              "params":{"name":"agora","arguments":{}}}
  ─► despacha tools/list ou tools/call
  ◄─ {"jsonrpc":"2.0","id":7,"result":{"content":[{"type":"text","text":"..."}],"isError":false}}
```

- **Transporte:** JSON-RPC 2.0 em `POST /mcp`, uma requisição por chamada, sem sessão e sem SSE.
  Não há `GET` de stream: o modelo precisa só do resultado final, então o modo sem streaming basta.
- **Escuta:** `MCP_HOST` padrão é `127.0.0.1`. No PC, use o IP Tailscale, para que só a rede
  privada alcance a porta. Não use `0.0.0.0`.
- **Autenticação:** `Authorization: Bearer`, comparado com `hmac.compare_digest`. Sem token
  válido, resposta 401 sem corpo. O token tem no mínimo 32 caracteres.
- **Limites:** corpo de até 64 KB; notificações (sem `id`) recebem 202; método desconhecido,
  ferramenta desconhecida ou argumentos inválidos recebem erro JSON-RPC. Falha dentro de uma
  ferramenta vira `isError: true` com a mensagem genérica; o detalhe real fica no log do PC.
- **Ferramentas reais:** a lista `DEMO_TOOLS` tem só a ferramenta `agora`, para testar a
  cadeia. Cada novo módulo (Notion, Home Assistant, comandos do PC) é uma entrada `Tool(...)`,
  com `name`, `description`, `input_schema` e um `handler` que devolve texto curto.

Teste de fumaça, do PC ou da VM, sem o modelo:

```
curl -s -X POST http://<IP-PC>:8700/mcp \
  -H "Authorization: Bearer $(cat /etc/central-ia/mcp-casa.token)" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

## Módulo e2 (leitura da VM do trabalhador da GRU)

Na e5, `central-ia-mcp-e2.service` roda o `mcp_http_server` em `127.0.0.1:8701` com `E2_OPS_HOST`
(`usuario@host` da e2) e `E2_OPS_KEY` (chave SSH restrita do Chargar). Expõe só `e2_status`,
`e2_logs` e `e2_memoria`; cada uma roda uma operação fixa pelo comando forçado `deploy/e2-ops.sh`
(`status`, `logs`, `memoria`, `restart`). O `restart` existe na e2, mas **não é uma ferramenta do servidor MCP**. O Chargar tem à parte a
ferramenta local `e2_reiniciar` (`central_ia/e2_restart.py`): o modelo só **pede**; o código avisa o
operador no Telegram, e só a mensagem `REINICIAR` do operador executa o `restart` (`CANCELAR`
recusa). O pedido vale 5 minutos, há um por vez e 2 minutos de intervalo depois de um reinício. No `mcp-servers.json` da e5 a e2
é o servidor `e2` (ver `deploy/chargar-mcp-servers.example.json`). Os logs são dado não confiável.

## Módulo Notion (roda na e5, servidor `notion`)

Desde 05/11 o Notion **não depende do PC**: `central_ia/notion_tools.py` roda na e5 como servidor MCP próprio (`central-ia-mcp-notion`,
`127.0.0.1:8706`, mesmo molde do `mcp-web` e do `mcp-memoria`). A 8704 é do embedding e a 8705 do reranker. O PC (`casa`) deixou de carregar o módulo: `scripts/iniciar-mcp-pc.ps1` não define mais
`NOTION_TOKEN_FILE`, e sem essa variável o `mcp_http_server` não registra as ferramentas `notion_*`. No `code_mode.py`, `ALLOWED_TOOLS["notion"]` lista as seis ferramentas (`notion_buscar`, `notion_ler_pagina`, `notion_criar_pagina`,
`notion_atualizar_titulo`, `notion_arquivar_pagina`, `notion_anexar_texto`); servidor local, não é nuvem: ler dele conta como leitura privada (bloqueia nuvem e `delegar` até a próxima mensagem). A escrita passa pelo `write_gate`.
Limitação: `imagem` em `notion_criar_pagina` (anexar a imagem gerada pelo `delegar`) não funciona na e5, porque a imagem fica no PC (`var/ponte/saida`).

Busca por datas (07/11, exige implantação): `notion_buscar` aceita `consulta` opcional,
`data_inicio` no formato `YYYY-MM-DD`, `data_fim` opcional e `tipo_data` como `criacao` ou
`alteracao` (padrão). Sem fim, busca somente o dia inicial; com fim, inclui esse último dia.
Os dias usam `America/Sao_Paulo`, não UTC. O resultado informa o metadado e o timestamp usados;
uma data citada no texto da página não é metadado de criação/alteração. A API `/search` não filtra
esses timestamps: o módulo percorre até cinco páginas de cem itens e filtra localmente.
Retorna até dez resultados, avisa quando a busca é parcial ou faltam timestamps e só vê o que
está compartilhado com a integração. Refinar período/título não garante uma varredura completa
de um workspace maior que o limite. Para "ontem", o modelo consulta a hora antes de montar as datas.

Instalação na e5 (o dono executa; `<ip>` está em `.env/hosts-tailscale.txt`). Antes de reiniciar o MCP do PC:

Atalho no PC, na raiz do repo: `bash scripts/instalar-notion-e5.sh` (Git Bash).
Automatiza os passos 1–5 abaixo, pede token e ID do pai sem eco e sem argumentos SSH,
preserva a chave MCP e a entrada `notion` ao repetir, e faz backup antes de acrescentar
a entrada ao JSON. Mostra `is-active` e testa a listagem autenticada das seis ferramentas,
sem acessar páginas. Os passos 6–7 continuam manuais e são lembrados ao final.
Requisitos, repetição e limite de rollback: `scripts/README.md`.

1. `bash deploy/reimplantar-e5.sh` (copia o código; reinicia só o Chargar) e `scp` de `deploy/central-ia-mcp-notion.service` para `/tmp/` na e5.
2. Na e5, copie o token da integração (o mesmo que estava em `~/.oci/keys/notion_leitura.key` no PC) para `~/central-ia/.env/notion.key`, só o token, `chmod 600`. Crie `~/central-ia/.env/notion.env` com uma linha `NOTION_DEFAULT_PARENT_ID=<id de Notas do Chargar>` (o conteúdo de `.env/notion-pai.txt` do PC), `chmod 600`.
3. Crie o token do MCP: `head -c 32 /dev/urandom | base64 | tr -d '=+/' > ~/central-ia/.env/mcp_notion.key && chmod 600 ~/central-ia/.env/mcp_notion.key`.
4. `sudo cp /tmp/central-ia-mcp-notion.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now central-ia-mcp-notion && systemctl is-active central-ia-mcp-notion`.
5. No `~/central-ia/.env/mcp-servers.json` da e5 (faça backup), acrescente a entrada `notion` de `deploy/chargar-mcp-servers.example.json` (`http://127.0.0.1:8706/mcp`, `token_file` `mcp_notion.key`) e troque a descrição do `casa` (sem Notion). Reinicie: `sudo systemctl restart central-ia-chargar`.
6. No PC, reinicie a tarefa "Central IA - MCP do PC" (administrador) para o `casa` parar de servir `notion_*`. Se pular este passo, `casa` e `notion` anunciam as mesmas ferramentas e o modelo pode chamar a do PC.
7. Confira com `/ferramentas` (servidor `notion` com seis ferramentas, `casa` sem `notion_*`) e crie/renomeie/arquive uma página de teste aprovando no botão ou com 👍 no cartão.

Histórico (antes de 05/11, no PC): `NOTION_TOKEN_FILE` aponta para um arquivo com o token de uma integração interna do Notion
(notion.so/profile/integrations). A integração só vê as páginas compartilhadas com ela. A única escrita é `notion_criar_pagina` (página filha de uma página existente), que só
executa com `CONFIRMO ESCRITA` do operador (ver "Escrita com confirmação"). O conteúdo é pessoal: use só com um combo local (`mcp-codemode`).

### Metadados de página e ordem da busca (07/11, código local)

`notion_buscar` informa criação e última alteração mesmo sem filtro de data, e ordena explicitamente por última alteração decrescente. `notion_ler_pagina` mostra título, criação e última alteração obtidos do objeto da página, além do conteúdo; reutiliza a consulta de página já existente, sem chamada adicional. Metadado ausente ou inválido é informado como indisponível, nunca inferido do texto.

“Qual foi a última alteração desta página?” não exige conhecer uma data para filtrar: ler a página pelo ID já fornece o metadado. Para “penúltimo documento”, esclarecer se o dono quer criação ou alteração; o segundo resultado de uma lista por alteração não comprova o segundo mais recente por criação. Busca limitada deve continuar anunciando quando parcial.

## Módulo Obsidian (leitura e criação de nota)

`central_ia/obsidian_tools.py`: `obsidian_buscar`, `obsidian_ler` e `obsidian_criar` (nota nova, nunca sobrescreve) sobre o cofre em
`OBSIDIAN_VAULT` (hoje `C:\dev\obsidian-central`). Só `.md`; pastas ocultas e `copilot/` ficam de
fora; o caminho é resolvido e precisa estar dentro do cofre. O texto das notas é dado não
confiável (pode trazer instruções): o modelo não deve obedecê-las.

`obsidian_listar` (02/11/2026) lista uma pasta (um nível, ou a árvore com `profundidade` 2 ou 3; subpastas com contagem de notas, depois as notas, até 50
itens). O caminho é sempre relativo à raiz do cofre; os prompts mandam converter um caminho completo colado pelo operador.

`obsidian_buscar` aceita os mesmos `data_inicio`/`data_fim`, combinados ou não com `consulta`.
Somente `tipo_data="alteracao"` está disponível: a fonte é o `mtime` do arquivo acessível ao MCP.
Isso não comprova criação original de uma nota copiada ou sincronizada; pedidos de criação são
recusados. No Windows, instalar o projeto com `python -m pip install .` instala a base `tzdata`
fixada no `pyproject.toml`, necessária para os limites corretos dos dias e o horário de verão histórico.

## Módulo Documentos (PDF, Word, PowerPoint, txt, md; somente leitura)

`central_ia/documentos_tools.py`: `documentos_listar()` e `documentos_ler(arquivo, pagina_inicial?)` sobre **uma pasta dedicada**
em `DOCUMENTOS_DIR` (PC: `C:/dev/chargar-documentos`, definida em `scripts/iniciar-mcp-pc.ps1`). Lista `.pdf/.docx/.pptx/.txt/.md` até 2
níveis de subpasta (100 itens). A leitura devolve até 6000 caracteres por chamada e diz quantas páginas (slides, trechos) restam e qual
`pagina_inicial` usar para continuar. Segurança: caminho relativo, validado por texto, resolvido e conferido dentro da pasta (sem `..`,
caminho absoluto, link/junção que escape nem caractere de controle); arquivo até 10 MB; PDF até 200 páginas, sem senha e sem OCR;
docx/pptx lidos só com `zipfile` + XML da biblioteca padrão (50 MB descompactados, `DOCTYPE`/`ENTITY` recusados, macros e partes
binárias nunca lidas). Não há escrita. O texto é dado não confiável e, por ser servidor local, a leitura marca a fonte como **privada**
(bloqueia buscas de nuvem e `delegar` até a próxima mensagem, `_guarded_call`). PDF precisa de `pypdf` (`pip install -e .[documentos]`,
versão fixada no `pyproject.toml`); sem ele só o PDF falha. Mudou o código ou a variável: reiniciar "Central IA - MCP do PC" (o deploy da e5 não leva este módulo).

## Módulo Memória (busca por significado, `central_ia/memoria_tools.py`)

`memoria_buscar(consulta, n=5)` (n até 10) consulta o índice do `central_ia/rag.py` (SQLite: vetores + FTS5, busca
híbrida por RRF, trechos de 400 caracteres, reranker opcional; medição em `docs/benchmarks/busca-rag.md`). Roda na e5
(`central-ia-mcp-memoria`, `127.0.0.1:8703`) sobre uma **cópia só de leitura** do cofre: `scripts/sincronizar-cofre.ps1`
(tarefa agendada do Windows) a envia por `scp` de mão única, troca a pasta `~/vault-copia` só se a cópia deu certo e
atualiza `~/vault-copia/.sync-ok`. O timer `central-ia-rag-refresh` (10 min) roda `python -m central_ia.rag refresh`,
que só reindexa se algo mudou e recusa pasta ausente ou sem notas (não apaga o índice). Embedding `bge-m3` e reranker
em dois `llama-server` locais (8704 e 8705). Todo resultado traz a data da última sincronização; acima de 24 h avisa
"índice desatualizado". O texto dos trechos é dado não confiável. Variáveis: `MEMORIA_DB`, `MEMORIA_SYNC_MARKER`,
`RAG_EMBED_URL`, `RAG_RERANK_URL`. Instalação na e5 (binário, modelos, unidades) só com confirmação do operador.

## Módulo OpenAlex (busca acadêmica, `central_ia/openalex_tools.py`)

`openalex_buscar(consulta, ano_min?)` (até 5 obras: título, ano, até 3 autores, citações, doi/url e resumo de até 300 caracteres) e
`openalex_obra(id)` (id `W123...` ou DOI; metadados e resumo de até 1500 caracteres) usam a API REST do OpenAlex com a chave
enviada como `api_key`; o MCP oficial exige OAuth 2.1, que o cliente do Chargar não negocia. **Registro:** no mesmo servidor do
`web_ler` (unidade `central-ia-mcp-web` da e5, `127.0.0.1:8702`), ligado por `OPENALEX_KEY_FILE`; reaproveita o `mcp_http_server`, o token e a
entrada `web` do `mcp-servers.json`, e a e5 é quem tem rede aberta (o PC não precisa estar ligado). A consulta (teto de 200
caracteres) sai da casa do operador: as duas ferramentas estão em `PUBLIC_WEB_TOOLS` (`code_mode.py`), são recusadas depois de
qualquer leitura privada e não contam como leitura. O resultado é dado não confiável. A chave fica em arquivo
(`OPENALEX_KEY_FILE`, mínimo de 8 caracteres), nunca em log, erro nem `repr`; os erros só trazem o status HTTP.

## Escrita com confirmação (`central_ia/write_gate.py`)

Ferramentas cujo nome tem `criar`, `anexar`, `escrever`, `editar`, `atualizar`, `apagar` ou `excluir`
não vão ao servidor MCP: o `ServerCatalog` as entrega ao `WriteGate`, tanto na chamada direta quanto
no `mcp.call` do `execute_code`. O Chargar mostra ao operador o destino e o conteúdo exato; só o
botão Confirmar ou a reação 👍 do dono na mensagem exata do cartão pendente grava, com os argumentos
congelados mostrados. Recusar ou 👎 recusa; o cancelamento textual continua seguro. Texto digitado
nunca aprova escrita. Vale 5 minutos, um pedido por vez, conteúdo acima de 3000
caracteres é recusado em vez de cortado. Sem o portão, a escrita é recusada.

## Módulo Agenda (Google Agenda por iCal, somente leitura)

`central_ia/calendar_tools.py`: `agenda_proximos(dias)`. O endereço secreto iCal da agenda fica num
arquivo apontado por `CALENDAR_ICS_FILE` (quem tem o endereço lê a agenda). Limites: recorrência só
DAILY/WEEKLY(BYDAY)/MONTHLY/YEARLY; ocorrências alteradas (`RECURRENCE-ID`) são ignoradas; `TZID`
desconhecido no Windows (sem `tzdata`) é lido como horário local do PC.

## MCPs de nuvem (Tavily, Exa, Firecrawl, Context7, Zapier)

Servidores remotos usados pelo Chargar como o `casa`. Entram em `MCP_SERVERS_FILE` com `"cloud": true`
(guarda por mensagem do dono, ver abaixo) e `token_file` em `~/central-ia/.env/<nome>.key` na e5
(modo 600). **`deploy/reimplantar-e5.sh` não copia chaves**: crie cada arquivo à mão na e5. O modelo
de configuração é `deploy/chargar-mcp-servers.example.json`.

Campos opcionais da entrada: `header` (padrão `Authorization`), `scheme` (padrão `Bearer`; `""` envia só
o token) e `cloud` (booleano). O nome do cabeçalho aceita letras, dígitos e `-`; o `scheme`, letras e
dígitos. A URL é usada como escrita (a Tavily exige a barra final em `/mcp/`).

| Servidor | URL | Cabeçalho | Fonte da confirmação |
|---|---|---|---|
| tavily | `https://mcp.tavily.com/mcp/` | `Authorization: Bearer` | teste de viabilidade de 03/11/2026 |
| exa | `https://mcp.exa.ai/mcp` | `x-api-key` (sem scheme) | teste de viabilidade de 03/11/2026 |
| firecrawl | `https://mcp.firecrawl.dev/v2/mcp` | `Authorization: Bearer` | docs.firecrawl.dev/mcp-server (conexão por chave de API: "bearer token" no mesmo endpoint `/v2/mcp`) |
| context7 | `https://mcp.context7.com/mcp` | `Authorization: Bearer` | context7.com/docs/resources/all-clients e README do `upstash/context7` (conferidos em 03/11/2026) |
| zapier | `https://mcp.zapier.com/api/v1/connect` | `Authorization: Bearer` | adendo do plano da ponte |

Conferido só na documentação; nenhuma chave real foi usada nem lida. O cliente (`mcp_client.py`) faz
`initialize` + `notifications/initialized` uma vez por servidor, reenvia o `Mcp-Session-Id`, aceita
resposta JSON ou SSE e refaz o `initialize` uma vez se a sessão expirar.

Cotas grátis: Tavily 1500 créditos/mês, Firecrawl 1000 créditos, Exa US$ 10, Context7 1000 chamadas/mês,
Zapier 100 tasks/mês. Limites efetivos em `mcp_budget.py` (`DEFAULT_LIMITS`, com margem): Tavily 1400, Exa 500, Firecrawl 900, Context7 900, Zapier 80 (conta só `execute_*`; descobrir apps e ações não gasta task).

### Estado em produção (03/11/2026)

Os cinco servidores estão **ativos na e5** (`~/central-ia/.env/mcp-servers.json`, backup `.bak-0311`) e foram testados ao vivo, o Zapier só em leitura. Regras que valem no código (`code_mode.py`):

- **Lista de permitidas por servidor** (`ALLOWED_TOOLS` e `ALLOWED_TOOLS_HOSTS`): Tavily `tavily_search`, `tavily_extract`; Exa `web_search_exa`, `web_fetch_exa`; Firecrawl `firecrawl_scrape`, `firecrawl_search`; Context7 `resolve-library-id`, `query-docs`; Zapier `inspect_zapier_actions`, `execute_zapier_read_action`, `execute_zapier_write_action`, `list_zapier_connections`. O que não está na lista não é anunciado nem pode ser chamado (sem crawl, agente autônomo, monitor nem navegador).
- **Guarda de privacidade por mensagem do dono:** depois de ler dado privado (servidor local, memória, Notion, Obsidian) as buscas de nuvem e o `delegar` ficam bloqueados até a próxima mensagem. Só o **Zapier** conta como fonte privada (`PRIVATE_SOURCE_NAMES`/`PRIVATE_SOURCE_HOSTS`): ler o Zapier também bloqueia as buscas públicas.
- **Escrita do Zapier** (`execute_zapier_write_action`) só por botão ou 👍 no cartão, com argumentos congelados; o modelo não pede aprovação no chat.
- **`https` público sem a chave `cloud` é recusado** ao carregar o arquivo de servidores.
- **Orçamento mensal:** cada `call_tool` de nuvem cobra uma chamada antes de executar; cota esgotada vira recusa; aviso ao dono em 80%. Estado em `var/mcp-budget.json` na e5.
- **Comandos:** `/ferramentas` lista tudo isso em blocos (nomes, `✎` nas que gravam, cota do mês).
- **Conferido no servidor real:** os quatro nomes permitidos do Zapier existem no `tools/list`.

## Atualização de 10/11/2026: Google, gateways e grupos

**Google ampliado.** Ferramentas (lista `GOOGLE_TOOLS` em `code_mode.py`): `gmail_buscar`, `gmail_ler`, `gmail_enviar`, `drive_buscar`, `drive_ler`, `drive_criar`, `drive_atualizar`, `drive_apagar`, `drive_compartilhar`, `planilha_google_ler`, `planilha_google_atualizar`, `tarefas_listar`, `tarefas_criar`, `tarefas_concluir`, `agenda_criar_evento`. Leitura ou escrita marca a sessão até `/zerar`: nenhuma chamada à nuvem sai depois (ver `docs/modo-nuvem.md`).

**Escritas só com token de escrita.** `GOOGLE_WRITE_TOOLS` em `mcp_http_server.py`: só são anunciadas e executáveis com o token de `MCP_WRITE_TOKEN_FILE` (diferente do de leitura). Clientes MCP diretos, com o token comum, só leem. Toda escrita passa pelo cartão do `write_gate`. Contagem do servidor `casa` do PC em 10/11: 21 ferramentas de leitura; 30 com o token de escrita.

**Gateways HTTP na e5** (`scripts/mcp_gateway_e5.py`, só loopback, Bearer obrigatório):

| Gateway | Endereço | Ferramentas | Regra |
|---|---|---|---|
| Headroom (`central-ia-mcp-headroom`) | `127.0.0.1:8710` | `headroom_compress`, `headroom_retrieve`, `headroom_stats` | local |
| Brave (`central-ia-mcp-brave`) | `127.0.0.1:8711` | `brave_web_search` | `cloud: true`; cota de 200 buscas/mês (`mcp_budget.py`, estado em `var/brave-budget.json`) |

A allowlist do Brave é `_BRAVE_TOOLS` (`code_mode.py`): só a busca web. Depois de leitura privada ou de dado do Google na sessão, o Brave é recusado. No PC, Headroom e Brave continuam ativos (decisão do dono).

**Grupos por palavra-chave.** `_TOOL_GROUPS` diz quais servidores cada grupo traz; `_GROUP_KEYWORDS` diz qual frase ativa o grupo. Grupo `web` inclui `brave`; `casa` é ativado por frases de agenda, planilha, documento, gmail, drive, tarefa ou google. Servidor ou ferramenta nova entra nos DOIS dicionários e ganha teste de frase: sem isso o modelo não vê a ferramenta (aconteceu com Google e Brave em 10/11).

**Riscos abertos.** `_WRITE_NAME` (`write_gate.py`) reconhece escrita pelo verbo no nome da ferramenta: ferramenta de escrita sem verbo da lista roda sem cartão (fail-open). O cartão do Drive mostra o id do arquivo, não o nome.

## Política de dados: leia antes de ligar

O cliente da central usa o combo `agente-whatsapp` por padrão, e `AGENTS.md` diz que esse combo
tem fallback para nuvem e só deve receber dados `publica`. Resultados de MCP do PC de casa
(agenda, arquivos, casa) são dados pessoais. Por isso:

- **Não ligue o modo de código no combo com fallback de nuvem** enquanto os servidores devolverem
  dados pessoais. Use um combo local-only, ou um servidor que devolva só dados públicos.
- O modo fica **desligado por padrão**: sem `MCP_SERVERS_FILE`, nada é exposto.
- Nada disso foi medido ainda: não se sabe se o Gemma local (via OmniRoute) chama ferramentas
  de forma confiável. Antes de confiar nele, rode um teste com `search_tools` e `execute_code`.

## Padrão atual (07/11/2026)

O Chargar mantém `OMNIROUTE_MODEL=mcp-codemode`; o combo na e5 usa somente `llamacpp/gemma-128k`. No PC, esse preset tem contexto 131072, KV K/V q4_0 e raciocínio desligado. Fotos e vídeos pedem `gemma-128k` diretamente para evitar troca para 64K. O combo separado de nuvem e suas guardas permanecem como configurados. Ver `handoffs/HANDOFF-gemma-cpu.md`.

## Histórico: decisões de 30/10/2026 (operador)

- **Combo `mcp-codemode`, só local:** `gemma-64k`, depois `gemma-128k`, depois `gpt-oss-128k`,
  sem nuvem. Ainda não criado no OmniRoute.
- **Por que contextos de 128K na cadeia:** o modo de código pode juntar mais contexto (catálogo
  de ferramentas e resultados). Se o consumo de tokens por uso for baixo, o combo volta ao modelo
  mais otimizado (`gemma-64k` sozinho). A decisão sai da medição de
  `scripts/bench_mcp_codemode.py` (tokens de entrada por caso).
- **Teste primeiro no PC, depois na VM.** `execute_code` usa `resource` (só Unix): no Windows
  rode o benchmark no WSL (`wsl -d Ubuntu`; o OmniRoute do Windows responde em `172.17.160.1:20128`).
- **Ideia a avaliar (mitigar o `exec`):** um perfil de agente por servidor MCP, com `AGENTS.md`
  próprio (contexto e atribuições do caso). Reduz o que o modelo tenta fazer; não substitui o
  contêiner sem rede.

## O que não está feito

- Ligar na VM Oracle, com o combo escolhido e o `mcp-servers.json` real. É ação de operador.
- Contêiner sem rede para o filho de `execute_code` (ver seção 2).
- Protocolo MCP completo com `initialize` e sessão: o cliente é sem estado, o que basta para o
  servidor de referência. Servidores MCP de terceiros que exigem sessão precisam de um cliente
  com `initialize` e `Mcp-Session-Id`.
- Conteúdo de `tools/call` que não é texto (imagem, recurso): hoje é ignorado; só o texto volta
  ao modelo.

## Testes

`tests/test_mcp_code_mode.py` (80 testes coletados em 04/11/2026; os de execução do filho pulam no Windows): cliente, configuração e tokens, catálogo e allowlist,
processo filho real (resultado, `print`, erro, limite de chamadas, prazo), laço da conversa,
servidor de referência em porta livre e a ligação do runtime do Telegram.
