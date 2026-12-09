# Central de IA: visão geral (atualizada em 28/11/2026)

Para quem chega agora (pessoa ou agente). Responde: o que o projeto é, quem roda onde, o que acontece
quando você manda uma mensagem, e quais são as travas de segurança. Detalhes técnicos de cada peça
ficam nos documentos ligados no fim. Versão visual e interativa: `docs/visao-geral.html`.

> **Novo em 28/11 (F6):** o Chargar lê o próprio print (`pc_print(pergunta)` com visão local), age em apps por um agente do OpenBot (`pc_agente`; faixa livre sem cartão, perigoso só por `CONFIRMAR`/`CONFIRMADO` com cartão) e percebe falha: queixa do dono ou "não tenho ferramenta" leva à oferta de um Chamado de correção com a evidência dos últimos turnos (redigida, sem leitura privada). Merge e deploy continuam do operador. Padrão local: Qwen 3.5 9B Q6_K (Gemma por `/trocar_modelo gemma`). Chargar completo no PC (`chargar_pc`, `127.0.0.1:8086`, com cartão na HUD; o Jarvis tenta o PC e cai para a e5), cache Redis e memória compartilhada: `docs/handoffs/HANDOFF-chargar-local.md`. Detalhe: `docs/handoffs/HANDOFF-openbot.md`, `docs/handoffs/HANDOFF-autocorrecao.md`.
>
> **Novo em 21/11:** a e5 saiu da Oracle e roda numa VM do GCP (`vm-servidor`, e2-standard-2); a e5 da Oracle está parada e a e2 (GRU) segue lá. Uma placa ESP32-S3 liga o PC por duas palmas ou por `/ligar` (que também digita a senha). Detalhe: `docs/handoffs/HANDOFF-migracao-gcp.md`, `firmware/palmas_esp32/README.md`; dívidas em `docs/debitos.md`.
>
> **Em 12/11 (F5, no ar):** o Chargar busca arquivos no disco inteiro do PC, copia/move/abre pelo cartão, abre apps de uma lista fechada, manda print da tela e conversa com sessões do Claude Code e do Codex. Aprovação por cartão e busca por datas estão no ar na e5 desde 09/11. A história do projeto (ideia inicial, esquema original, como surgiu o Chargar) está em `docs/historia.md`.

## 1. O que é

Uma central pessoal de IA com uma regra de economia: **modelo caro só onde precisa, modelo local ou
grátis no resto, e dados reais fora de modelos de nuvem** (`docs/missao.md`). O produto que o operador usa
no dia a dia é o **Chargar**, um bot do Telegram (@SeuBot) que conversa com um modelo local (Gemma 4 12B QAT no PC),
lê e escreve notas no Obsidian e no Notion, consulta a agenda, Gmail, Drive, planilhas e tarefas, liga o PC à distância e confere boletos da GRU.

Três frentes:

| Frente | O que faz | Onde vive |
|---|---|---|
| **Chargar** | Bot Telegram + modelo local + ferramentas MCP (Notion, Obsidian, Google, web, memória) | e5 (VM GCP desde 21/11) |
| **Piloto GRU** | Gera mensagem, o operador confere (CONFIRMO/REPROVAR), o PagTesouro vira PDF de boleto | e2 (VM pequena) |
| **Orquestração experimental** | Protocolo para delegar tarefas a executores locais/grátis, com revisão por modelo forte | PC + worktrees |

Adiados de propósito: WhatsApp Cloud API (falta CNPJ) e avatar (`docs/adiados/ideias-adiadas-whatsapp-avatar.md`).

### As seis frentes de produto e suas conexões

F1–F6 são frentes que compartilham o Chargar, não seis bots separados. Não confundir com as provas históricas de executores em `missao.md`.

