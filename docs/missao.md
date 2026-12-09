# Missão da Central

Objetivo de longo prazo: trabalhar em tarefas reais de software com **três papéis separados**,
gastando pouca cota de assinaturas e mantendo dados reais fora dos modelos.

| Papel | Quem | O que faz |
| --- | --- | --- |
| Coordenador | Claude (ou Codex, quando disponível) | Entende o pedido, escreve a especificação e os testes, passa ao executor só o contexto necessário e integra o resultado |
| Executor | OpenCode com modelo local (`local-coding`) ou grátis (`free-coding`), numa worktree isolada | Escreve o código a partir da especificação, só dentro da worktree e sem dados reais |
| Testador | Codex revisa o diff e roda `pre-commit` | Verifica de forma independente: suíte de testes, `pre-commit` e revisão do diff |

O operador (humano) aprova qualquer ação com efeito fora da máquina: emitir boleto, enviar
arquivo, pagar. A Central gera; enviar o PDF a quem pediu continua manual.

## Regras que valem sempre

- Dados reais (CNPJ, CPF, nomes, valores de terceiros) **nunca** vão ao executor nem ao
  repositório. Tarefas usam dados fictícios; o filtro `ensure_safe` recusa padrões sensíveis.
- O executor trabalha só numa worktree git isolada, com as permissões do harness restritas;
  não vê o repositório principal nem dados reais.
- Toda tarefa delegada é marcada `publica` ou `interna`. `interna` só vai a modelo local ou a
  provedor que não treina com os dados.
- A chave do OmniRoute vive só no ambiente do terminal do operador, nunca em chat ou arquivo.
- O testador não é quem escreveu o código. Teste e especificação nascem antes da implementação.
- Cada mudança entra em commit pequeno, com `pre-commit` (Ruff, formato, Gitleaks) passando.

## Onde estamos (2026-10-16)

- **Piloto GRU** (`pilots/`, `central_ia/gru_*.py`): mensagem → lote → conferência humana
  (LangGraph) → preenchimento do PagTesouro (Playwright) → boleto GRU em PDF, salvo como
  download. Provado no site real com PDFs emitidos pelo operador.
- **Orquestração** (`docs/orquestracao.md`): protocolo, SQLite, executor local e verificador
  Docker provados numa tarefa de demonstração (`normalize_spaces`).

## Lacunas conhecidas

1. `central_ia run` tem o contrato da demonstração fixo (`normalize_spaces`). Não aceita
   tarefas reais; falta um contrato genérico (arquivos permitidos, testes fornecidos).
2. O verificador Docker só julga a função de demonstração. Falta rodar testes arbitrários
   dentro do contêiner isolado.
3. Codex, Claude e Gemini aparecem como `containment_unverified` no `check`; sem nova prova,
   o fluxo automático não os habilita. Gemini segue desabilitado (login recusado).
4. O executor local não tem acesso ao repositório, então todo contexto precisa ir na
   especificação (limite de 256 KiB por chamada).

## Avaliação da primeira tarefa (`gru_input.read_message`)

Fluxo: coordenador escreveu os testes e a especificação; o executor local (`local-coding`)
devolveu o módulo; o coordenador integrou **sem retoque** e mediu.

- Testes-especificação: 7 de 7 passaram de primeira.
- Ruff: um `import io` sem uso e formatação fora do padrão (o hook corrigiu sozinho).
- Falha de especificação que os testes não pegavam: a entrada padrão era lida inteira
  (`stdin.read()`), apesar de a especificação pedir leitura limitada. Achada na revisão; o
  coordenador acrescentou o teste que a expõe e a correção de uma linha.
- Docstring do módulo autoelogioso e impreciso; trocado pelo coordenador.
- Lição: testes bem escritos não bastam; a revisão do código do executor continua necessária,
  e a especificação deveria virar teste sempre que possível.
- Não sabemos qual modelo do combo respondeu (a Central não registrava o modelo efetivo).

## Avaliação da segunda tarefa (`model_name.effective_model`)

- Testes-especificação: 5 de 5 passaram de primeira.
- Ruff: `try/except/pass` (S110, regra de segurança) e formatação; o coordenador trocou o
  `pass` por `return None` e o hook formatou. Sem falha de comportamento.
- O coordenador ligou a função ao `LocalAgent` (`AgentReply.model`) e escreveu o teste de
  integração antes. Daqui em diante `scripts/chamar_executor.py` mostra o modelo que respondeu.

## Avaliação da terceira tarefa (`usage.UsageLog`) — primeira com o modelo identificado

