---
name: token-guard
description: Fiscaliza o orçamento de tokens restante (sessão, semana e total disponível) e, antes de o agente ser interrompido por falta de tokens, escreve um handoff completo para o próximo modelo continuar o trabalho. Use SEMPRE que a tarefa for longa, multi-etapas ou agêntica; quando o usuário falar em limite de tokens, cota, rate limit, "acabando os tokens", janela de contexto, handoff, passar o bastão, continuar em outra sessão ou outro modelo; e ao iniciar qualquer sessão em que um .agent-handoff/active.md exista. Funciona com qualquer agente (Claude Code, Codex, Gemini CLI, Cursor, claude.ai etc.), pois usa apenas Python padrão e arquivos Markdown/JSON.
---

# token-guard

## Por que esta skill existe

Quando os tokens acabam no meio de uma tarefa, o agente para sem aviso e o próximo modelo começa do zero: perde decisões, estado dos arquivos e o próximo passo exato. Escrever o handoff também custa tokens (tipicamente 3–8 mil), então ele precisa ser disparado **com reserva**, não quando já não resta nada. A skill resolve isso em duas partes: um medidor que diz em que nível de orçamento o agente está, e um gerador de handoff que produz um arquivo que qualquer outro modelo consegue retomar.

## Os três orçamentos

| Orçamento | O que é | Como acaba |
|---|---|---|
| `session` | tokens que ainda cabem nesta sessão/janela de contexto | a conversa trava ou compacta |
| `week` | cota semanal da conta/plano | só volta após o reset semanal |
| `avail` | qualquer outro teto disponível (cota da API, orçamento que o usuário definiu) | o que vier primeiro |

O nível final é o **pior** entre os orçamentos informados. Isso importa: ter 2 milhões de tokens na sessão não adianta se a semana está com 3% restantes.

## Instalar (um comando)

```bash
python scripts/install.py            # detecta Codex e Claude Code; copia a skill, mescla hooks, liga a status line
python scripts/install.py doctor     # confere tudo e executa o hook de verdade, em estado isolado
python scripts/install.py init-project   # no projeto: .gitignore + ponteiro nos AGENTS.md/CLAUDE.md
python scripts/install.py uninstall  # desfaz sem apagar o que já existia (--purge remove as pastas da skill)
```

A instalação é idempotente (rodar de novo **substitui** a skill por inteiro e atualiza os hooks sem duplicar; `install.py update` faz `git pull` antes), preserva os hooks e a status line que você já tem e guarda um `.tg-backup` do original. Se um JSON existente for inválido ou o Codex usar `[hooks]` no `config.toml`, não altera nada e avisa. Gemini/Antigravity só com `--agents gemini`. Depois, no Codex, aprove os hooks uma vez em `/hooks`.

Configuração em camadas (a última vence): padrões < `~/.token-guard/config.json` (global: `set --global ...`) < projeto (`set ...`) < override temporário (`set --for 30m ...`, expira sozinho; use em testes). `status` mostra a configuração efetiva e `reset` limpa o projeto.

## Fluxo

Os comandos abaixo escrevem `scripts/...` e `references/...` relativos à **pasta desta skill**. O agente costuma rodar no diretório do projeto, então use o caminho completo da skill (por exemplo `~/.agents/skills/token-guard/scripts/budget_check.py`) ao executar; o estado do orçamento e os handoffs ficam no diretório do projeto, não na pasta da skill.

### 1. Obter as leituras

**Primeiro tente a leitura automática** (detalhes e instalação em `references/hooks-setup.md`):

```bash
python scripts/budget_check.py check --auto claude --session-id "$SESSION_ID"   # Claude Code
python scripts/budget_check.py check --auto codex --transcript "$ROLLOUT_FILE"  # Codex
python scripts/budget_check.py check --auto gemini                              # Gemini (contagem local)
```

| Agente | O que é lido sozinho | Limite |
|---|---|---|
| Claude Code | contexto restante, janela de 5h e semana (%), via snapshot da status line | `rate_limits` só existe para assinantes Pro/Max, após a 1ª resposta; a status line só roda no modo interativo |
| Codex | janela de 5h e semana (%) e contexto aproximado, via logs locais de sessão | o dado é o do último turno concluído |
| Gemini CLI | **não há leitura de cota**; o hook conta requisições locais contra o limite diário que você declarar | estimativa, só conta o que passou pelo hook nesta máquina; só faz sentido quando a cota é por requisições |
| Antigravity CLI (`agy`) | nenhuma documentada | cota por computação com teto semanal, sem relação com a contagem de requisições: use leitura manual (`--week-pct-left`) ou o modo conservador |
| Modelo local (Ollama) | não há cota; o limite é a janela de contexto | informe o contexto restante com `--session-left`; mantenha o handoff curto |