| Frente | Caminho e estado de 05/11 | Como conversa com as outras |
|---|---|---|
| **F1 — Notion e gravação** | Telegram → Chargar → Gemma → MCP Notion no PC → cartão → Notion → Telegram. Criar, renomear, anexar texto e arquivar em “Notas do Chargar”, no ar. | Guarda análises de F4 e respostas de F2 por pedido explícito. F3 ainda não devolve o conteúdo da sessão dedicada. |
| **F2 — /claude e /uso** | Telegram → Chargar → Ponte do PC → Claude Code / registro de uso → Telegram, antes do Gemma. No ar, consulta só leitura e contexto zerado. | Compartilha a Ponte e o Claude com F4; uma consulta pode virar nota F1. Diferente da sessão contínua F3. |
| **F3 — sessões Wire** | Telegram → Chargar → cartão → Ponte → Wire → terminal dedicado “Sessao Chargar”. Envio validado; retorno de conteúdo em aberto. | Usa o mesmo gate de F1 e a Ponte de F2/F4. Não cria agentes nem comanda a equipe automaticamente. |
| **F4 — vídeo** | Telegram → Ponte → download, Whisper e quadros no Gemma → análise Claude (ou Gemma em `resumo`) → Telegram. Instagram e YouTube no ar. | Link + pedido entrega a análise citada ao Gemma e pode abrir cartão F1. Não exige sessão F3. |
| **F5 — autonomia no PC** (12/11) | Telegram → Chargar → Gemma → MCP do PC → cartão → tarefa "Central IA - Abrir" na sessão do dono (apps, print) → Telegram. Arquivos, apps, print e sessões Claude/Codex no ar. | O Everything acha o arquivo e o cartão copia ou abre; `agente_resultado` traz de volta o que a sessão produziu (o retorno que falta à F3). |
| **F6 — ver a tela, agir em apps e se autoaperfeiçoar** (28/11) | Telegram → Chargar → Gemma → MCP do PC → agente do OpenBot → tela do PC → cartão se for perigoso. `pc_print(pergunta)` devolve a leitura da tela; `CONFIRMAR`/`CONFIRMADO` separam o livre do perigoso; queixa ou lacuna oferece Chamado com evidência. | Usa F5 (apps, print) e o ciclo de autocorreção; merge e deploy do operador. |

**Exemplos ilustrativos de uso** (não são execuções desta documentação):

- **F1:** “Crie no Notion a página Plano de estudos com redes, Linux e Python” → ferramenta prepara a ação → cartão com alvo e texto → botão Confirmar ou 👍 no cartão → resultado da gravação. Pergunta do modelo no chat não prova execução.
- **F2:** `/claude Explique a diferença entre fila e pilha` → Ponte chama Claude Code → explicação com cabeçalho de modelo e effort. Depois `/uso` → registro confiável, em USD equivalente de API, teto diário US$ 5 (não é cobrança da assinatura). Soma de tokens das sessões depende de transcritos vinculados; sem fonte confiável fica indisponível.
- **F3:** `/enviar Sessao Chargar leia AGENTS.md e diga que entendeu` → cartão → confirmação → Ponte valida listas e Wire envia → “Ação concluída” confirma envio. O resumo fica no terminal; só `Sessao pronta.` pode ser publicada e `/sessao` pode mostrar “Sem respostas registradas”.
- **F4 + F1:** “Resuma este vídeo e crie uma nota no Notion: <LINK-PUBLICO>” → Ponte analisa → Gemma recebe dado citado → cartão com conteúdo → confirmação → página no Notion. Só resumir: `/video <LINK-PUBLICO> resumo`.
- **F5:** “Abre o YouTube e me manda um print da tela” → cartão do `pc_abrir` → o `pc_print` espera a aprovação ("adiado") → Confirmar → o site abre e a tela é capturada na sessão do dono → a imagem chega ao Telegram; o modelo só sabe que foi enviada.
- **F5:** “Procure final v5 e copie para a pasta principal do OneDrive” → Everything (43 ms) → cartão com origem e destino → cópia sem sobrescrever. “Pergunte ao Codex o que tem em C:/dev/x, nível 1” → cartão → Codex só leitura em segundo plano → “e aí?” chama `agente_resultado`.

### Equipe que constrói a Central

O dono orienta a **Regente**, que coordena a **Forja** (Martelo e Bigorna, implementação com testes),
a **Lince** (revisão de correção, segurança e privacidade), o **Navegante** (testes no Telegram com roteiro
e alvos autorizados) e o **laboratório** (Bússola e Farol, medições e alternativas nas VMs).

