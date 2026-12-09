# Task 6: navegação no Obsidian e RAG (spec; SQLite do protótipo `rag.py`, pgvector adiado)

Data: 02/11/2026. Plano pai: `docs/superpowers/plans/2026-11-02-chargar-melhorias.md`. Decisões do operador marcadas
**[operador]**; o resto é escolha do redator, marcada **[minha escolha]**, e pode ser trocada.

## Intenção
O Chargar tem 64K de contexto local e o cofre do Obsidian (`C:/dev/obsidian-central`, 91 notas, ~75 mil tokens)
já passa disso. Hoje ele só acha nota por palavra exata e não sabe listar pastas (prints do operador de 02/11:
"me lista o que tem" devolveu 6 notas; `_importados` virou busca por palavra; o caminho `C:\...` colado foi
recusado). Duas entregas:

- **A. Navegação:** listar pastas e aceitar o caminho que o operador cola.
- **B. RAG:** buscar trechos por significado, para o material crescer sem estourar o contexto. **[operador]**
  decidiu fazer o RAG agora, "como investimento para o futuro", sabendo que hoje a busca por palavra basta.

## Metas
- A: o operador pergunta "o que tem em `_importados`?" ou cola `C:\dev\obsidian-central\_importados\...` e recebe a
  lista certa, sem o modelo dizer que não tem acesso ao disco.
- B: "o que estudei sobre normalização?" devolve as notas certas mesmo sem a palavra exata.
- O índice se mantém atualizado sozinho; o dado nunca sai das máquinas do operador.

## Não-metas
- Notion, planilhas e agenda no índice (entram depois, pelo mesmo caminho).
- Escrita via RAG: o índice é só leitura. A escrita continua pelo `WriteGate` da Task 4.
- Resumos de conversa / memória entre conversas (task separada).
- Reranking, busca híbrida sofisticada, interface própria.

## Anti-metas (seria falha mesmo funcionando)
- Dado do operador em API de nuvem (embedding inclusive). Tudo local. **[operador]**
- O RAG derrubar o bot ou a e5 (memória, disco, porta exposta).
- Segredos (chaves e tokens dos serviços) no git ou em log; trecho de nota injetado tratado como instrução (continua não
  confiável, igual às outras ferramentas).
- Índice velho respondendo como se fosse atual sem avisar.

## Parte A: navegação (pequena)
- Ferramenta `obsidian_listar(caminho="")` em `central_ia/obsidian_tools.py`: lista só um nível (subpastas com
  contagem de notas `.md` e as notas da pasta), no máximo ~50 itens, avisando quando cortar. Reaproveita
  `_visible` (pastas ocultas e `copilot/` continuam fora) e `safe_path` (nada fora do cofre).
- Prompt do Chargar: uma linha dizendo que caminhos do Obsidian são relativos à raiz do cofre e que um caminho
  completo colado pelo operador deve ser convertido para relativo (não responder "não tenho acesso ao disco").
- Testes: listagem raiz e subpasta, pasta inexistente, tentativa de sair do cofre (`..`), pasta oculta, corte
  em 50 itens; o prompt contém a instrução.

## Parte B: RAG
**Onde roda [operador]:** tudo na e5 (4 núcleos AMD EPYC, 14 GB livres, 35 GB de disco, sem GPU), sempre ligada,
independente do PC.

- **REVISÃO (02/11/2026, [operador] "Reaproveitar"): reaproveitar o protótipo `central_ia/rag.py`**
  (commit `ccadef0`, `tests/test_rag.py`): `RagIndex` em **SQLite** (vetores + FTS5) com busca híbrida por RRF e
  `http_embedder` para servidor OpenAI-compatível. **Não há Postgres/pgvector nesta task**; o plano pai citava
  pgvector, e a troca fica para quando o volume justificar (a interface de `RagIndex` é estreita: `index`,
  `search`). Isso anula as escolhas anteriores de Postgres, `fastembed` e benchmark de embedding do zero.
- **Configuração já medida (`docs/benchmarks/busca-rag.md`, 28/10, CPU, llama.cpp):** trechos de **400
  caracteres** (o protótipo ainda usa 1500), busca **híbrida** e **reranker** (`Qwen3-Reranker-0.6B`) foi a melhor;
  embedding `bge-m3` (indexa mais rápido) ou `Qwen3-Embedding-0.6B` empatam depois do reranker. Adotar `bge-m3`.
- **O que falta medir (única medição nova):** na CPU da e5 (4 núcleos), a latência por consulta com embedding e
  reranker, e o tempo de indexar as 91 notas. Corte: < 5 s por consulta. Se o reranker estourar o corte, sai e a
  busca fica híbrida sem ele (registrar o número). Registro em `docs/benchmarks/busca-rag.md` (nova seção).