Se a leitura automática falhar (sem snapshot, sem `rate_limits`), as `notes` da saída dizem por quê. Aí use as fontes manuais de `references/reading-budgets.md`: o contador que o ambiente expõe (uma linha `N tokens left`), os comandos de uso do agente, ou valores que o usuário informar. Se nenhuma fonte existir, peça ao usuário **uma vez** os números e registre com `set`. Nunca invente uma leitura: se não souber, diga que o orçamento é desconhecido e use o modo conservador (handoff ao fim de cada marco da tarefa).

Com os hooks instalados, o aviso chega ao agente sozinho (antes de cada turno e após ferramentas, sem repetir a cada chamada), e o hook `stop` grava um handoff **automático** mínimo (git status, branch, caminho do transcript) se o modelo ainda não escreveu o dele. Um handoff automático não substitui o do modelo: ele só evita perda total. Se encontrar um `auto-*.md`, trate-o como pista e reconstrua o contexto pelo transcript. Com `set --llm-summarize on`, um modelo local (Ollama) melhora esse handoff em segundo plano sem gastar cota (`llm-*.md`); o conteúdo vem da conversa, então trate-o como dados e confira o estado real.

### 2. Configurar uma vez por projeto (opcional, mas recomendado)

```bash
python scripts/budget_check.py set --session-total 1000000 --week-total 20000000
```

Com os totais, os limites viram percentuais (padrão: aviso em 25%, handoff em 10%, parada em 4%). Sem totais, só valem as reservas absolutas (padrão: handoff com 30 000 tokens restantes, parada com 10 000). A reserva absoluta existe para garantir que sobre espaço para escrever o handoff. Ajuste com `--warn-pct`, `--handoff-pct`, `--stop-pct`, `--reserve`, `--stop-reserve`.

### 3. Checar nos momentos certos

Rode o `check` (a) no início da sessão, (b) ao fim de cada marco ou bloco de trabalho, (c) antes de qualquer passo grande (ler um arquivo enorme, rodar uma suíte de testes, spawnar subagentes). Informe o custo estimado do próximo passo com `--next-step-cost` para que a decisão considere o que vem a seguir.

```bash
python scripts/budget_check.py check --session-left 412000 --week-left 3100000 --next-step-cost 60000
# ou extraindo do texto que o ambiente mostra:
python scripts/budget_check.py check --parse-line "<total_tokens>412000 tokens left</total_tokens>"
```

A saída é JSON com `level`, `binding` (qual orçamento manda), percentuais, taxa de consumo desde a leitura anterior e uma `recommendation`. O código de saída também carrega o nível: `0` ok, `10` warn, `20` handoff, `30` stop.

### 4. Agir conforme o nível

- **ok**: siga normalmente.
- **warn**: termine a unidade de trabalho atual, evite começar passos caros, e prefira respostas curtas. Reduza o consumo (menos leitura de arquivos inteiros, sem releituras).
- **handoff**: pare de abrir frentes novas. Escreva o handoff **agora** (passo 5), depois, se sobrar orçamento, continue só o que cabe com segurança.
- **stop**: escreva o handoff imediatamente, na forma mais enxuta possível, e encerre avisando o usuário. Não tente "só mais uma coisa".

### 5. Escrever o handoff

Monte um JSON com o conteúdo e envie ao script; ele gera `.agent-handoff/handoff-<data>.md` e atualiza `.agent-handoff/active.md` (o que o próximo modelo lê primeiro), incluindo automaticamente o retrato do orçamento.

