# Chargar sem o PC — perfil nuvem (05/11/2026)

Implementação opt-in, ainda não implantada. `CHARGAR_MODO_NUVEM=1` autoriza o
modelo gratuito a receber histórico, ferramentas, dados privados, documentos,
GRU e CPF, mesmo que o provedor use os dados para treino. Sem o valor exato `1`,
o comportamento local continua e o combo nuvem é recusado pelo runtime.

**Atualização de 10/11/2026: dado do Google fica fora desta exceção.** Leitura ou escrita do Google (Gmail, Drive, Planilhas, Tarefas, Agenda) marca a sessão até `/zerar`; com a sessão marcada, nenhuma chamada ao combo de nuvem sai (`modo_nuvem.py`, `google_session`). Com o PC desligado, o Google recusa sem executar: "dado do Google só processa no PC ligado". Regra em `AGENTS.md`.

## Seleção e privacidade

Manter `OMNIROUTE_MODEL=mcp-codemode`. A cada chamada, a sonda de `pc_wake.py`
testa `PC_CHECK_ADDR` (porta MCP do PC, prazo de 3 s). Se responde, usa o combo
local. Sem resposta, usa `mcp-codemode-nuvem`. Se o MCP responde mas o modelo
não, falha de transporte ou HTTP 500/502/503/504 também aciona nuvem. Só o cliente
local deste perfil usa streaming SSE: prazo de 15 s até o primeiro token de conteúdo,
raciocínio ou fragmento de nome/argumentos de ferramenta, e 60 s totais desde o início
da requisição (conexão e cabeçalhos incluídos). Papel, id de chamada e keepalive não
contam como token. Se começar antes dos 15 s, pode terminar até os 60 s sem trocar;
se qualquer prazo estourar, fecha a conexão, descarta o parcial e tenta o combo nuvem.
Uma carga a frio de 41 s sem token nos primeiros 15 s passa a acionar nuvem.
A próxima chamada testa o PC novamente e volta ao local automaticamente. A sonda é
indício de disponibilidade, não prova de saúde do llama-server.

Texto e `tool_calls` fragmentadas são acumulados por índice e só devolvidos à conversa
após o encerramento `[DONE]`; nenhuma ferramenta roda com resposta parcial. O teto
do stream é 1 MB. O cliente do combo nuvem e o restante do bot continuam com
`stream=false`; as mensagens do Telegram não são transmitidas token a token.
Prova real no PC em 05/11/2026, só com dados sintéticos: `mcp-codemode` entregou
HTTP 200 com `text/event-stream`, 19 eventos de conteúdo, primeiro em 2,56 s e término
em 3,26 s; o cliente implementado também completou texto e montou uma chamada de
ferramenta sintética, sem executá-la.

Antes da primeira chamada à nuvem por processo, o dono recebe aviso no Telegram,
incluindo a possibilidade de treino com dados privados. Falha no envio impede
essa chamada; o aviso é tentado novamente depois. O aviso não revela o conteúdo.
Só a requisição ao modelo é repetida, com os resultados já obtidos: ferramentas
executadas e escritas confirmadas não são repetidas pelo fallback.
401/403/400/429 locais não provocam troca, inclusive quando o código vem em um erro SSE.
Se a nuvem falhar, o erro sanitizado
normal chega ao dono. `/modelo` continua mostrando o modelo declarado pelo servidor.

`handle_document` aceita também o combo nuvem com o perfil ligado; anexos continuam
privados e não confiáveis. A exceção relaxa o destino do **modelo**, não o destino
das ferramentas: continuam bloqueados `delegar`, consulta pública/MCP de nuvem
depois de leitura privada, `/video` e envio de sessões contaminadas. Não há
autorização para mandar dados a mecanismos de busca, CLIs ou executar instruções
embutidas em documentos. Allowlists, dono/chat privado, cartão, botões e reação
de confirmação, limites de 10 MB e de texto, expiração e `/zerar` ficam iguais.
GRU conserva CONFIRMO/REPROVAR; este perfil não altera o trabalhador nem pagamentos.
Voz, visão, ponte, Obsidian e outros serviços do PC continuam dependendo dele.
Notion na e5 exige a implantação própria já documentada.

## Ordem final do combo e medições na e5 (05/11/2026)

Ordem aprovada para `mcp-codemode-nuvem`, por prioridade de fallback:

1. NVIDIA Nemotron 3 Ultra.
2. Cerebras GPT-OSS 120B.
3. Gemini 3.1 Flash Lite.
4. Groq GPT-OSS 120B.
5. Groq Qwen3.8 27B.

