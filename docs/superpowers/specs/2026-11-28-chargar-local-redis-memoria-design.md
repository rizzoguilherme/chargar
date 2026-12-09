# Design: Chargar Local no PC, Redis e Memória Compartilhada (PC ↔ e5)

**Data:** 2026-11-28  
**Status:** Aprovado pelo operador (brainstorming concluído)

## 1. Intenção e Porquê

Hoje, comandos de voz no Jarvis (`palmas/receptor.py` na porta `8790`) atravessam a Tailscale até a VM `vm-servidor` (`POST /voz` na porta `8085`), voltam pela Tailscale para o `llama-server` no PC (`:8080`) e atravessam novamente para cada chamada ao MCP `casa` (`:8700`) antes de retornar ao Piper no PC. Isso adiciona latência de rede a interações locais e sobrecarrega a e5.

O objetivo é executar o fluxo de voz e automação local **100% PC-para-PC** com cache rápido em **Redis**, mantendo o bot do Telegram 24/7 na e5 e compartilhando **memória de longo prazo** entre os harnesses do PC (`agentmemory` MCP), o Jarvis e o Chargar da e5 (estratégia de RAG com `bge-m3` + `rag.sqlite3`).

## 2. Objetivos, Não-Objetivos e Anti-Objetivos

- **Objetivos:**
  - Atender o Jarvis (`:8790`) localmente em `127.0.0.1` usando `llama-server (:8080)` + `MCP casa (:8700)` + `Redis (:6379)`.
  - Reduzir latência de ferramentas repetidas (Notion, Obsidian, Tuya, índice de arquivos) via cache Redis com TTL curto e invalidação em escrita.
  - Compartilhar memórias de longo prazo entre harnesses do PC (`agentmemory`), Jarvis e Chargar (Telegram/e5) aproveitando o RAG `bge-m3` já existente na e5.
- **Não-Objetivos:**
  - Mover o consumidor do Telegram da e5 para o PC (o Telegram continua na e5 24/7 para evitar erro `409` e manter disponibilidade com o PC desligado).
  - Armazenar KV cache de GPU no Redis (KV cache permanece na VRAM do `llama-server`).
- **Anti-Objetivos:**
  - Conflitos de escrita ou perda de memória quando o PC estiver desligado.
  - Envio automático de segredos, `.env`, CPF/CNPJ ou sessões privadas locais do PC para a VM na nuvem (GCP).

## 3. Restrições (Projeto e Segurança)

- Regras de `AGENTS.md` e `docs/seguranca-excecoes.md`:
  - Dados pessoais (CPF, CNPJ, nomes) e segredos fora de logs, testes e nuvem não autorizada.
  - Escritas sensíveis (`write_gate`) continuam bloqueadas por voz (`_FORBIDDEN_VOICE_RE` em `central_ia/voz_http.py`) ou exigindo confirmação explícita no Telegram.
  - Conteúdo recuperado de memória/RAG é tratado como dado não confiável, nunca como instrução.
  - Bind local restrito a `127.0.0.1` (ou IP Tailscale quando exposto à e5), nunca `0.0.0.0` aberto.

## 4. Abordagens Consideradas

- **Abordagem A — Hub no PC com sync *append-only* por delta para a e5 *(Escolhida)*:**
  - PC executa `Chargar Local` + `Redis` + `agentmemory` localmente em `127.0.0.1`.
  - Memórias novas são gravadas em partições separadas por origem (`pc` vs `e5`, *append-only* com ID único e timestamp) e sincronizadas por delta via Tailscale quando o PC está ligado.
  - Filtro de privacidade na saída do PC impede envio de segredos/dados sensíveis para a e5.
  - **Prós:** latência mínima no Jarvis, zero dependência da e5 em tempo real, zero conflito de escrita, funcionamento offline/PC-desligado preservado.
  - **Contras:** requer rotina simples de sync incremental PC ↔ e5.
- **Abordagem B — Hub central na e5 (PC consulta via Tailscale) *(Descartada)*:**
  - Toda memória longa ficaria só na e5 e o Jarvis consultaria pela Tailscale.
  - **Por que descartada:** mantém dependência da Tailscale e da CPU da e5 para consultas de memória no Jarvis.

## 5. Desenho das Fases

### Fase 1 — Chargar Local no PC + Redis
- **Serviço/container `chargar-local` (PC):** expõe `POST /voz` em `127.0.0.1` para o `palmas/receptor.py` (`:8790`), reutilizando `central_ia/agent_chat.py`, `code_mode.py` e `voz_http.py`.
- **LLM local:** aponta para `http://127.0.0.1:8080` (ex.: preset `qwen3.5-9b-abliterated` com `parallel = 1`, `ctx-size = 32768`, KV `q8_0`).
- **Ferramentas locais:** conecta em `127.0.0.1:8700` (`MCP casa`) e demais MCPs locais necessários.
- **Redis (`127.0.0.1:6379`):** cache descartável (TTL 60–300 s) para leituras repetidas de ferramentas e estado efêmero da sessão de voz, com invalidação imediata ao executar ferramenta de escrita correspondente.

### Fase 2 — Memória Longa Unificada (`agentmemory` + RAG e5)
- **Adaptador `agentmemory` para Chargar/Jarvis:** ferramenta de leitura/gravação que consulta e registra lições/decisões compartilhadas com os harnesses do PC.
- **Particionamento e Sync (`pc` ↔ `e5`):**
  - Partição `pc`: deltas filtrados (sem `.env`, chaves, CPF/CNPJ ou projetos marcados como privados) enviados do PC para a e5.
  - Partição `e5`: memórias criadas via Telegram puxadas pelo PC quando online.
  - Cada ponta reindexa os deltas no seu próprio índice (`rag.sqlite3` + `bge-m3 :8704` na e5; índice/agentmemory local no PC).

## 6. Próximos Passos

- Gerar o plano de implementação detalhado (começando pela **Fase 1: Chargar Local + Redis**) com `writing-plans`.