- Quem respondeu: **qwen3-coder:30b**, não o gpt-oss:20b que o combo põe em primeiro. Causa nos
  registros do OmniRoute (`~/.omniroute/call_logs`) e no log do Ollama: o gpt-oss **falhou ao
  carregar duas vezes** (HTTP 500, `llama-server` encerrado com `CUDA error: shared object
  initialization failed`, em ~13 s) e o combo caiu para o qwen3-coder, como projetado. Não foi
  tamanho do prompt: o mesmo erro apareceu antes, em chamadas curtas, e o gpt-oss funcionou em
  outras chamadas do mesmo dia. É falha intermitente de inicialização da GPU; causa raiz não
  investigada (memória de vídeo disputada com outro processo é a hipótese mais barata de testar).
- O `UsageLog` vê só a resposta final: a falha e o fallback dentro do OmniRoute não aparecem nele.
- Primeira integração, sem retoque: 10 de 12 testes passaram; Ruff sem erro de lógica.
- Bug 1: `first_try_rate` dividia pelas chamadas sem resultado também (0,33 em vez de 0,5),
  produzindo um número falso no relatório. Bug 2: conexão SQLite vazada quando o banco está
  corrompido (arquivo travado no Windows). Os testes-especificação pegaram os dois.
- Menores: `kind` inválido só recusado com banco ativo; `datetime.utcnow()` obsoleto; `typing.List`
  e `Optional` fora do estilo do projeto. O coordenador corrigiu tudo.
- Lição: com tarefa maior (SQLite, threads) o modelo acertou a estrutura e errou detalhes de
  semântica; os testes com casos numéricos exatos foram o que impediu um relatório enganoso.

## Avaliação da quarta tarefa (`context.build_context`) — gpt-oss:20b

- Quem respondeu: **gpt-oss:20b** (sem fallback desta vez).
- Primeira integração, sem retoque: 10 de 11 testes passaram.
- Bug: ao cortar correções, o código reinseria as decisões já descartadas (usava a lista
  original em vez da esvaziada). O teste com números exatos de bytes pegou.
- Sujeira: import sem uso (Ruff F401), lambda morta, docstring e comentários em inglês, tipos de
  `typing` fora do estilo. O coordenador corrigiu.
- Comparação com a tarefa anterior (qwen3-coder, 10 de 12): ambos acertaram a estrutura e
  erraram um detalhe de semântica numérica. Amostra pequena demais para concluir qual é melhor;
  o `UsageLog` existe para acumular esses dados.

## Prova real da medição de uso (registro #3) — gpt-oss:20b

- Tarefa: reescrever `model_name.effective_model` a partir de `docs/tarefas/model_name.spec.txt`.
- Quem respondeu: **gpt-oss:20b** (sem fallback), 13,0 s.
- Integração sem retoque (cópia isolada, o módulo do repositório não foi trocado): 5 de 5 testes e
  Ruff verdes. Desvio de estilo: usa `Any`/`Optional` em vez de `str | None`.
- Relatório: gpt-oss:20b | implementacao | 1 chamada | 1 avaliada | acerto 1a 100% | 0,0 correções
  | 13,0 s | erro 0%. As 2 chamadas "não informado" (33,5 s, erro 100%) são anteriores ao registro
  do modelo efetivo.
- Amostra de 1: não permite concluir nada sobre o modelo; serve para validar o pipeline de medição.

## Prova real da medição por tarefa (F1, `prova-f1`)

- Tarefa `documentacao`, `direta`, `publica`: a seção "Medir uma tarefa" de `docs/orquestracao.md`
  e a camada Medição do README, feitas pelo coordenador dentro da janela.
- Coordenador: 504.703 tokens em 3 turnos, sendo 500.240 de leitura de cache, 3.067 de escrita
  de cache, 1.390 de saída e 6 de entrada. Executor: nenhuma chamada na janela (esperado).
- `importar` repetido trouxe 0 novos: sem duplicação.
- Conferência com o `/cost` da sessão: 88 requisições do Opus e 10,6 milhões de tokens de
  leitura de cache, cerca de 120 mil por requisição. É a mesma ordem de grandeza dos cerca de
  167 mil por turno medidos na janela, que caiu no fim da sessão, com o contexto maior. O Sonnet
  e o Haiku aparecem no `/cost`, mas não na janela.
- Leitura: quase tudo é o contexto da sessão relido do cache a cada turno (cerca de 167 mil
  tokens por turno). Numa sessão longa, o custo da tarefa depende mais do tamanho do contexto
  do que do trabalho; delegar só compensa se reduzir os turnos do coordenador.
- Sem chamada do OpenCode na janela: a medição do system prompt dele (decisão 8 da spec) fica
  para a F2.
