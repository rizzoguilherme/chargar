# F3 — Sessões pelo Telegram via Wire

Decisões da Regente em 04/11/2026; implementação na `feat/f3-wire`. Referência: relatório do Sondador em `docs/pesquisa-modelos/2026-11-04-sessoes-telegram.md` e [contrato Wire](https://www.themaestri.app/en/docs/wire).

## Escopo e contrato
- A e5 usa a ponte existente, com o mesmo Bearer da F2. Somente o PC conhece o token Wire. Nada de ligar, parear, criar terminal, shell remoto ou alterar permissões.
- `maestri_wire.py` usa HTTPS, IP literal, TLS 1.2+, sem redirecionamento, SHA-256 do SPKI conferido **antes** de transmitir Bearer, timeout de conexão/leitura e resposta limitada. `cryptography`, já instalada no PC, extrai SPKI; dependência opcional explícita para a ponte. Token: `.env/maestri-wire.token`; host e pin por `MAESTRI_WIRE_HOST`, `MAESTRI_WIRE_FINGERPRINT` ou arquivo `MAESTRI_WIRE_FINGERPRINT_FILE`; porta padrão 7434.
- A ponte expõe `POST /v1/sessions` com ações fechadas `list`, `read`, `send`, `approve`, `reject`, `kill`, `usage`. `BridgeClient` fornece os métodos; entradas têm tipos e limites, sem receber URL, UUID, caminho de arquivo ou comando do Telegram. Wire ausente/token ausente: "Wire do Maestri desligado". Erros não incluem token, IP, texto ou corpo remoto.
- Lista fechada `.env/maestri-sessoes.txt`, um nome por linha. Nome com espaços é aceito por correspondência do maior prefixo permitido. A ponte resolve nomes exatos e únicos nos feeds, confere settings novamente em cada ação e recusa comandos vazios, `--dangerously-skip-permissions`, `--yolo`, qualquer `bypass` ou preset contendo "Livre". Como settings não garante presetId, também recusa comandos iguais aos presets "Livre" em `/api/agent-presets`. Falta de metadados necessários bloqueia. Nomes duplicados bloqueiam; ids não atravessam a API pública da ponte.
- Verificar `protocolVersion == 1`, capacidades `feedSnapshots`/`terminalChat` e papel `owner` para mutações; `guest` atende leitura. Sem retries automáticos em POST. `/sessao` mostra somente últimas entradas do agente, como texto literal, com limite; `/sessoes` mostra status inclusive recusas/ausências por nome permitido.

## Telegram e autorização
- Builder-check da Lince: `.env/maestri-pastas.txt` lista pastas canônicas permitidas e `.env/maestri-comandos.json` associa cada terminal ao comando exato aprovado. Revalidar ambos por ação/confirmação. Executáveis somente `claude`, `codex`, `agy`; sem shell, wrapper, operadores ou flags arbitrárias; argumentos de modelo/effort/permissão têm lista fechada. Terminais dedicados precisam ser provisionados e reiniciados pelo operador.
- **Aprovação segura:** o contrato Wire atual não oferece id de pendência nem compare-and-swap no POST `/approve`. Portanto `/aprovar` mostra a limitação e recusa, sem enviar POST; não oferecer gate que possa confirmar outra pendência. Habilitar aprovação remota só quando houver contrato atômico verificável. Esta restrição prevalece sobre a descrição genérica de `approve` abaixo.
- Só o dono (filtro existente), antes de qualquer modelo: `/sessoes`, `/sessao <nome>`, `/enviar <nome> <texto>`, `/aprovar <nome>`, `/recusar <nome>`, `/encerrar <nome>`.
- `send`, `approve`, `kill` exigem `write_gate`, mostrando terminal e texto/ação. Validação e resolução para revisão antes do pedido; confirmação usa destino congelado e revalida identidade/settings. Não confirmar terminal recriado com o mesmo nome. `/recusar` executa apenas reject e nunca aprova.
- `/enviar` bloqueado após leitura privada **ou externa** no histórico da conversa; marca persistente e conservadora até `/zerar`. Checar no pedido **e** na confirmação, inclusive com fila de modelo em andamento. Foto/voz e leituras de agentes também marcam conteúdo não confiável. O estado não é recebido como autorização autodeclarada do Telegram. Nenhum comando ou resposta Wire entra no histórico do Gemma.
- Cabeçalho por tipo `Claude`, `Codex`, `Antigravity`, nome do terminal e modelo/effort somente quando informados pelo Wire. Gemma continua sem cabeçalho. Texto nunca interpretado como comando.

## Uso e operação
- `/uso` conserva a F2 e acrescenta soma de tokens de sessões por hoje/7 dias/mês quando houver transcrito **da sessão** acessível no PC. Associação opcional e local `.env/maestri-transcritos.json`: nome permitido → arquivo `.jsonl` dentro de `~/.claude/projects`; sem associação, outro provedor ou arquivo ilegível: "indisponível". Reutilizar `claude_usage.py`, deduplicar arquivo/mensagem e não confundir conversationId do Maestri com id Claude.
- Operador liga Wire e pareia manualmente em Settings > Wire; código de seis dígitos vale cinco minutos. `guest` permite validar leitura; `owner` habilita escrita confirmada. Lista e pin/token só no PC, ACL do usuário. Reiniciar a ponte do PC e, após integração/deploy, Chargar na e5. Não reiniciar MCP por esta frente.

## Verificação e sequência
1. Cliente: testes RED→GREEN com servidor TLS falso local, pin incorreto recusado antes de Bearer, entradas inválidas, timeout, limites, guest/owner, versões/capacidades e indisponibilidade.
2. Ponte: testes RED→GREEN com Wire falso, autenticação, allowlist, presets/comandos inseguros, nomes ambíguos, troca de identidade, todas as ações e uso de transcrito sintético.
3. Telegram: testes RED→GREEN de dono, gate, argumentos congelados, privacidade persistente e na confirmação, cabeçalhos e uso sem chamar modelo.
4. pytest dos arquivos tocados, Ruff, formato, AST/CRLF, pre-commit; commits pequenos, resultado e handoff. Revisão de segurança por Lince antes de integrar. Nenhum teste fala com o Wire real.

Limites: protocolo beta; settings descreve o comando salvo (mudanças só valem no próximo lançamento), não atesta argv do processo atual. Operador cria/reinicia terminais dedicados com permissões seguras antes de incluí-los na lista; não reutilizar terminal "Livre" renomeado. Essa restrição operacional será explícita na entrega.