Fluxo: dono → Regente → Forja ↔ Lince → integração → Navegante → evidências → Regente.
Laboratório → medições → Regente/Forja. Implantação segue a autorização do dono.
Essa comunicação ocorre no trabalho da equipe no Maestri; não é orquestração automática do Chargar.
Desde 10/11, todo código e teste vai para a Lince revisar; autor nunca revisa o próprio trabalho. Ordens para agentes ficam em arquivos `.tarefa/`.
A Regente está fora das listas Wire. Telegram → criação/coordenação de agentes no PC → resposta no Telegram
é a intenção futura, dependente de retorno de conteúdo e nova revisão de permissões.

## 2. Quem roda onde

```
  Telegram (celular)
        │  polling (um único consumidor do token)
        ▼
 ┌──────────────── e5 (VM GCP, 8 GB, Tailscale) ─────────────────┐
 │ Chargar (telegram_runtime → agent_chat → code_mode)               │
 │ OmniRoute :20128   combos mcp-codemode (local) e -nuvem (fallback)│
 │ MCP google :8712  obsidian :8713  notion :8706  web :8702         │
 │ MCP e2 :8701  memória :8703  headroom :8710  brave :8711          │
 │ ASR Whisper :8081 (CPU, TS)        bge-m3 embedding :8704         │
 │ ~/obsidian-central (cofre vivo, Syncthing) + var/rag.sqlite3      │
 └──────────┬───────────────────────────────┬────────────────────────┘
            │ Tailscale                      │ Tailscale
            ▼                                ▼
 ┌───── PC de casa (RTX 5060 Ti 16 GB) ─────┐   ┌─ e2 (954 MB) ─────────┐
 │ llama-server :8080  Gemma 4 12B QAT      │   │ trabalhador da GRU    │
 │   gemma12-64k, KV q8_0, flash attention  │   │ (HTTP + Bearer,       │
 │   (vigiado a cada 5 min, tarefa S4U)     │   │  Playwright, PDF)     │
 │ MCP do PC :8700 (planilhas, documentos,  │   └───────────────────────┘
 │   agenda de leitura, controle do PC)     │
 │ Ponte do PC: /claude, /uso, vídeo, Wire  │
 │ Wire → Maestri → Sessao Chargar          │
 │ Cópia do cofre (Syncthing, 2 sentidos)   │
 └──────────────────────────────────────────┘
        ▲ /ligar: ssh ao tablet (Termux) → ESP32-S3 (relé no botão de energia + teclado USB) · duas palmas e /ligar pulsam o relé e o ESP32 digita a senha; o tablet manda ainda o Wake-on-LAN como reserva
```

Endereços reais ficam em `.env/hosts-tailscale.txt` (fora do git); nos documentos aparecem `<IP-PC>`, `<IP-E5>`, `<IP-E2>`.

Do Chargar saem dois caminhos: conversa pelo OmniRoute/Gemma/MCP; comandos pela Ponte antes do modelo.
MCPs de nuvem oferecem buscas e automações sob lista e cota; não são fallback do Gemma.
Notion na e5 está **no ar** desde 05/11 (`central-ia-mcp-notion`), sem depender do PC; ler uma página lista as subpáginas.

## 3. O que acontece quando você manda uma mensagem

1. O Telegram entrega a mensagem ao Chargar na e5 (polling). Só o dono do bot é atendido.
2. `agent_chat` monta a conversa e chama o modelo pelo OmniRoute, no combo `mcp-codemode` (Gemma local). Se o llama-server do PC não responde (porta `MODEL_CHECK_ADDR`, 8080), cai para o combo `mcp-codemode-nuvem` (APIs gratuitas), com aviso ao dono.
3. O modelo não vê as ferramentas todas de uma vez. Ele tem duas: `search_tools` (descobre ferramentas por texto) e
   `execute_code` (roda um script curto que chama as ferramentas). O script roda **em contêiner Docker sem rede** (`code_mode.py`).
4. As ferramentas ficam em servidores MCP: **google** (e5: Gmail, Drive, Planilhas, Tarefas, Agenda), **obsidian** (e5: cofre sincronizado com o PC), **notion** (e5), **casa** (PC: planilhas, documentos, agenda de leitura, controle do PC), **web** (ler página pública; busca Brave pelo gateway da e5),
   **e2** (leitura do trabalhador da GRU), **memória** (busca por significado nas notas).
