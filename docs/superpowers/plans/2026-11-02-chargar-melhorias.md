# Plano: melhorias do Chargar (02/11/2026)

**Spec:** pedido do operador de 02/11/2026 (sem documento próprio): Chargar mais rápido, com escrita no MCP,
persona de secretário, benchmark "qual modelo faz o quê", contexto medido, RAG/embeddings/pgvector,
Playwright e Excel. **Revisão:** Codex `gpt-6.1-sol` (agente "Lince" no Maestri) antes de cada task ser dada
como pronta. **Git:** commits direto na `main`, sem PR por task; sem push sem pedido; merge só por permissão exata.

## Global Constraints
- `AGENTS.md` vale inteiro: type hints, docstrings, `logging`, sem `shell=True`/`eval`, segredos fora do git.
- Dado de Notion/Obsidian/agenda/planilha é **não confiável**: nenhuma escrita sem confirmação do operador
  (padrão `RestartGate`: o modelo só pede, o código avisa e só a mensagem do operador confirma). **Vale para os dois caminhos de chamada**: ferramenta direta e
  `execute_code` → `mcp.call`; a escrita nunca pode passar pelo script sem o portão (revisão do Lince).
- Base de testes: as 14 falhas pré-existentes estão listadas por ID em `falhas-conhecidas-main.txt`; uma task
  só passa se o conjunto de falhas for o mesmo (não vale trocar uma falha por outra).
- Teste no bot real: sempre com o consumidor de produção já existente (o token só admite um poller); nunca
  subir um segundo poller. Reimplantar na e5 só com `bash deploy/reimplantar-e5.sh` e, se mudar o Telegram, teste no bot real.

## Interfaces
Pre-flight: T3 consome o prompt medido em T1; T4 reutiliza o padrão do `RestartGate`; T6 depende do benchmark de T2.

## Tasks

### Task 1: Medir o custo fixo de cada pergunta
Produz `scripts/medir_prompt.py` (tokens do prompt de sistema + definições de ferramentas, por modo).
- Teste: `tests/test_medir_prompt.py` (catálogo falso, servidor indisponível marcado `(parcial)`, ferramentas
  locais contadas, sem segredo na saída). Resultado na e5: ~911 tokens fixos no modo híbrido.
- **Conclusão corrigida pela revisão:** tokens medem volume, não tempo. O custo fixo é pequeno, mas ainda não
  prova que não contribui para os ~6 s. A causa do tempo exige medir tempo (T1b abaixo).

### Task 1b: Medir onde vai o tempo de uma resposta
Registrar no log do Chargar, por resposta: nº de rodadas de modelo, tempo de cada chamada ao OmniRoute e das
ferramentas. Só depois decidir o que otimizar (menos rodadas? cache de prefixo? modelo menor para ferramentas?).

### Task 2: Benchmark "qual modelo faz o quê" e contexto real do Telegram
Estende o kit de `docs/benchmarks/modelos-locais.md`: por tipo de tarefa (conversa, ferramenta, código,
RAG) qual preset vence em acerto e tempo; mede o teto útil de histórico (hoje 6 trocas, 64K de contexto).
- Saída: `docs/benchmarks/chargar-por-tarefa.md` com números e recomendação por tarefa.

### Task 3: Persona de secretário
Novo `SYSTEM_PROMPT`/`HYBRID_SYSTEM_PROMPT` com persona; mantém as regras de segurança (sem GRU direta,
sem inventar dados, `/modelo`). Teste: o prompt contém persona e as proibições; não contradiz as ferramentas.

### Task 4: Escrita no MCP com confirmação
Ferramentas de escrita (Notion/Obsidian/agenda) só como **pedido**: `WriteGate` mostra ao operador o que será
gravado (destino e conteúdo) e só `CONFIRMO ESCRITA`/`CANCELAR` executa. Testes: os dois caminhos (direto e `mcp.call` no `execute_code`) exigem confirmação, o
conteúdo mostrado é exatamente o executado (argumentos imutáveis, uma execução só), nada grava sem confirmação,
expira em 5 min, um pedido por vez, conteúdo injetado não confirma sozinho. Teste no bot real.

### Task 5: Excel e Playwright como servidores MCP
Leitura de planilhas (somente leitura) e navegação. Playwright só no modo leitura de página; ações de escrita
na web passam pelo mesmo portão de T4. Cada um em servidor MCP próprio na e5 ou no PC (a decidir pelo T2).

### Task 6: RAG, embeddings e pgvector
Depende do T2 (qual modelo de embedding) e exige decisão de infraestrutura (Postgres onde? e5 tem 16 GB).
Só começa depois de um spec curto aprovado.

## Backlog registrado pelo operador (02/11/2026), ainda sem task

- **MCP Server na nuvem:** é possível migrá-lo para a nuvem para não dividir processamento (CPU/GPU/rede do PC)
  com o modelo. Hoje o servidor MCP do PC (hora, Notion, Obsidian, agenda) roda no Windows. Ao migrar, os
  segredos (Notion, agenda) saem do PC: decidir onde ficam e manter dado de operador só em modelo local.
- **Áudio e imagem no Telegram:** o agente deve ouvir áudio (transcrição) e ver imagens (o Gemma 4 tem visão via
  mmproj na CPU). Depende do T2 (qual modelo faz o quê) e de um canal para baixar o arquivo do Telegram.
- **Memória entre conversas:** hoje só 6 trocas em RAM, que somem ao reiniciar. Ligada ao T6 (RAG, embeddings,
  pgvector) e à persona (T3).
- **Dados bancários, Pix e pagamento de contas (futuro):** é a mudança de maior risco do projeto. Exige spec
  próprio antes de qualquer código: a missão do projeto é manter dado real fora dos modelos, então o modelo
  nunca deve ver chave, conta ou saldo; só o código determinístico executa, com confirmação do operador por
  valor e destinatário (padrão do portão), limites e trilha de auditoria. Não entra antes de T4 estar provado.
