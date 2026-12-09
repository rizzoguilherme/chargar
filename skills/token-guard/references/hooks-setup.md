# Instalar a leitura automática (hooks)

**Caminho rápido:** `python scripts/install.py` faz tudo abaixo sozinho (e `install.py doctor` verifica). O restante deste arquivo é a referência do que ele faz e o caminho manual.

Os scripts só usam Python 3 padrão. Cada comando abaixo **imprime** a configuração com o caminho correto desta skill; nada é alterado no seu sistema até você colar o resultado no arquivo indicado (mescle com o que já existe).

```bash
python3 scripts/print_hook_config.py --agent claude
python3 scripts/print_hook_config.py --agent codex
python3 scripts/print_hook_config.py --agent gemini
```

Opcional, uma vez por projeto: `python3 scripts/budget_check.py set --week-total ... --session-total ...` ajusta limites; para o Gemini, `set --gemini-daily-limit N` com o limite de requisições/dia do seu plano.

## O que cada agente expõe (verificado na documentação em 16/10/2026)

### Claude Code
- A **status line** recebe por stdin `context_window` (tamanho e % restante) e `rate_limits.five_hour` / `rate_limits.seven_day` (`used_percentage`, `resets_at` em epoch). Os campos `rate_limits` aparecem só para assinantes Pro/Max (ou atrás de um gateway com limite de gasto), depois da primeira resposta da sessão, e cada janela pode faltar de forma independente.
- Os **hooks** recebem `session_id`, `transcript_path`, `cwd` etc., mas a documentação consultada não lista `rate_limits` nem `context_window` no payload deles. Por isso `claude_statusline.py` grava um snapshot e `guard_hook.py` o lê.
- Há um relato aberto de `rate_limits` ausente na versão 2.1.278 (issue anthropics/claude-code #95918, conta com limite de gasto de gateway). Se `check --auto claude` disser "rate_limits ausente", registre a semana manualmente com `--week-pct-left`.
- Injeção de contexto: `hookSpecificOutput.additionalContext` em SessionStart, UserPromptSubmit e PostToolUse. A documentação recomenda texto factual; instruções em tom de sistema podem ser tratadas como injeção de prompt. O texto do `guard_hook.py` descreve o orçamento e o "combinado com o usuário" por esse motivo.
- Se você já tem uma status line, use `claude_statusline.py --chain "seu-comando"`.

### Codex CLI
- Cada `token_count` nos logs `~/.codex/sessions/AAAA/MM/DD/rollout-*.jsonl` traz `rate_limits.primary` (janela de 300 min) e `.secondary` (10080 min) com `used_percent` e o horário de reinício. O leitor classifica pela duração da janela, não pela ordem, e descarta janelas já reiniciadas.
- Hooks suportados: SessionStart, UserPromptSubmit, PostToolUse, Stop; contexto via `hookSpecificOutput.additionalContext`. Hooks não gerenciados precisam ser aprovados com `/hooks` no Codex antes de rodar. O hook Stop recebe `last_assistant_message` e `transcript_path`.
- Alternativa mais exata, não usada aqui: o `codex app-server` expõe leitura de limites via JSON-RPC, mas é um protocolo menos estável do que ler o log.

### Gemini CLI
- Não há comando nem evento que devolva a cota restante: `/stats` mostra uso e limites da sessão, e a documentação não descreve leitura programática. O hook `BeforeModel` conta requisições localmente e compara com o limite que você declarou. É uma estimativa e só enxerga o que passou por este hook, nesta máquina.
- Em 18/06/2026 o Google tirou o Gemini CLI dos planos gratuito, AI Pro e AI Ultra e os levou ao **Antigravity CLI** (`agy`). Reportagens consultadas não dizem em qual grupo fica o Google AI Plus; confirme no seu terminal qual dos dois clientes funciona para você.
- No Antigravity a cota é **por computação, com teto semanal**, e não por número de requisições (modelo, raciocínio, contexto e laços do agente pesam). Por isso a contagem local de requisições **não representa** essa cota; use-a só com o Gemini CLI e um limite diário em requisições. Não encontrei leitura programática nem comando documentado de cota restante no Antigravity.
- Segundo um guia de migração (confiança média-baixa, verifique), os hooks seguem "o mesmo formato e ciclo de vida", e as configurações ficam em `~/.gemini/antigravity-cli/settings.json`. Os nomes de evento não foram confirmados; teste com `print_hook_config.py --agent gemini` e veja se o hook dispara.
- Eventos usados: SessionStart, BeforeAgent (injeta `additionalContext`), BeforeModel (conta), AfterTool.

## Windows

Os scripts evitam o que só existe em Linux: o interpretador padrão do gerador de configuração é `python` (não `python3`), os caminhos saem com barras normais entre aspas duplas, stdin/stdout são forçados para UTF-8 (a página de código do Windows corrompe acentos e JSON) e o processo em segundo plano usa `DETACHED_PROCESS`. Se o seu Python estiver como `py`, use `print_hook_config.py --python py`. Estes caminhos foram escritos a partir da documentação do Python, mas **testei apenas em Linux**; se um hook não disparar no Windows, rode o comando da configuração à mão no terminal e veja o erro.

## Resumo do handoff por modelo local (opcional)

Quando a cota acaba antes de o modelo escrever o handoff, o hook `stop` grava o handoff mecânico (git status, branch, caminho do transcript). Com o resumo local ligado, o `llm_handoff.py` roda em segundo plano, lê o fim do transcript e pede ao modelo local um objetivo, decisões e próximos passos de verdade, sem gastar cota.

```bash
python scripts/budget_check.py set --llm-summarize on --llm-model gpt-oss:20b --llm-num-ctx 32000
```

- **Só loopback.** O transcript pode conter segredos; URLs fora de `localhost`/`127.0.0.1` são recusadas (exceto com `--allow-remote`, sabendo que o conteúdo sai da máquina).
- **Só texto de usuário e assistente.** Resultados de ferramentas ficam de fora, pois trazem páginas e arquivos que podem conter instruções plantadas. O handoff final avisa que o conteúdo veio da conversa e deve ser tratado como dados.
- **Nunca sobrescreve um handoff escrito por modelo**; só melhora o automático. Se o servidor estiver fora do ar ou estourar o tempo (padrão 600 s), o handoff mecânico permanece e o motivo vai para `~/.token-guard/live/llm-handoff.log`.
- **GPU compartilhada.** Se você estiver usando o mesmo modelo (ou rodando benchmarks), o resumo compete com eles pela GPU; há um lock para não rodar duas vezes ao mesmo tempo.
- Para ver o prompt exato antes de ligar: `python scripts/llm_handoff.py --transcript ARQUIVO --dry-run`.
- Os formatos de transcript do Claude Code e do Codex foram interpretados de forma genérica (qualquer objeto com `role` user/assistant, ou eventos `user_message`/`agent_message`). Se uma versão nova mudar o formato, o dry-run mostrará um prompt vazio ou curto demais.

## Modelos locais (Ollama, ex.: gpt-oss:20b)

Modelo local não tem cota; o que acaba é a **janela de contexto**. O Ollama usa por padrão `num_ctx` de 4096 tokens (versões antigas, 2048), e o limite só sobe se você configurar: `OLLAMA_CONTEXT_LENGTH=32000 ollama serve`, ou `PARAMETER num_ctx` em um Modelfile. Contexto maior consome mais memória; confirme no seu hardware (o `llm_handoff.py` envia `num_ctx` em cada chamada, então o handoff funciona mesmo que o servidor use o padrão). Para o token-guard isso significa:
- Como **destino** de um handoff, o arquivo precisa caber no contexto do modelo local; mantenha o handoff curto (uma página) e suba o `num_ctx`.
- Se o agente local expõe o contexto restante, use `check --session-left` ou `--parse-line` com esse número; não há `rate_limits`.

## Testar a instalação

1. Rode uma sessão curta. No Claude Code, a status line deve mostrar algo como `ctx 12% · 5h 23% · 7d 41%` (e `TG:WARN` se algum limite estiver na faixa de aviso).
2. `python3 scripts/budget_check.py check --auto claude --text` (ou `codex`) deve devolver um nível, não erro.
3. Para ver um aviso sem esperar o consumo real, abaixe os limites **com prazo**: `set --for 10m --warn-pct 0.99` (expira sozinho; `status` mostra o override ativo).
