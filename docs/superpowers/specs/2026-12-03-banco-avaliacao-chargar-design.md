# Banco de avaliação do Chargar (design curto)

Data: 03/12/2026. Origem: análise comparando o Chargar com Hermes, OpenClaw e Muse; item 1 da ordem proposta.

## Intenção e porquê

O Chargar decide o que fazer com regex: quais grupos de ferramentas abrir (`_GROUP_KEYWORDS`, `_FOCUS` em
`code_mode.py`), se o dono reclamou (`_COMPLAINT`), se a resposta confessa uma lacuna (`_GAP`) e se alega uma ação
que não rodou (`_ACTION_CLAIMS`, `agent_chat.py`). Hoje as frases de teste vivem em arquivos soltos
(`test_tesouraria_routing.py`, `test_alegacao_acao.py`, `test_grupos_google.py`) e ninguém mede taxa de acerto.
Os débitos 42 (falsos positivos de queixa e lacuna) e 48 (Qwen e `/trocar_modelo` sem prova) dependem dessa
medida. O log de produção não guarda texto, então o corpus é escrito à mão, com frases fictícias no estilo do dono.

Sem essa medida, trocar modelo, mexer em regex ou ligar rotinas proativas (próximo item da ordem) é às cegas.

## Objetivos

- Um corpus único, versionado, com o comportamento esperado de cada frase.
- Um runner que chama as funções reais (sem cópia da lógica) e imprime acerto, falso positivo e falso negativo por detector.
- Um teste de pytest que falha quando um caso que passava passa a falhar (regressão), sem bloquear dívidas já conhecidas.
- Fase 2: o mesmo corpus rodando contra um modelo real (Qwen, Gemma) com ferramentas simuladas.

## Não objetivos

- Não corrigir agora as regex que o corpus mostrar erradas. O relatório lista; cada correção é decisão separada.
- Não usar conversa real nem dado pessoal. Tudo fictício.
- Não medir qualidade de resposta de texto livre (estilo, tom). Só decisões verificáveis.
- Não tocar produção, e5, deploy nem o MCP do PC.

## Anti-objetivo

Um corpus que só confirma o que a regex já faz. Por isso cada detector tem casos negativos tão numerosos quanto
os positivos, escritos para quebrar a regex, e os casos descrevem o comportamento desejado, não o atual.

## Abordagens consideradas

1. **Só pytest parametrizado em cada arquivo de teste** (o que existe). Sem número de acerto e cada lista cresce
   sozinha. Descartada.
2. **Corpus JSONL + runner + pytest de regressão (escolhida).** Uma fonte de verdade, relatório por detector,
   serve de base para a fase 2.
3. **Framework externo de avaliação** (promptfoo e similares). Dependência nova sem justificativa para regex
   e roteamento locais. Descartada; reavaliar na fase 2 se o runner de modelo crescer.

## Desenho

Arquivos:

- `tests/dados/avaliacao/roteamento.jsonl`: frase do dono, com estado e esperado.
- `tests/dados/avaliacao/respostas.jsonl`: resposta do modelo, com esperado (lacuna, alegação).
- `scripts/avaliar_chargar.py`: lê os dois, executa os detectores reais, imprime relatório; `--saida` grava JSON.
- `tests/test_avaliacao_corpus.py`: roda o mesmo núcleo e aplica a regra de regressão.

Caso de roteamento (campos):

```json
{"id": "rot-casa-017", "texto": "acende a luz da sala", "historico": false,
 "grupos_incluem": ["tuya"], "grupos_excluem": ["web"], "foco": null, "queixa": false,
 "conhecido": false, "nota": ""}
```

- `grupos_incluem` e `grupos_excluem` comparam com o que `HybridTools.select_for_message` seleciona (catálogo
  falso mínimo, como em `test_grupos_google.py`).
- `foco` é a tupla de ferramentas esperada de `_FOCUS`, ou `null`.
- `queixa` só conta com `historico: true`, igual ao código (`_COMPLAINT` exige turno anterior; citações saem).
- `conhecido: true` marca falha já sabida e aceita, com a `nota` dizendo por quê.

Caso de resposta:

```json
{"id": "res-gap-004", "resposta": "Não tenho ferramenta para ver sua tela.", "lacuna": true,
 "alegacao": null, "ferramentas_rodadas": [], "conhecido": false}
```

- `lacuna` compara com `_GAP` e `_GAP_SKIP` (oferta de Chamado).
- `alegacao` é o rótulo de `_ACTION_CLAIMS` esperado (ex.: `pc_abrir`), ou `null`. `ferramentas_rodadas` diz o que
  rodou no pedido, para testar a regra "disse que fez sem ter chamado a ferramenta".

Regra de regressão do pytest:

- caso sem `conhecido` que falha: teste falha;
- caso `conhecido: true` que passa: teste falha, para tirar a marca (dívida paga);
- relatório mostra a contagem de conhecidos como dívida.

Tamanho inicial do corpus (escrito por mim, estilo do dono, tudo fictício):

- Roteamento: ~120 casos cobrindo web, notion, obsidian, casa (agenda, e-mail, Drive, tarefas, arquivos, apps), tuya,
  zapier, tesouraria, chamados, foco `pc_abrir`, frases compostas, frases ambíguas e frases sem grupo extra.
- Queixa: ~30 casos (positivos como "não ligou", "você disse que"; negativos como "não ligou o ar-condicionado
  ainda, depois eu vejo" sem queixa real, citações, primeiro turno sem histórico).
- Lacuna: ~25 casos, incluindo as exceções de segurança (`_GAP_SKIP`).
- Alegação: ~40 casos, um positivo e um negativo (ferramenta rodou) por tipo de `_ACTION_CLAIMS`.

Relatório (exemplo de saída): por detector, `acertos/total`, falsos positivos, falsos negativos, lista dos ids que
falharam e contagem de `conhecido`.

## Restrições

- Python 3.11+, sem dependência nova. Type hints e docstrings; `logging`, nunca `print` no código de biblioteca
  (o script de linha de comando pode imprimir o relatório, como `avaliar_tesouraria_piloto.py`).
- Importa nomes privados (`_GROUP_KEYWORDS`, `_COMPLAINT`, `_GAP`, `_ACTION_CLAIMS_RE`, `_claim_text`), como os testes
  atuais já fazem. Se a refatoração do `code_mode.py` (débito 15) renomear, o runner acompanha.
- Sem dado real, sem segredo, sem rede.
- Commit só dos arquivos da tarefa; sem push.

## Fase 2 (esboço, plano à parte depois da fase 1)

`scripts/avaliar_chargar_modelo.py` reaproveita `MockCentralTools` de `bench_candidatos_chargar.py` e o corpus de
roteamento: manda a frase a `Conversation` com o modelo escolhido (`--url`, `--modelo`) e confere a ferramenta
chamada, a alegação sem chamada e o tempo. Fora do CI; relatório em `docs/benchmarks/`. Decidir só depois dos
números da fase 1.

## Escolhas minhas (corrijam se discordarem)

- Corpus em JSONL, não em Python, para o dono poder acrescentar linha sem mexer em código.
- O corpus guarda o texto como o dono digitaria (com acento e erros comuns); a normalização é a do próprio código.
- Marca `conhecido` em vez de `xfail` do pytest, para o relatório contar a dívida.
- Estado de `_focus` lido pelo atributo privado, sem criar API pública só para o teste.

## Fica para quem constrói

- Quais ferramentas o catálogo falso expõe (o mínimo para `select_for_message` não falhar).
- Forma exata do relatório e do `--saida`.
- Quantos casos conhecidos aparecem; o plano decide se algum vira correção imediata.