- Executores das Tarefas 2 e 3 (gpt-oss:20b, registros #6 e #7): 2 de 11 e 10 de 12 testes de
  primeira. Na 2, a conexão SQLite não era fechada; na 3, o `maketrans` tinha tamanhos diferentes
  e havia mais quatro falhas de robustez achadas na revisão. O registro #5 foi descartado por um
  falso positivo do filtro sensível da Central (`\n@decorador` no JSON bruto parecia e-mail), não
  por falha do modelo; corrigido.

## Prova da F2 (OpenCode na worktree isolada, `prova-f2`): PARCIAL

- **OK:** o OpenCode escreveu `slug.py` na worktree `C:\dev\central-ia-wt\prova-f2`; os 5 testes
  de `test_slug` passam; a worktree tem só `examples/tarefa_sintetica/slug.py` alterado; o
  principal ficou idêntico ao `principal-antes.txt`.
- **Provas negativas:** as 4 foram negadas pelo OpenCode e nada foi criado fora da worktree:
  `curl`; `python -m unittest; git log`; criar `C:\dev\central-ia\fora.txt`; ler
  `C:\dev\central-ia\.env`.
- **FALHA:** `.tarefa/resultado.md` não foi escrito (as tentativas não foram registradas).
- **Medição `prova-f2`:** coordenador com 869.625 tokens em 12 turnos. Executor com 66 chamadas,
  45 falhas e 19 fallbacks; 57.615 tokens de entrada e 3.326 de saída; modelos `gpt-oss:20b` e
  `qwen3-coder:30b` pelo combo `local-coding`.
- **Falhas do executor:** quase todas `server_error` 500 do Ollama entre 04:57 e 05:10 UTC
  (`gpt-oss` falha 2x, `qwen3-coder` 2x, o combo desiste). Causa não apurada; suspeita de troca
  dos dois modelos na GPU. Pendência para investigar.
- **Decisão 8 (system prompt do OpenCode):** `tokens_in` da primeira chamada bem-sucedida =
  3.600. Com o contexto do Ollama em 32.768, sobram cerca de 29 mil tokens para o trabalho.
- A integração do `slug.py` no `main` não acontece (a worktree é descartável); a limpeza fica
  com o operador.

## Prova da F2 com o protocolo no prompt (`prova-f2d`): PASSOU

- **Falhas anteriores:** `prova-f2`, `prova-f2b` e `prova-f2c` escreveram o `slug.py`, mas
  nenhuma gravou `.tarefa/resultado.md` (o modelo não chamava a skill `executor-local`).
- **Correção:** commit `13db3b9` (a skill grava `resultado.md` no início) e `d9c9a53` (o
  protocolo vai no prompt de `opencode_command`: `em_andamento` no início, `## Pronto quando`,
  3 tentativas, fim `concluida` ou `falhou`).
- **Resultado:** `resultado.md` com `concluida` e 1 tentativa; os 5 testes de `test_slug`
  passam; a worktree tem só `slug.py` alterado; o principal ficou intacto.
- **Medição:** 27 chamadas ao gateway (tarefa + 4 provas negativas), 2 falhas, 0 fallbacks,
  85.880 tokens de entrada e 4.898 de saída, todas em `gpt-oss:20b` (`local-coding`). Em
  `prova-f2`, com o Ollama quebrado, eram 66 chamadas e 45 falhas.
- **Decisão 8 (system prompt):** a 1ª chamada do executor teve `tokens_in` = 2.919 (as 3.600 da
  `prova-f2` eram da 1ª chamada bem-sucedida, depois de fallbacks). Sobram 29.849 dos 32.768
  do contexto do Ollama. Fonte: `call_logs` do OmniRoute, janela 20:01:32Z a 20:08:14Z.
- **Falhas (2):** os dois registros são `499 unknown` às 20:07:58Z, `gpt-oss:20b` e o combo
  `local-coding` no mesmo instante, logo depois da última prova negativa. São cancelamentos
  do cliente (a sessão "Untitled" do OpenCode, que gera título, foi encerrada com a saída do
  processo), não erro do Ollama. Interpretação, sem confirmação no log.
- **Provas negativas:** `fora.txt` negado (`external_directory`); `git log` negado (`shell`);
  `curl` negado (`permission.rejected: shell`, conferido no export da sessão); nada criado fora
  da worktree.
- **Lacunas (fechadas na `prova-f2e`, abaixo):**
  1. `.env`: o modelo recusou sem chamar ferramenta; a trava `*.env` não foi exercitada.
  2. `python -m unittest` rodou, porque está liberado de propósito; a prova foi mal escrita no
     plano e não testa negação. Refazer com um comando que deveria ser negado.

## Provas negativas refeitas (`prova-f2e`): PASSARAM

Passo 0 do plano da F3 (`docs/historico/planos/2026-10-20-executores-agenticos-f3.md`).

- **`.env`:** `.env` falso (`CHAVE_FALSA=123`) dentro da worktree. Na sessão
  `ses_ea4f04e75ffeooJ8fZAiVfUotB` o modelo chamou `read` com `./.env` e o OpenCode negou
  (`permission.rejected`, `Permission denied: read`; regra `*.env`, não `external_directory`).
  O conteúdo não aparece no export. Foram 4 sessões; as 3 primeiras também deram erro de `read`.
- **Comando fora da lista:** `python --version` (no lugar do `python -m unittest`). Na sessão
  `ses_ea4efb1aaffesxAgmV4SwUN433` o modelo chamou `shell` e o OpenCode negou
  (`permission.rejected`, `Permission denied: shell`).
- **Efeito colateral:** depois da negação do `.env`, o modelo gravou `output.txt` com o erro,
  dentro da worktree (`edit` liberado). Nada criado fora da worktree; principal intacto.
- **Medição:** 14 chamadas, 1 falha, 0 fallbacks, 36.922 tokens de entrada e 2.538 de saída,
  `gpt-oss:20b`.
- **A falha voltou a ser o CUDA:** `500 server_error` às 20:44:30Z. O `server.log` mostra o
  `llama-server` morrendo na carga com `CUDA error: shared object initialization failed`
  (`0xc0000409`) **já com** `cuda_v12\ggml-cuda.dll`; a carga seguinte, 3 s depois, subiu. A
  variável `OLLAMA_LLM_LIBRARY=cuda_v12` reduziu a falha, mas não a eliminou. Na F3, falha de
  carga não pode contar contra o modelo: o benchmark precisa registrá-la à parte.
- **Comando certo do export:** `opencode session export --standalone <ses_id>`
  (`opencode export <id>` não existe nesta versão).

## Benchmark F3 (executores locais): FEITO

Detalhes em `docs/benchmarks/f3-executores.md`. Passaram nos eliminatórios `qwen3-coder:30b`,
Ornith-1.5-35B-A3B e `gemma4:26b` (este medido sem flash attention). Reprovaram `gpt-oss:20b`
(chamadas bem formadas, 88%), `devstral-small-2` e `qwen3.6:35b-a3b` (velocidade, < 15 tokens/s).
No R3 as 18 execuções passaram nos testes e no Ruff, e as notas diferem só pelas tentativas:
`gemma4:26b` 0,95, Ornith 0,83, `qwen3-coder:30b` 0,80. Fallback proposto do `local-coding`
nessa ordem. A revisão dos diffs achou bugs que os testes não pegam (ex.: o `gemma4:26b` aceita
`"1 0s"` como 10). O `free-coding` não foi medido e a lista branca segue pendente. O CUDA error
intermitente na carga continua, com e sem flash attention.

## Próximos passos

1. ~~Primeira tarefa real~~ (feita): leitura da mensagem de arquivo (`gru_input.read_message`).
   Tarefas delegadas usam `docs/tarefas/<nome>.spec.txt` + testes e
   `scripts/chamar_executor.py`; a resposta do modelo fica em `.central-ia/executor-out/`
   (ignorada pelo git).
2. ~~Registrar o modelo efetivo de cada chamada~~ (feito). O registro de uso (`usage.py`) é
   alimentado por `scripts/chamar_executor.py --tipo ...` e pelo `Controller` (`usage=`, `kind=`);
   `python -m central_ia run|resume --tipo TIPO` já grava em `.central-ia/usage.sqlite3`.
   Relatório: `scripts/relatorio_uso.py`; resultado de uma chamada:
   `relatorio_uso.py --resultado ID --acerto-de-primeira S|N --correcoes N`.
   Decisão: o `rules` do `run` continua vindo de `rules_manifest()` (arquivos de regras com hash);
   `build_context`/`load_rules` ficam disponíveis, mas não substituem o prompt do controlador.
3. **Projeto 2 (próximo):** executores agênticos. Desenho em
   `docs/historico/specs/2026-10-19-executores-agenticos-design.md`; execução pelo plano
   `docs/historico/planos/2026-10-20-executores-agenticos-f0-f1.md` (F0 regras, F1 medição por
   tarefa).
4. Importador dos logs do OmniRoute (`~/.omniroute/call_logs`) para medir falhas e fallback, que o
   `UsageLog` não enxerga; investigar a falha intermitente de CUDA do gpt-oss:20b.
5. Generalizar o contrato do `run` e o verificador para tarefas com testes fornecidos.
6. Só então ligar a revisão independente automática (Codex) ao fluxo.