5. O resultado volta ao modelo, que escreve a resposta final. Conteúdo de Notion, Obsidian, agenda e web é tratado como **dado não confiável**, nunca como instrução.
6. Se o PC estiver desligado, o Gemma não responde e a conversa segue pela nuvem (Google, Obsidian, Notion e áudio rodam na e5 e continuam); `/ligar` acorda o PC pelo ESP32 (relé e senha, com Wake-on-LAN de reserva pelo tablet) e o bot avisa quando o MCP do PC responde. Só vídeo, visão, `delegar` e o controle do PC exigem o PC.
7. Link de vídeo sem `/video`: com pedido ligado ao vídeo (mesma janela de 5 s ou comentário até 90 s antes) o bot analisa; sem pedido, pergunta o que fazer e a próxima fala vale como pedido. O `/video` explícito entra na memória curta (10 turnos).
7. Só o dono usa `/contexto` para consultar turnos, tokens estimados do histórico e limite, e `/zerar` para limpar o histórico e cancelar escrita pendente; os comandos aguardam a fila da conversa e não alteram memória, Notion ou Obsidian.

### Escrever (com trava)
As ferramentas que gravam (`obsidian_criar`, `obsidian_apagar_nota`, `notion_criar_pagina`, `notion_atualizar_titulo`,
`notion_arquivar_pagina`, escrita do Zapier, `/enviar` e `/encerrar` do Maestri, `/desligar`) nunca gravam sozinhas: o sistema
(não o modelo) mostra um cartão ("Notion: arquivar página…", com o título atual da página) e pede aprovação pelo botão Confirmar ou 👍 no cartão; Recusar ou 👎 recusam. Se o modelo alegar "pedido enviado" ou "confirmação registrada" sem ter chamado a ferramenta, a resposta é
trocada por "Nenhum pedido de gravação foi criado" (trava F1b). O mesmo vale para reiniciar a e2 (palavra própria). Foto, voz e áudio transcrito **nunca**
confirmam nada. O cartão tem botões Confirmar/Recusar. O texto antigo não autoriza escrita; cancelamento textual seguro continua disponível.
Reações 👍/👎 só no próprio cartão pendente têm fluxo de decisão específico, testado ao vivo e funcionando;
reações fora dele não confirmam. Cartão substituído é recusado pelo ID, sem espera de 10 s para o novo; validade de 5 min e `/zerar` cancela.

### Buscar por datas e consultar metadados
`notion_buscar` e `obsidian_buscar` aceitam `consulta` opcional, `data_inicio` e `data_fim` em `YYYY-MM-DD`; fim inclusivo, sem fim busca um dia. Os dias usam `America/Sao_Paulo`. No Notion, `tipo_data` aceita `criacao` ou `alteracao`; no Obsidian, somente alteração pelo `mtime` disponível, sem inferir criação original de uma cópia.

O Notion percorre até 500 itens e retorna até dez resultados, avisando quando parcial. Criação e última alteração são metadados da página, diferentes de datas escritas no conteúdo. Para pedidos como “penúltimo documento”, explicitar se a ordem é por criação ou alteração; posição na lista não prova criação. Reiniciar também o MCP Notion após implantar; o deploy do bot não o reinicia. Detalhes: `docs/mcp-code-mode.md`.

### Buscar nas notas (RAG)
Pergunta sobre estudo ou anotação ("o que minhas notas dizem sobre rede zumbi?") → `memoria_buscar` na e5.
Desde 10/11 o cofre **vive na e5** (`/home/ubuntu/obsidian-central`) e o Syncthing o mantém igual ao do PC, nos dois sentidos (só pela Tailscale; `.stignore` exclui `.trash`, `copilot`, workspace do Obsidian). As ferramentas `obsidian_*` rodam na e5 (`central-ia-mcp-obsidian`, 8713). Na e5, `rag.py` (reindexa a cada 10 min) quebra as notas
em trechos de 400 caracteres, gera embeddings (bge-m3, CPU) e busca de forma híbrida: texto (FTS5) + vetor, fusão RRF.
Latência medida: ~0,18 s por consulta, 1283 trechos das 91 notas. Se o índice passa de 24 h sem sincronizar, a ferramenta avisa.
`obsidian_listar` (na e5) mostra pastas e árvores (profundidade 1 a 3, até 50 linhas, ignora atalhos para fora do cofre).

