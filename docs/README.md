# Documentação

Ponto de entrada da pasta `docs/`. Para regras de trabalho, veja [AGENTS.md](../AGENTS.md); para o índice geral, [INDICE.md](../INDICE.md); para o estado vivo, HANDOFF-estado-atual.md.

## Estrutura das pastas

- `handoffs/` — passagem de sessão por frente (catálogo completo em handoffs/README.md).
- `adr/` — decisões de arquitetura (ex.: [0001-merge-na-main-so-humano.md](adr/0001-merge-na-main-so-humano.md)).
- `specs/` e `superpowers/` — desenhos (`specs`) e planos de implementação (`plans`) até a rodada atual (dezembro/2026).
- `relatorios/` — retratos de entrega e auditorias (`projeto-2026-11-03.html`, `entrega-2026-11-03.html`, `auditoria-2026-11-04.md`).
- `benchmarks/`, `pesquisa-modelos/`, `pesquisa-mcp/` — medições, dados brutos e pesquisas.
- `missoes/` e `tarefas/` — missões e especificações (`*.spec.txt`) para executores.
- `adiados/` — frentes paradas (WhatsApp Cloud API e avatar) e passos para retomada.
- `historico/` — registros superados, specs/planos antigos e pareceres do Lince (historico/README.md).

## Guias principais (raiz de `docs/`)

- [Visão geral](visao-geral.md) ([versão visual](visao-geral.html)) — **comece aqui**: o que é o projeto, onde cada parte roda e o caminho de uma mensagem.
- [Operação](operacao.md) — frentes, serviços, portas, comandos do bot e modelos locais em detalhe.
- [Exceções de segurança](seguranca-excecoes.md) — exceções aprovadas pelo operador (voz, vídeo, `exec`, OpenBot, HUD, autonomia no PC, modo nuvem).
- [Débitos abertos](debitos.md) — dívidas e pendências numeradas.
- [História](historia.md) — origem do projeto, esquema inicial e evolução do Chargar.
- [Missão](missao.md) e [Orquestração](orquestracao.md) — objetivos, papéis e protocolo experimental.
- [Modo de código MCP](mcp-code-mode.md) — `search_tools`, `execute_code`, servidor do PC, Google, gateways e política de dados.
- [Modo nuvem](modo-nuvem.md) — separação de combos e dados no `CHARGAR_MODO_NUVEM=1`.
- [Ponte de agentes](ponte-de-agentes.md) — servidor HTTP no PC (`:8082`), CLIs oficiais e conectores MCP.
- [Instruções do ChargarPC no OpenBot](openbot-instrucoes-chargarpc.md) — texto de configuração do agente `ChargarPC`.
- [Modelos locais: quem ocupa a GPU](plano-gpu-por-situacao.md) e [Plano de testes por função](plano-testes-por-funcao.md).
- [Graphify](graphify.md) — geração e consulta do grafo de código.

## Handoffs recentes (`handoffs/`)

Além das frentes listadas em handoffs/README.md, destaque para as mais recentes:
- Base RAG Tesouraria/SEF — índice Parent-Child e MCP `:8716` com 49 cartilhas.
- Chargar Local e Chargar no PC — `chargar_pc`, Redis no WSL, memória compartilhada e `/trocar_modelo`.
- Cursor e HUD do Chargar — seta azul, faixa de controle e cartão na HUD.
- OpenBot — `pc_agente` com `CONFIRMAR`/`CONFIRMADO`, `pc_agente_aprovar` e `pc_print`.
- Autocorreção — Chamado → issue → agente de nuvem → PR → Runner E2E.
- Migração e5 → GCP — VM `vm-servidor` e serviços ativos.
- ESP32 Palmas e Tuya + Voz HTTP.

## Benchmarks (`benchmarks/`)

- [Candidatos ao Chargar (28/11/2026)](benchmarks/candidatos-chargar-2026-11-28.md) — `gemma-64k`, `qwen3.5-9b-abliterated` e `bonsai-2.5` (dados em `benchmarks/dados/candidatos-chargar-2026-11-28/`).
- [Cache de prompt (11/2026)](benchmarks/cache-prompt-2026-11.md) — prefixo estável e aquecimento do `llama-server`.
- [Modelos locais e contexto](benchmarks/modelos-locais.md) — código, memória longa, KV cache e OCR.
- [Busca RAG](benchmarks/busca-rag.md) — recuperação em notas (trechos de 400, híbrida e reranker).
- [Carga do Whisper com o Gemma](benchmarks/carga-asr-gemma.md), [Chargar por tarefa](benchmarks/chargar-por-tarefa.md) e [F3 de executores](benchmarks/f3-executores.md).
- Dados brutos em [benchmarks/dados/](benchmarks/dados/) e ensaios em VM em [benchmarks/lab-vm-2026-11/](benchmarks/lab-vm-2026-11/).