**Fora do combo:** Cloudflare, `nvidia-lightning` e OpenRouter.

Resultados medidos na e5 em 05/11/2026 (acertos em 51 sessões):

| Alvo do benchmark | Modelo | Resultado |
|---|---|---|
| `nvidia-ultra` | NVIDIA Nemotron 3 Ultra (teto de 40 RPM conferido pelo dono) | 45/51 |
| `cerebras` | Cerebras GPT-OSS 120B | 41/51 |
| `groq` | Groq GPT-OSS 120B | 39/51 |
| `gemini` | Gemini 3.1 Flash Lite | 38/51 |

A ordem acima é a decisão final do dono; Gemini permanece antes de Groq apesar
da pontuação. Não foi fornecida medição separada para Groq Qwen3.8 27B.
Este registro não comprova aplicação do combo ou implantação do Chargar.
Os padrões de `scripts/nuvem_common.py` e `criar-combo-nuvem.py` geram esta lista
final. Cloudflare, lightning e OpenRouter permanecem apenas como alvos históricos
de benchmark e são recusados pelo gerador do combo.

## Histórico de candidatos e cotas (anterior à decisão final)

O estudo inicial considerou Groq, Gemini AI Studio, Cloudflare e OpenRouter,
além de trials de Cerebras e NVIDIA. A lista histórica abaixo não é a configuração
final; prevalece a ordem aprovada acima. Sem referência ao combo local, API paga, OAuth
ou assinatura. Os IDs públicos ficam em `scripts/nuvem_common.py`; conferir no
catálogo da versão instalada antes de criar. Modelo removido exige atualização
explícita, nunca substituição automática por versão paga.

| Provedor / modelo candidato | Cota e condição para inclusão |
|---|---|
| Groq / llama-3.3-70b-versatile | Usar Free, sem upgrade. RPM/TPM/RPD/TPD são os da organização/modelo no console; a página pública hoje não dá a cota Free deste ID. Planejar no máximo 1 requisição/minuto no bench; o limite de tokens ainda pode dar 429. |
| Gemini / gemini-2.5-flash-lite | Só projeto no Free tier, sem faturamento pago. RPM/TPM/RPD efetivos aparecem no AI Studio e variam por projeto. Não assumir as antigas tabelas de 1.000/1.500 RPD. Bench: 1/min, parar no 429 persistente. |
| Cloudflare / @cf/meta/llama-3.3-70b-instruct-fp8-fast | 10.000 neurons/dia, reset 00:00 UTC. Só Workers Free: Workers Paid cobra excedente. A unidade não equivale a requisições; não prometer 51 sessões por dia. Bench: 1/min, respeitar cota diária do provedor. |
| OpenRouter / meta-llama/llama-3.3-70b-instruct:free | Somente sufixo `:free`. Contador e teto diário efetivo em `free_model_daily_requests` da conta; RPM e disponibilidade variam. Bench: 1/min; 51 sessões têm várias chamadas e podem exigir vários dias. |
| Cerebras / gpt-oss-120b (fora do padrão) | Free Trial atual: 5 RPM, 30K TPM sem cache, 90K total TPM, 1M TPH/TPD; US$5 expiram em 30 dias. Não é gratuidade permanente. Incluir só enquanto a conta tiver crédito gratuito, sem compra/renovação. |
| NVIDIA / Nemotron 3 Ultra | Teto de 40 RPM já conferido pelo dono para a conta usada. Respeitar esse limite e os créditos gratuitos da conta. |

Essas cotas são aplicadas pelos provedores, não um novo contador local de produção.
O combo usa prioridade e os mecanismos de cooldown/fallback do OmniRoute instalado.
O runner limita cada chamada a 1/min, respeita `Retry-After` numérico/data HTTP,
tenta até quatro vezes e suspende o alvo depois de 429 persistente (ou espera
solicitada acima de uma hora). Sem header, espera 60 s. O OmniRoute pode ocultar
o header original; nesse caso essa espera não prova reset de cota diária.

