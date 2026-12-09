# História da Central de IA (atualizada em 12/11/2026)

De onde o projeto veio, qual era o plano original, como nasceu o Chargar e o que ele é hoje.
Datas tiradas do histórico do git e dos handoffs (`docs/historico/`, `docs/handoffs/`).
Cada capítulo fecha com um "gancho de vídeo": uma frase que serve de abertura para um reel da
série sobre o Chargar (projeto `chargar-reels-01` no OpenMontage).

Para o estado técnico de hoje, leia `docs/visao-geral.md`; para pendências, `HANDOFF-estado-atual.md`.

---

## 1. A ideia inicial (antes de 15/10/2026)

O ponto de partida não era um bot. Era uma pergunta de custo: **dá para usar IA todo dia sem
gastar a cota das assinaturas em tarefa que um modelo local resolve?**

O plano original tinha três peças:

| Peça | Papel no plano original |
|---|---|
| **OmniRoute** | Roteador único de modelos: modelos locais (Ollama, depois llama.cpp) e chaves de API pagas por uso, em combos separados |
| **Open WebUI** | Interface de conversa no navegador |
| **Este repositório** | Regras de engenharia e segurança (`AGENTS.md`, skills, pre-commit com Ruff e Gitleaks, CI) |

E uma regra que vale até hoje: **assinaturas (Claude, ChatGPT, Google) só nas ferramentas
oficiais** (Claude Code, Codex CLI, Gemini CLI), nunca reaproveitadas por um roteador.

O primeiro trabalho foi medir. Um benchmark de 8 tarefas Python, 3 rodadas, 3 modelos locais na
RTX 5060 Ti de 16 GB, com corte de 70% de aprovação e 15 tok/s:

- `gpt-oss:20b`: 79% de aprovação, 89 tok/s. Passou.
- `qwen3-coder:30b`: 50%, 52 tok/s. Segunda opção.
- `devstral-small-2`: 37%, 17 tok/s. Descartado.

> Gancho de vídeo: "Antes de criar um assistente, eu medi se a minha placa de vídeo dava conta."

## 2. O esquema original: três papéis (15/10 a 21/10)

O repositório nasceu em 15/10/2026 (`chore: estrutura inicial da central de IA`). A missão
(`docs/missao.md`) separava o trabalho de software em três papéis:

| Papel | Quem | O que faz |
|---|---|---|
| Coordenador | Claude (ou Codex) | Escreve especificação e testes, integra o resultado |
| Executor | Modelo local ou grátis, numa worktree isolada | Escreve o código, sem dados reais |
| Testador | Outro modelo | Revisa o diff e roda os testes |

Em 16/10 o esquema rodou de verdade: o executor local escreveu módulos do próprio projeto
(`read_message`, `effective_model`, `UsageLog`, o montador de contexto) e o coordenador integrou.
A lição registrada na missão: **testes bem escritos não bastam; o código do executor sempre
precisou de revisão.**

No mesmo dia nasceu o primeiro uso real, o **piloto GRU**: uma mensagem vira um lote, o operador
confere, o Playwright preenche o PagTesouro e sai o boleto em PDF. Foi aqui que se firmou a
segunda regra fixa do projeto: **o operador aprova tudo que sai da máquina.**

De 20 a 21/10 vieram o `token-guard` (fiscal de orçamento de tokens), as regras para executores
agênticos e os planos das frentes de benchmark (F3) e do Maestri (F5).

> Gancho de vídeo: "Eu coloquei uma IA cara para mandar e uma IA de graça para trabalhar."

## 3. A virada: de bancada de testes a assistente pessoal (26/10 a 01/11)

A orquestração provou o conceito, mas o uso do dia a dia pedia outra coisa: **falar com a
máquina de qualquer lugar.** Em poucos dias o foco mudou de "delegar código" para "ter um
assistente".

- **26/10:** módulos de WhatsApp e testes de cache KV a 128K.
- **27/10:** canal **Telegram** por polling e um **avatar** por WebSocket.
- **28/10:** o gateway sobe numa VM Oracle pequena (a e2). O bot ainda tinha outro nome.
- **30/10:** o **modo de código MCP** (`search_tools` e `execute_code`): o modelo local escreve um
  pequeno programa que chama as ferramentas, em vez de carregar todas no contexto. Entram Notion
  e Google Agenda, só leitura.
- **01/11:** WhatsApp Cloud API e avatar são **adiados** (falta o CNPJ). O bot migra para uma VM
  maior (a e5) e ganha o nome novo: **Chargar**. Os IPs da infraestrutura saem do git.

O nome do arroba ficou: o BotFather não deixou trocar `@SeuBot`, então o perfil mostra
"Chargar" com o arroba antigo.