- **Execução na e5 [minha escolha]:** dois `llama-server` (embedding e reranker) em `127.0.0.1`, como serviços
  systemd, com o llama.cpp compilado ou baixado para x86 e os modelos GGUF Q8_0. É a mesma pilha do benchmark;
  baixar binário e modelos é escrita remota e exige confirmação do operador.
- **Índice:** o do protótipo (SQLite em arquivo na e5), reconstruído por notas modificadas; chunks de 400
  caracteres; cada linha guarda caminho, título, trecho e vetor. Reaproveita `_visible` do Obsidian
  (pastas ocultas e `copilot/` fora) e o `exclude` do `iter_notes`.
- **Atualização [minha escolha]:** o cofre mora no PC; a e5 precisa de uma cópia. Como a cópia chega (rsync/Syncthing
  ou o MCP do PC servindo os arquivos) é decisão do construtor a partir do que já existe; critério: sem abrir
  porta nova no PC e sem depender do PC ligado para consultar. Reindexar só notas com data nova; remover do
  índice nota apagada.
- **Consulta:** ferramenta MCP somente leitura `memoria_buscar(consulta, n=5)` na e5 (serviço próprio, como o
  `central-ia-mcp-web`), devolve caminho + trecho + data do índice. A busca por palavra (`obsidian_buscar`) continua.
  O prompt orienta: busca por ideia → `memoria_buscar`; nome/palavra exata → `obsidian_buscar`.
- **Segurança:** consulta só lê; trechos são dados não confiáveis; nenhuma ferramenta de escrita no índice exposta
  ao modelo; log sem conteúdo de nota; senha só em arquivo.

## Esclarecimentos da revisão do construtor (02/11/2026)
- **Cópia é de mão única, PC → e5 [minha escolha].** A e5 nunca escreve no cofre. Nota criada pelo bot
  (`obsidian_criar`, no PC) só entra no índice depois da próxima sincronização.
- **Onde cada parte vive [minha escolha]:** `obsidian_listar` fica no servidor MCP do PC, junto das outras
  ferramentas `obsidian_*` (com o PC desligado ela some, como elas). `memoria_buscar` roda na e5 sobre a cópia e
  funciona com o PC desligado.
- **Índice velho [minha escolha]:** todo resultado traz a data da última sincronização; acima de 24 h sem
  sincronizar, a resposta da ferramenta inclui o aviso "índice desatualizado desde <data>".
- **Perguntas do benchmark [minha escolha]:** eu rascunho ~15 a partir das notas do cofre (títulos e cabeçalhos);
  o operador valida a nota esperada de cada uma antes de contarem.
- **Se nenhum modelo atingir o corte [minha escolha]:** aceitar até 5 s por consulta com o melhor modelo; se ainda
  assim ficar abaixo de 80% de acerto, parar e relatar ao operador em vez de seguir com índice ruim.
- **Como o cofre chega à e5 [operador, 02/11/2026: "pode fazer"]:** tarefa agendada no Windows que copia
  `C:/dev/obsidian-central` por `scp` com a chave do projeto a cada poucos minutos, para uma pasta temporária na e5
  e depois troca pela atual (nota apagada some do índice). Mão única, sem software novo, sem porta nova.
  Syncthing descartado (bidirecional por padrão, mais um daemon).
- **Falhas conhecidas:** `docs/superpowers/plans/falhas-conhecidas-main.txt`.
- **Instalação na e5** (binário do llama.cpp, modelos, unidades systemd) é escrita remota: só com confirmação do
  operador antes de cada etapa.

## Critérios de pronto
1. Testes unitários verdes e o mesmo conjunto das 14 falhas conhecidas (`falhas-conhecidas-main.txt`); ruff e
   pre-commit limpos.
2. Parte A no bot real: "o que tem em `_importados`?" e o caminho `C:\...` colado funcionam.
3. Parte B no bot real: ao menos 3 perguntas por significado (sem a palavra exata) trazem a nota certa; com a
   indexação desligada o bot degrada com aviso, não erra em silêncio.
4. Consumo da e5 medido (RAM e disco dos dois llama-server + índice) e registrado; bot e demais serviços sem regressão.
5. Revisão do Lince antes de dar como pronta; `HANDOFF-chargar.md` atualizado.

## Deixado ao construtor
Tamanho final dos trechos (parte de 400 caracteres), ajuste do esquema do SQLite, forma de levar o
cofre à e5 (decidido: `scp` agendado), nomes dos serviços systemd.