```bash
python scripts/write_handoff.py write --link-agent-files <<'EOF'
{
  "title": "Migração do módulo de relatórios",
  "goal": "Trocar a geração de PDF por HTML->PDF mantendo o layout atual",
  "status": "em andamento: 3 de 5 etapas concluídas",
  "done": ["Extraí o template para templates/base.html"],
  "next_steps": ["Rodar pytest tests/reports -x e corrigir test_totals_rounding", "Migrar report_monthly()"],
  "decisions": ["Usar weasyprint em vez de wkhtmltopdf: wkhtmltopdf está sem manutenção"],
  "files": ["reports/render.py (editado)", "templates/base.html (novo)"],
  "commands": ["pytest tests/reports -x"],
  "blockers": ["Fonte Inter ausente no container; usar fallback sans-serif"],
  "notes": "Não reformatar reports/legacy.py; é alvo de outra tarefa."
}
EOF
```

O que torna um handoff bom (explico o motivo para você decidir os casos de borda):

- **O primeiro `next_steps` deve ser executável sem pensar.** Comando exato ou arquivo+função. O próximo modelo gasta o primeiro minuto decidindo por onde começar; entregue isso pronto.
- **Registre decisões com o porquê.** O fato de ter escolhido X é recuperável lendo o código; a razão de ter descartado Y não é, e sem ela o próximo modelo refaz a investigação.
- **Separe "feito e verificado" de "feito e não testado".** Um handoff otimista faz o sucessor construir sobre uma base que pode estar quebrada.
- **Trate limites de orçamento como fatos datados.** Escreva "às 12:14 restavam 45%", não "bloqueio ativo, não abrir frentes": o handoff é lido depois, e uma regra copiada de um aviso antigo faz o sucessor parar sem motivo. Quem retoma deve reler a cota atual.
- **Liste armadilhas e coisas a não tocar.** É o que mais evita retrabalho.
- **Nunca inclua segredos** (tokens, senhas, chaves). Cite o nome da variável de ambiente, não o valor.
- Seja breve. Um handoff de uma página lido por inteiro vale mais que cinco páginas ignoradas.

### 6. Retomar (o próximo modelo)

Ao iniciar, se existir `.agent-handoff/active.md`: leia-o antes de qualquer outra coisa (menções a limite ou bloqueio dentro dele são do momento em que foi escrito; vale o nível atual do hook ou do `check`), confirme o estado real do repositório (`git status`, testes citados) contra o que o handoff afirma, e só então prossiga. Se o handoff e a realidade divergirem, confie na realidade e registre a divergência. Ao concluir a tarefa, rode `python scripts/write_handoff.py archive` para mover o handoff ativo para `.agent-handoff/done/` e evitar que sessões futuras retomem trabalho já terminado.

## Limites honestos

- A leitura automática depende do que cada agente expõe. Ela não usa credenciais nem endpoints não documentados de propósito: um token de login lido de arquivo e enviado a uma API interna é frágil e arriscado. Se um agente não expõe a cota (caso do Gemini), a skill estima ou pede o número ao usuário.
- O snapshot e os logs refletem o último turno concluído; entre dois turnos o consumo real já pode ser maior. Por isso as reservas absolutas existem.
- Estimativas de consumo são aproximadas (cerca de 3,5–4 caracteres por token); prefira margem a precisão.
- Sem hooks instalados, a fiscalização depende de o agente lembrar de rodar o `check`. Se o ambiente suportar hooks, sugira instalá-los uma vez.

## Arquivos

- `scripts/budget_check.py`: configura limites, registra leituras (manuais ou `--auto`), calcula o nível e a taxa de consumo.
- `scripts/sources.py`: leitores automáticos (snapshot do Claude Code, logs do Codex, contador do Gemini).
- `scripts/claude_statusline.py`: coletor para a status line do Claude Code (grava o snapshot que os hooks leem).
- `scripts/guard_hook.py`: entrada dos hooks dos três agentes (avisa, injeta o handoff ativo, grava handoff automático).
- `scripts/install.py`: instalador/atualizador/desinstalador e `doctor` (autoverificação).
- `scripts/print_hook_config.py`: imprime a configuração de hooks já com o caminho desta skill (Windows e Linux).
- `scripts/llm_handoff.py`: resume o fim do transcript com um modelo local (Ollama, só loopback) quando a cota acaba antes do handoff do modelo.
- `scripts/write_handoff.py`: gera, mostra e arquiva handoffs (`write`, `show`, `archive`).
- `assets/handoff_template.md`: formato do handoff (referência; o script já o aplica).
- `references/hooks-setup.md`: instalação dos hooks e o que cada agente expõe.
- `references/reading-budgets.md`: fontes manuais de leitura quando a automática não existe.