> Gancho de vídeo: "O Chargar começou como um teste de custo e virou o meu assistente."

## 4. Como o Chargar ganhou corpo (02/11 a 06/11)

| Data | O que entrou |
|---|---|
| 02/11 | Persona no estilo Jarvis (trata o dono por "senhor" e só oferece o que consegue fazer); memória no Obsidian com busca por significado (RAG) |
| 03/11 | **Ponte do PC**: o Chargar consulta o Claude Code oficial no PC do dono (`/claude`), só leitura e contexto zerado; resposta em **voz** (primeiro TTS local, depois ElevenLabs, por exceção aprovada); equipe de agentes no Maestri |
| 03/11 | `/ligar`: liga o PC por Wake-on-LAN e avisa quando o servidor MCP responde |
| 04/11 | **Vídeo**: `/video` com link do Instagram (baixa, transcreve, descreve quadros, analisa); sessões do Maestri pelo Telegram (Wire) |
| 05/11 | YouTube no `/video`; **modo nuvem** (com o PC desligado, APIs gratuitas assumem a conversa, por exceção aprovada) |

O desenho que se manteve: o **modelo local (Gemma 4 26B no PC) conversa; as ferramentas fazem;
o dono aprova**. Toda escrita (Notion, Obsidian, Google, comandos no PC) passa por um cartão no
Telegram com botão ou 👍.

> Gancho de vídeo: "Antes eram três apps e senha manual. Agora eu falo com o Chargar."

## 5. Amadurecer (07/11 a 12/11)

- **07 e 08/11:** aprovação de escrita só pelo cartão; busca por data de criação e alteração no
  Notion e no Obsidian.
- **09 e 10/11:** Google ampliado (Gmail, Drive, Planilhas, Tarefas, Agenda) com escrita por
  cartão; busca Brave com cota mensal; mensagens seguidas viram um lote só; link de vídeo sem
  `/video`; Whisper (ASR) migra do PC para a e5; o cofre do Obsidian passa a sincronizar pelo
  Syncthing; o Gemma vai para 64K de contexto com cache q8 (43 tok/s contra 23 com f16).
- **11/11:** o primeiro reel da série (`chargar-reels-01`) mostra o caso real: fora de casa,
  ligar o PC pelo Chargar e pegar um arquivo.
- **12/11:** correção do "ASR local indisponível" no vídeo. A transcrição de um reel de 39 s tinha
  2561 caracteres e o cliente recusava acima de 2000, teto pensado para mensagem de voz. O vídeo
  passou a ter teto próprio (8000).

> Gancho de vídeo: "A próxima melhoria: ligar o Chargar com uma palma, por uma placa ESP32."

## 6. O que a Central é hoje

| Antes (15/10) | Hoje (12/11) |
|---|---|
| Roteador de modelos + interface web | Bot no Telegram (Chargar) que roda 24 h numa VM e usa o PC quando ele está ligado |
| Executor local escrevendo código numa worktree | Gemma local conversando e chamando ferramentas por modo de código MCP |
| Nenhum dado pessoal no fluxo | Notion, Obsidian, Google, documentos e GRU, com dado privado tratado como não confiável e escrita só por cartão |
| Uma máquina | PC (GPU, Ponte, MCP `casa`), e5 (Chargar, OmniRoute, MCPs, ASR), e2 (só o trabalhador da GRU) |
| Só texto | Texto, foto, voz de ida e volta, documentos e vídeo |

O que **não** mudou desde o primeiro dia:

1. Modelo caro só onde precisa; local ou grátis no resto.
2. Assinaturas só nas ferramentas oficiais.
3. O dono aprova tudo que sai da máquina.
4. Segredos e IPs fora do git.
5. Toda mudança com teste, e quem escreve não revisa o próprio código.

A orquestração de executores continua no repositório como frente experimental
(`docs/orquestracao.md`), e o Maestri virou a forma de rodar a equipe de agentes que mantém o
projeto.

## 7. Para onde vai

- Autonomia no PC com confirmação (código pronto em 12/11, entra no ar no próximo boot do PC e no deploy da e5): buscar, abrir, copiar, mover e mandar à Lixeira arquivos do
  disco; abrir terminais do Claude, Codex e Antigravity e devolver a resposta ao Telegram
  (design em `docs/specs/2026-11-12-autonomia-pc-design.md`).
- Ferramentas do Google na e5, para funcionarem com o PC desligado.
- Acionamento por palma (ESP32).
- WhatsApp, quando houver CNPJ.

## O nome e o motivo

- **Chargar** junta **Charmander** e **Gengar**, dois Pokémon.
- O motivo, nas palavras do dono: ter um agente para si.