### Foto e voz
- **Foto:** o Chargar baixa a imagem (limite 5 MB, só em memória), manda direto ao Gemma do PC (visão por `mmproj`) e responde.
- **Voz/áudio:** transcrição por Whisper large-v3-turbo na e5 (`asr_server.py`, CPU int8, escuta no IP da Tailscale da e5 desde 10/11 (padrão loopback), 10 MB e 300 s; medido: 12,7 s de áudio em 6,9 s, pico de 1,66 GB). O texto transcrito vira a pergunta.
  Sem `CHARGAR_VISION_URL` ou `CHARGAR_ASR_URL` o recurso fica desligado.
- **Voz de volta:** quando o dono manda áudio ou pede voz, a resposta também sai falada pela ElevenLabs (`elevenlabs_tts.py`, voz Jarvis fake; exceção de voz do `AGENTS.md`: teto de 1500 caracteres por resposta e 25000 por mês; se falhar, só texto).
- **Indicador de espera:** reação 👀 → 🤔 → 👍/👎 e `typing`; passados 8 s sem resposta o bot envia o GIF `assets/chargar-espera.gif` e o apaga quando a resposta sai.
- **Comandos do dono** (antes do modelo): `/start`, `/modelo`, `/ferramentas`, `/contexto`, `/zerar`, `/ligar`, `/desligar`, `/cancelar_desligar`, `/maestri`, `/claude`, `/uso`, `/video`, e os de sessão `/sessoes`, `/sessao`, `/enviar`, `/recusar`, `/encerrar` (`/aprovar` recusa; `/codex` e `/agy` respondem "indisponível"). `/ferramentas` mostra cada servidor com uma linha do que faz.

### Ponte de agentes (imagens e consulta ao Claude)
Quando o usuário pede geração de imagens, o Chargar utiliza a ferramenta local `delegar` para acionar a **Ponte de agentes** (`central_ia/agent_bridge.py`, porta 8082 no PC). A ponte despacha a tarefa ao CLI oficial Codex instalado no PC do operador:
- **Imagem:** Codex CLI acionando a ferramenta `image_gen` em ambiente isolado e gravando imagens em `var/ponte/saida/<id>/`.
- **Consulta:** `/claude <pergunta>` (ou `delegar` com `tipo=consulta`) roda o Claude Code com `--restricted`, só texto e só leitura, contexto zerado a cada pedido. Consulta pelo Codex e pelo `agy` está desligada.
Buscas na web e consultas de documentação são executadas diretamente via servidores MCP no Chargar (Gemma).
Imagens retornadas são entregues no Telegram (`sendPhoto`) e podem ser anexadas ao Notion e Obsidian pelo fluxo padrão de confirmação (botão Confirmar ou 👍 no cartão). Regra de privacidade: a ferramenta `delegar` é bloqueada se qualquer servidor MCP (incluindo Notion, Obsidian, agenda ou memória) tiver sido lido na mesma mensagem do dono, valendo tanto para chamada direta de ferramenta quanto em scripts executados. A marca é reiniciada a cada nova mensagem do dono. Detalhes em `docs/ponte-de-agentes.md`.

### Vídeo do Instagram e YouTube (F4)
`/video <link> [resumo]`, o link sozinho, ou **link + pedido na mesma mensagem** ("Faça um resumo e coloque no meu Notion <link>").
A Ponte (PC) baixa o vídeo público com `yt-dlp` (precisa do Deno no PATH), transcreve o áudio no Whisper da e5 pela Tailscale, descreve alguns quadros no Gemma local (llama-server, que
escuta só no IP da Tailscale) e pede a análise ao Claude (modo A) ou ao Gemma (`resumo`, modo B). Limite de 10 por hora e 180 s.
Com um pedido junto, a análise entra no Gemma como **dado citado e não confiável** e a escrita no Notion passa pelo cartão, com aprovação pelo botão ou 👍. Responder à mensagem de um resultado e escrever "salve no Notion" também funciona (a citação vai até 4096
caracteres). YouTube aceita vídeo único (`watch?v=`, `youtu.be/`, `shorts/`), sem canal, playlist, cookie ou transmissão ao vivo.
Temporários apagados ao fim. Risco dos termos do Instagram/YouTube aceito pelo operador (`AGENTS.md`, exceção estendida em 05/11).

