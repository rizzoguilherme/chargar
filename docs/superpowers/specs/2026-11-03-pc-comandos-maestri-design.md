# Comandos do PC e Maestri pelo Chargar — design (03/11/2026)

## Intenção
O operador liga o PC pelo Telegram (`/ligar`) e quer, pelo mesmo canal, desligá-lo, abrir o Maestri e arquivar o que
o Chargar criou por engano. Depois do `/ligar`, o Maestri deve estar de pé com um Claude, um Codex e um
Antigravity prontos para uso manual, com as assinaturas que ele já paga.

## Metas
1. Corrigir por que o bot **pergunta em vez de chamar a ferramenta** (prints de 03/11 10:47–10:49: pediu "ID do pai" do
   Notion e "qual aplicativo do Zapier"; o log mostra `rodadas=1 ferramentas=0.0 s`, ou seja, nenhuma chamada).
2. Ferramentas de **arquivar** (Notion) e **apagar para a lixeira** (Obsidian), sempre com `CONFIRMO ESCRITA`.
3. `/desligar` (com confirmação e janela de 60 s para cancelar) e `/maestri` (abre o Maestri).
4. Maestri abre sozinho no logon e os três agentes ficam disponíveis.

## Fora do escopo (estacionado, cada um com spec próprio depois)
- **Chargar chamar Claude/Codex/Antigravity** (ponte ampliada para além de imagem). Padrão sugerido: headless pela ponte
  (porta 8082), resultado no Telegram, perfil só leitura. A alternativa, escrever nos terminais vivos do Maestri, exige
  uma ponte no PC (o CLI `maestri` só funciona dentro do Maestri) e o Maestri aberto. Decisão do operador pendente.
- Astra adiadas: voz de volta, navegador, receber reações.
- **Indicador de trabalho uniforme** (ideia do operador, 03/11): hoje só o texto tem "Pensando…"; foto e áudio não têm.
  Direção: `sendChatAction` (digitando/enviando foto) em todos os tipos, reação que muda por etapa (👀 recebido →
  🤔 trabalhando → 👍 pronto) e, só em resposta longa, um GIF da persona enviado sem som e apagado ao responder.
- Apagar de vez (sem lixeira) e qualquer apagar em Notion fora de "Notas do Chargar".

## Antimetas
- O modelo nunca escolhe argumentos de desligar/abrir (comandos fixos, sem texto do modelo).
- Nada disso roda sem o dono: só `owner_id`, como os demais comandos.
- Maestri **não** pode subir elevado (o `maestri debug` aponta "elevation mismatch" entre o app elevado e o CLI comum).

## Decisões (minhas, a conferir)
- `/desligar`: ferramenta `pc_desligar` no MCP do PC roda `shutdown /s /t 60`; `pc_cancelar_desligamento` roda
  `shutdown /a` (sem confirmação). A confirmação reaproveita o `write_gate` (o nome `pc_desligar` entra na regra
  `_WRITE_NAME`, junto de `arquivar`, que hoje **não** está nela). O texto da confirmação avisa que agentes em andamento morrem.
- `/maestri`: ferramenta `maestri_abrir` roda `schtasks /run /tn "Central IA - Maestri"`; a tarefa é a mesma do logon,
  nível limitado (não elevado). Se já houver processo `Maestri`, responde "já aberto". Sem confirmação, com intervalo.
- Notion: `notion_arquivar_pagina` só arquiva página cujo pai é `NOTION_DEFAULT_PARENT_ID` (reversível no Notion).
- Obsidian: `obsidian_apagar_nota` move para `_lixeira/AAAA-MM-DD/` dentro do cofre; só `.md`, sem sair do cofre.
- Correção do "pergunta em vez de chamar": a descrição de `notion_criar_pagina` hoje diz "(id do pai)" e induz a
  pergunta; o pai é fixo no servidor. Mais uma linha no prompt do sistema: não pedir ao dono o que `search_tools` descobre.
- Commits direto na `main`, sem push; revisão da Lince (Codex) antes de dar pronto.

## Deixado ao construtor
- Se o Maestri, ao abrir, já restaura o workspace e os terminais sozinho (então nada de partitura), ou se é preciso
  `maestri partitura insert`. Descobrir, documentar e escolher o caminho mais simples.
- Nome exato dos comandos de cancelar no Telegram.

## Critério de pronto
Testes novos verdes (`pytest`, `ruff check`, `pre-commit`), revisão da Lince sem P1/P2, e teste ao vivo do operador:
página nova cai em "Notas do Chargar" sem perguntar pai; `/desligar` → confirma → PC desliga (e cancela se pedido);
`/maestri` abre; reinício do PC abre o Maestri com os três agentes.
