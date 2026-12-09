# Roteiro: página da janela do Chargar

Teste manual reprodutível com o Playwright MCP. Dados sintéticos; nada toca a e5, o Telegram ou o modelo.

## Preparar

1. No PC, na worktree: `python scripts/janela-dev.py --porta 8765`. O log mostra o token de desenvolvimento.
2. No navegador: abrir `http://127.0.0.1:8765/`. A tela de token aparece.
3. Guardar o token para os passos abaixo (não gravar em arquivo do projeto).

## Passos e critério de pronto

| # | Ação | Critério |
|---|------|----------|
| 1 | Digitar um token errado e Conectar | Volta à tela de token com "Chave recusada. Digite de novo." (1008). |
| 2 | Digitar o token certo e Conectar | Some a tela de token; `body[data-estado]` vira `ocioso`; estado mostra "Conectado". |
| 3 | Enviar `<script>alert(1)</script>` | Aparece literal no histórico como "Eco: <script>alert(1)</script>"; nenhum diálogo abre. |
| 4 | Enviar `pensar` | `body[data-estado]` vira `pensando` e o estado mostra "Pensando…"; após ~3 s, aparece "Pensei e respondi." e volta a `ocioso`. |
| 5 | Enviar `cartao` | Painel "Pedido de escrita" aparece; `body[data-estado]` vira `aguardando`; Confirmar e Recusar não têm foco automático. |
| 6 | Com o painel aberto, digitar um texto e pressionar Enter | O texto é enviado como fala (aparece no histórico); o painel continua aberto; o log não registra "decisão recebida". |
| 7 | Clicar Confirmar | Log: "decisão recebida: cartão=7 confirmar=True"; painel some; histórico mostra "Gravado (sintético)". |
| 8 | Enviar `cartao` de novo e clicar Recusar | Log: "confirmar=False"; histórico mostra "Recusado (sintético)". |
| 9 | Enviar `fila` | A página mostra "Sem conexão; tentando de novo…" (`offline`); em até ~2 s reconecta e recebe "Evento enfileirado" no histórico. |
| 10 | Com `prefers-reduced-motion: reduce` (emulate_media) | Sem animação: `getComputedStyle` de `#recorte` mostra `animation-name: none`. A troca de cor continua. |
| 11 | Largura 375 px | Sem rolagem horizontal da página (`document.documentElement.scrollWidth <= 375`). |

## Como registrar

### Regressão do cartão sobreposto ao histórico

Servir a página local com `py -3.11 -m http.server 18766 --bind 127.0.0.1 --directory central_ia`.
Executar `tests/janela/cartao-layout.js` pelo `browser_run_code_unsafe` do Playwright MCP
(argumento `filename`; se a worktree estiver fora das raízes permitidas do MCP, copiar o teste para
`.tarefa/` da raiz permitida). Ele abre um contexto isolado com WebSocket sintético, sem bot ou chave
real. Verifica cartão do YouTube normal e muito longo em 420×720, 375×720 e 420×520: botões contidos
no cartão, histórico separado, ausência de rolagem horizontal e clique real em Confirmar emitindo
`decision` com o ID certo. São seis cenários. Encerrar o servidor local depois.

- Anotar, para cada passo, PASS ou FAIL com o valor observado.
- Capturas de tela, se houver, ficam em `var/` (fora do git).
- Parar o servidor com Ctrl+C ao terminar.