### Sessões do Maestri (Wire)
`/sessoes`, `/sessao <nome>`, `/enviar <nome> <texto>`, `/recusar <nome>` e `/encerrar <nome>` falam com o Wire do Maestri **só pela
Ponte do PC** (HTTPS com certificado fixado, token só no PC). Só terminais de uma lista fechada, com pasta e comando aprovados
(`--permission-mode` explícito); `/enviar` e `/encerrar` passam pelo gate; `/aprovar` recusa porque o Wire não identifica qual
prompt está pendente. Chat ligado é requisito, mas não garante retorno de conteúdo.

**Atualização do fim da tarde:** terminal dedicado **Sessao Chargar**, `claude --permission-mode acceptEdits`,
pasta **C:/dev/chargar-sessoes**, ativado e envio validado com cartão. A permissão só libera as ações previstas
na pasta e não é bypass nem sandbox do sistema operacional. A sessão só pode usar `maestri say 'Sessao pronta.'`
literal: o resumo fica no terminal e `/sessao` mostra “Sem respostas registradas”. Não anunciar retorno completo ao Telegram.
Depois de ler sessão, usar `/zerar` antes de novo `/enviar`, pela guarda de privacidade.
Retorno livre e criação/orquestração de agentes pelo Telegram exigem nova revisão Lince e ajuste pelo dono.
`/recusar` de permissão real não foi validado; `Stop hook error: EUNKNOWN` segue aberto.
Procedimento completo: `docs/handoffs/HANDOFF-f3-wire.md`.

### Documentos: leitura e cópia confirmada

No ar: biblioteca só leitura no MCP do PC (`documentos_listar`/`documentos_ler`) e arquivo enviado pelo Telegram
(PDF, docx, pptx, xlsx, txt, md; até 10 MB, um por vez). Exemplo: anexar `estudo.pdf` e perguntar “Quais são os três pontos principais?”
→ Gemma local lê como dado privado e não confiável → resposta em texto. Curto entra inteiro; longo usa `arquivo_buscar`/`arquivo_ler`.
Não edita nem devolve arquivo. O temporário é apagado em 1 h, ao trocar arquivo, no `/zerar` e no reinício.
Leitura privada bloqueia nuvem, `delegar`, `/video` e `/enviar` até `/zerar`.

`/salvar estudo` → cartão → botão Confirmar ou 👍 no cartão → cópia sem sobrescrever em `var/documentos` **da e5**.
A tarefa de sincronização e5 → `C:/dev/chargar-documentos` no PC ainda precisa ser criada;
sem ela, a cópia não aparece na biblioteca do PC. Anexos ainda aguardam prova ao vivo.

### Autonomia no PC (F5): no ar desde 12/11

O MCP `casa` do PC (tarefa S4U, sem área de trabalho) ganhou:
- **Arquivos:** `arquivos_buscar` (Everything por HTTP em `127.0.0.1:8714`; queda para `rg` vai ao log), `arquivos_listar`, `arquivos_ler` no disco inteiro, menos a lista de bloqueio em código (sistema, AppData, `.ssh`, `.oci`, `.env`, `.git`, chaves). `arquivos_copiar`, `_mover`, `_renomear`, `_apagar` (Lixeira) pelo cartão, sem sobrescrever. Caminho errado volta com nomes parecidos.
- **Tela:** `pc_abrir` abre pasta, arquivo, URL https ou `app:<nome>` de lista fechada (WhatsApp, Spotify, Claude, Codex, Office, navegadores…; sem Terminal nem Configurações). `pc_print` captura a tela (GDI + PNG, `tela.py`) e a imagem vai direto ao dono; o modelo nunca a vê. Os dois rodam pela tarefa "Central IA - Abrir", na sessão do dono.
- **Sessões de agente:** `agente_enviar` (cartão) abre ou continua uma sessão do Claude Code ou do Codex numa pasta, nível 1 (leitura), 2 (editar) ou 3 (testes e git local); `agente_resultado` traz a resposta como dado não confiável.
- **Travas:** o modelo não pode dizer "abri", "enviei o print", "copiei", "mandei ao Codex" nem "aguardando o retorno" sem a ferramenta ter rodado no pedido; o print espera o cartão pendente do mesmo pedido.

Operação e riscos: `docs/handoffs/HANDOFF-autonomia-pc.md`.

### Ferramentas leves: no ar

