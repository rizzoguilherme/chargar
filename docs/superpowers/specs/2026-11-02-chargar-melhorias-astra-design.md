# Melhorias do Chargar propostas pela Astra — spec

Origem: pesquisa da Astra (02/11/2026), lista em `docs/visao-geral.html` (seção de ideias).

## Escopo

Entram as ideias de risco baixo e médio, todas sem rede nova e sem dado novo saindo da máquina:

| # | Melhoria | Porte | Arquivos principais |
|---|---|---|---|
| 1 | Formatação das mensagens do Telegram | M | `central_ia/telegram.py`, `central_ia/telegram_format.py` (novo), `central_ia/telegram_runtime.py` |
| 2 | Cache curto de falhas dos servidores MCP | P | `central_ia/code_mode.py` |
| 3 | Admissão e espera limitadas no ASR | M | `central_ia/asr_server.py` |
| 4 | Diagnóstico sanitizado por ferramenta | P | `central_ia/code_mode.py`, `central_ia/mcp_client.py` |
| 5 | Reação de "recebido" | P | `central_ia/telegram.py`, `central_ia/telegram_runtime.py` |

Adiadas (não fazem parte deste ciclo): 6 voz de volta (qualidade em português sem prova), 7 navegador/DevTools
(risco de SSRF e injeção de instruções, porte G), 8 receber reações (a API não entrega reações do operador no chat privado).

## Requisitos por melhoria

1. **Formatação.** Hoje o Markdown do modelo aparece cru. `send_message` passa a enviar `parse_mode=HTML`. Todo texto
   passa por `html.escape`; só são convertidos `**negrito**`, `*itálico*`/`_itálico_`, `` `código` `` e blocos de código
   cercados por três crases. Qualquer outra marcação fica como texto literal. Textos acima de 4096 caracteres
   **depois** de convertidos são divididos em blocos (preferindo quebra de parágrafo, depois de linha, depois de
   espaço), cada bloco renderizado e enviado separadamente, sem tag aberta atravessando blocos. Mensagens de
   confirmação (`CONFIRMO ESCRITA`, conferência da GRU) não podem mudar de conteúdo: o texto visível ao operador é
   idêntico ao de hoje, só com a formatação aplicada.
2. **Cache de falhas MCP.** Depois que um servidor falha (`McpError` em `list_tools` ou `call_tool`), novas chamadas
   a ele são recusadas por 30 s sem rede, com a mensagem curta já usada hoje ("servidor X indisponível"). Passado o
   prazo, uma nova tentativa é feita. Sucesso limpa a falha. O relógio é injetável para teste.
3. **Fila do ASR.** No máximo 4 requisições em andamento ou esperando (a que transcreve mais 3 na fila); a 5ª recebe
   HTTP 503 `{"error": "ocupado"}` na hora, sem ler o corpo. Quem espera a vez por mais de 120 s recebe 503.
   Limites são constantes do módulo e testáveis.
4. **Diagnóstico.** Cada chamada de ferramenta MCP ou local registra uma linha de log com: servidor, ferramenta,
   duração em ms e resultado (`ok`, `erro` ou `recusada`). Nunca argumentos, nunca texto de resposta, nunca mensagem
   de exceção com dado pessoal. `docs/visao-geral.md` ganha uma seção curta "Diagnóstico" explicando as linhas.
5. **Reação de recebido.** Ao receber mensagem do dono, o bot reage com 👀 via `setMessageReaction`. Falha na reação
   é ignorada (log de aviso só com o tipo da exceção). Reação **nunca** conta como aprovação; nada no fluxo de
   confirmação depende dela.

## Restrições globais

- `AGENTS.md`: type hints, docstrings, sem `print`, sem `shell=True`, sem segredos, sem dado pessoal em log; testes para
  tudo; `ruff check` e `pre-commit run --all-files` antes de encerrar; sem push, sem merge, sem ssh/scp.
- Python 3.11+. Nenhuma dependência nova.
- Falhas conhecidas (13) ficam em `docs/superpowers/plans/falhas-conhecidas-main.txt`; não podem aumentar.
- O token do bot de produção só tem um consumidor: nenhum teste usa o Telegram real.