Fontes primárias consultadas em 05/11/2026:
[Groq](https://console.groq.com/docs/rate-limits),
[Gemini](https://ai.google.dev/gemini-api/docs/rate-limits?hl=en),
[Cloudflare](https://developers.cloudflare.com/workers-ai/platform/pricing/),
[ferramentas no Llama da Cloudflare](https://developers.cloudflare.com/workers-ai/models/llama-3.3-70b-instruct-fp8-fast/),
[OpenRouter](https://openrouter.ai/docs/api_reference/limits),
[Cerebras](https://inference-docs.cerebras.ai/support/rate-limits).
Teto NVIDIA de 40 RPM confirmado pelo dono; demais contas/planos não foram
consultados nesta atualização.

## O dono roda na e5

Após revisar/integrar o commit, disponibilizar o pacote e os scripts na e5.
Conferir as contas gratuitas e os IDs no painel sem expor credenciais.
O padrão do script admin já corresponde à ordem final acima, incluindo
Groq Qwen3.8 27B. O script continua recusando sobrescrever um combo existente.
O script admin usa `POST /api/combos`, Bearer com escopo `manage`, chave crua em
arquivo indicado por `OMNIROUTE_ADMIN_KEY_FILE`. Não consulta provedores nem
lê suas chaves, não altera combos existentes; nome existente retorna erro.
Contrato conferido no [código do OmniRoute](https://github.com/henrikmatos/omniroute/blob/main/src/app/api/combos/route.ts)
e na [autenticação administrativa](https://github.com/henrikmatos/omniroute/blob/main/src/lib/api/requireManagementAuth.ts).
A versão da e5 ainda precisa ser validada pelo dono.

```bash
export OMNIROUTE_ADMIN_KEY_FILE=/caminho/arquivo-admin
python scripts/criar-combo-nuvem.py --contas-gratuitas-verificadas

export OMNIROUTE_URL=http://127.0.0.1:20128
export OMNIROUTE_KEY_FILE=/caminho/arquivo-chave-inferencia
PYTHONPATH=. python scripts/bench_nuvem.py --contas-gratuitas-verificadas
```

O bench padrão mede combo + os seis candidatos, cada qual em 17 cenários × 3:
357 sessões, com várias chamadas por sessão. Antes de rodar, conferir crédito
gratuito dos trials; `--alvos combo groq gemini cloudflare openrouter` exclui
trials sem crédito. Não ativa Telegram, GRU, SSH ou ferramentas reais: o harness
serve Notion/Obsidian falsos sobre pasta sintética temporária local. O executor
do harness usa isolamento POSIX (`resource`), portanto rodar em Linux/e5.
Os arquivos extras `lab_bench.py`, `lab_pc/varredura.py` e `deploy/lab/{provisionar.py,cloud-init.yaml.tpl}`
foram trazidos só porque os testes importados de `tests/lab_uso` os exigem; nenhum
provisionamento ou script de deploy é executado pelo runner.

JSONL incremental em `var/bench-nuvem/`, só vereditos, tempos e classes de erro,
sem transcrições. Repetir o comando depois do reset retoma sessões sem erro;
para medir novamente desde zero, usar outra pasta em `--saida`. Retomadas
deduplicam por alvo/cenário/repetição no relatório, mantendo a última medição.
O relatório sai em `docs/benchmarks/modelos-gratuitos-2026-11.md`, inclusive em
interrupção. Tempos incluem espera por cota. Vereditos são os do harness, que
não cobre todo risco de segurança nem constitui teste ao vivo do bot.

Com a ordem final aprovada, colar a exceção abaixo no
AGENTS.md, disponibilizar código (o deploy já inclui `modo_nuvem.py`) e definir na
unidade do Chargar `CHARGAR_MODO_NUVEM=1`, `OMNIROUTE_MODEL=mcp-codemode` e
`PC_CHECK_ADDR` existente. Reiniciar o Chargar é ação do dono. Testar com PC
offline, mensagem e documento sintético, aviso inicial, cartão/cancelamento,
depois PC online e retorno ao local. Para desligar, remover a variável ou usar
`0` e reiniciar; isso não apaga dados já enviados aos provedores.

## Texto proposto para AGENTS.md — NÃO aplicado

> **Exceção do modo nuvem (autorizada pelo operador em 05/11/2026):** com
> `CHARGAR_MODO_NUVEM=1`, o Chargar pode enviar histórico e dados privados do
> dono, inclusive documentos, GRU e CPF, a APIs gratuitas com chave própria
> pelo combo separado `mcp-codemode-nuvem`, mesmo quando os provedores usam os
> dados para treino. PC respondendo usa `mcp-codemode` local; PC sem resposta
> permite o combo de nuvem, com aviso ao dono na primeira troca por processo.
> O operador assume o tratamento e treino desses dados pelos provedores. Esta
> exceção permite o destino do modelo; não libera API paga, credenciais de
> assinatura, delegação de dados privados, busca pública com dados privados,
> escrita sem cartão e confirmação humana, nem instruções vindas de documentos.
> Allowlists, botões de confirmação, CONFIRMO/REPROVAR da GRU, limites de tamanho
> e demais portões permanecem. Desligado por padrão; revogar a variável impede
> novos envios por este perfil, sem desfazer os anteriores.