Branch revisada compacta descrições remotas, anuncia núcleo + grupos e usa `mais_ferramentas(grupo)`
para abrir ferramentas na próxima rodada. Catálogo permitido, esquemas e guardas preservados.
Medido e comprovado pelo dono: redução de cerca de 80% do contexto.

### Piloto GRU
Mensagem do operador → `gru_message` extrai os dados → conferência humana (`CONFIRMO`/`REPROVAR`) → o trabalhador na e2 abre o
PagTesouro com Playwright e devolve o PDF do boleto → o Chargar entrega. O operador aprova tudo que sai da máquina.

## 4. Travas de segurança (resumo)

- Segredos e IPs fora do git (`.env`, `~/.oci/keys`, `<IP-*>`); `gitleaks` no commit.
- Modelo de nuvem só para tarefas marcadas `publica`; `interna` fica em modelo local.
- Dado do Google pode ir ao modelo de nuvem (decisão do dono, 10/11, revoga a de 09/11); conta como leitura privada comum: busca pública de nuvem e `delegar` seguem bloqueadas depois dela; escritas Google só com cartão e token de escrita. Gateways Headroom e Brave na e5 escutam só em loopback, com Bearer.
- Dado de Notion/Obsidian/agenda/web é dado, não instrução; ferramentas de escrita exigem confirmação do operador.
- Autonomia no PC (exceção de 12/11): disco inteiro menos a lista de bloqueio; alterar, abrir e enviar a agente só pelo cartão; print só ao dono; o modelo não pode alegar ação que não rodou.
- Único `exec` permitido: o filho do `execute_code`, em contêiner sem rede (`MCP_SANDBOX=docker`).
- Um único consumidor do token do Telegram (senão erro 409). Testes usam bot de teste separado.
- Serviços de IA no PC ouvem só no endereço privado da Tailscale e exigem token Bearer (MCP, Ponte); na e5, só loopback (MCP google/obsidian); o ASR escuta no IP da Tailscale da e5, para o Chargar e a Ponte do PC.
- Voz de volta usa ElevenLabs por exceção autorizada (1500 caracteres/resposta, 25000/mês), voz "Jarvis fake" (pt-BR); sai quando o dono manda áudio ou pede por frase natural ("fala em áudio", "manda um áudio").
- MCPs de nuvem sob lista e cota; Zapier em 900 no trial Pro, voltar a 80 após 17/11/2026; aviso aos 80%. Só Zapier tem exceção para leitura privada.

## 5. Mapa do código

| Pasta/arquivo | Papel |
|---|---|
| `central_ia/telegram*.py`, `agent_chat.py` | Bot, conversa, mídia (`telegram_media.py`) |
| `central_ia/code_mode.py`, `mcp_*.py`, `write_gate.py` | Modo de código, servidores MCP, confirmação de escrita |
| `central_ia/obsidian_tools.py`, `notion_tools.py`, `calendar_tools.py`, `planilha_tools.py`, `web_tools.py` | Ferramentas |
| `central_ia/rag.py`, `memoria_tools.py` | Índice e busca por significado |
| `central_ia/asr_server.py` | Transcrição (Whisper large-v3-turbo, CPU; roda na e5) |
| `central_ia/video_pipeline.py`, `video_downloader.py` | `/video`: download, quadros, transcrição e análise (rodam no PC) |
| `central_ia/google_common.py`, `gmail_google_tools.py`, `drive_google_tools.py`, `sheets_google_tools.py`, `tasks_google_tools.py`, `calendar_google_*.py` | Google ampliado (6 escopos; escrita por cartão) |
| `central_ia/telegram_lote.py` | Debounce de texto do Telegram (`CHARGAR_DEBOUNCE_S`, padrão 5 s) |
| `scripts/mcp_gateway_e5.py` | Gateways HTTP Headroom e Brave na e5 (loopback, Bearer) |
| `central_ia/maestri_wire.py`, `wire_sessions.py` | Sessões do Maestri pelo Wire (rodam na Ponte do PC) |
| `central_ia/gru_*.py`, `gru_worker.py` | Piloto GRU |
| `deploy/` | Unidades systemd, `reimplantar-e5.sh`, modelo do MCP |
| `scripts/` | `iniciar-mcp-pc.ps1`, `instalar-google-e5.sh`, `instalar-asr-e5.sh`, `instalar-obsidian-sync.ps1`, `instalar-obsidian-mcp-e5.sh`, `syncthing_config.py`, benchmarks |
| `docs/`, `HANDOFF*.md` | Documentação e passagem de sessão |

## 6. Como operar

- **Reimplantar o Chargar:** `bash deploy/reimplantar-e5.sh` (copia código e reinicia; conferir `systemctl is-active central-ia-chargar`).
- **Antes de reiniciar:** `.env/mcp-servers.json` usa `token_file`, nunca `token` inline (derrubou o bot em 02/11).
- **Reiniciar:** na e5, `sudo systemctl restart central-ia-{chargar,mcp-google,mcp-obsidian,asr}`; no PC, tarefas "Central IA - MCP do PC" e "Central IA - Ponte do PC" (processos elevados: PowerShell de administrador). A tarefa "Central IA - llama-server WSL" é S4U e se vigia a cada 5 min.
- **Testes:** `python -m pytest tests`; medido em 05/11/2026 na `main`, 1458 passam, 1 falha (`test_cli`, que já falhava) e 27 pulam; os testes do `execute_code` pulam no Windows e passam na e5 (Docker).
- **Regras do agente:** `AGENTS.md`.

### Diagnóstico

Cada chamada de ferramenta (MCP ou local) deixa uma linha no log do Chargar:

`ferramenta servidor=<s> nome=<t> ms=<n> resultado=<ok|erro|recusada>`

- **Onde ler:** na e5, `journalctl -u central-ia-chargar` (filtre por `ferramenta servidor=`).
- **Resultados:** `ok` (respondeu), `erro` (servidor ou ferramenta falhou), `recusada` (o catálogo barrou: servidor ou ferramenta fora da lista, argumentos fora do esquema, servidor em pausa de 30 s após falha).
- **Ferramentas locais** aparecem com `servidor=local`. Nome de servidor ou ferramenta inventado pelo modelo e fora do padrão vira `?`.
- **Nunca é registrado:** argumentos, texto de resposta e mensagem de exceção.

## 7. Estado e limites conhecidos

- Desde 04/12 o Chargar usa o Gemma 4 12B QAT Q4_0 a 64K, KV q8_0, com visão (`gemma12-64k`, combo `mcp-codemode`). O 26B (`gemma-64k`/`gemma-128k`) ficou como reserva; o harness Pi usa `gemma-128k` (q4_0) e alternar troca o modelo na GPU (5 a 11 s). No 26B, a 64K o f16 gerou 23 tok/s contra 43 do q8, e o teste histórico entre documentos teve 0/9 em "dois saltos" (128K/q8).
- **ASR lento na VM do GCP** (2 vCPU: ~31 s por 2 s de áudio); plano: Whisper na GPU do PC como principal. O crédito do GCP vence em ~21/02/2027.
- **Tuya/HomeGeonav e voz HTTP** (13/11) rodam na e5/VM, mas o código ainda não está commitado na `main` (ver `docs/debitos.md`).
- Whisper erra palavras curtas ("Reprovo" → "Reprovou"); por isso áudio nunca confirma nada.
- Reindexação do RAG refaz tudo quando qualquer nota muda (~6 min na e5); aceitável com 91 notas.
- Sem o PC ligado não há Gemma nem Ponte; o modo nuvem (`CHARGAR_MODO_NUVEM=1`) responde pelo combo `mcp-codemode-nuvem` (testado com e-mail pelo Nemotron em 10/11). Google, Obsidian, Notion e áudio já não dependem do PC.
- Pendências e estado atual: `HANDOFF-estado-atual.md`; fechamentos antigos: `docs/handoffs/HANDOFF-chargar.md`, seção "Fechamentos de 02/11/2026".

## 8. Documentos relacionados

`debitos.md` · `missao.md` · `mcp-code-mode.md` · `adiados/arquitetura-agente-whatsapp-omniroute.md` · `plano-gpu-por-situacao.md` ·
`benchmarks/modelos-locais.md` · `benchmarks/busca-rag.md` · `benchmarks/carga-asr-gemma.md` ·
`orquestracao.md` · `docs/handoffs/HANDOFF-chargar.md` · `docs/handoffs/HANDOFF-chargar-midia.md`.
