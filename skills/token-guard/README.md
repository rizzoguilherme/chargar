# token-guard

Fiscaliza o orçamento de tokens de agentes de código (Claude Code, Codex, Gemini/Antigravity, modelos locais) e, **antes** de o agente ser interrompido, grava um handoff para o próximo modelo continuar. Só Python 3 padrão; funciona em Windows, macOS e Linux.

*English summary: token-guard reads the remaining quota where the agent exposes it (Claude Code status line, Codex session logs), warns the agent through hooks, and writes a handoff file before the budget runs out. Standard-library Python only. Install with `python scripts/install.py`.*

## O que ele faz

- **Lê a cota sozinho** quando o agente expõe: Claude Code (contexto, janela de 5h e semana, via status line) e Codex (janela de 5h e semana, via logs locais). Gemini/Antigravity não expõem cota; ali a leitura é manual ou estimada.
- **Avisa o agente por hooks** em quatro níveis (`ok`, `warn`, `handoff`, `stop`), sem repetir a cada chamada.
- **Grava o handoff** (`.agent-handoff/active.md`) e, se o modelo não chegou a escrever o dele, um handoff automático mínimo. Opcionalmente, um modelo local (Ollama) melhora esse handoff sem gastar cota.
- **Retoma**: no início de uma sessão, o hook aponta o handoff ativo e informa o nível atual do orçamento.

## Instalar

Você precisa de Python 3.8+ e de pelo menos um agente (Codex e/ou Claude Code) já usado nesta máquina.

```bash
git clone https://github.com/<usuario>/token-guard.git
cd token-guard
python scripts/install.py          # Windows: python; Linux/macOS: python3
python scripts/install.py doctor   # confere tudo e executa o hook de verdade
```

Depois: no **Codex**, rode `/hooks` e aprove os hooks uma vez; no **Claude Code**, reinicie a sessão.

Sem git: baixe o ZIP do repositório, extraia e rode o mesmo `install.py`. Se o arquivo veio como `.skill` (que é um zip), renomeie para `.zip` para extrair.

### Pedindo para a IA instalar

Cole isto no seu agente, com a pasta já baixada:

> Instale o token-guard desta pasta: rode `python scripts/install.py`, depois `python scripts/install.py doctor` e me mostre o resultado. Não edite os arquivos de hooks à mão; o instalador mescla sem apagar o que já existe e faz backup (`*.tg-backup`).

### Atualizar

Baixou uma versão nova por cima da antiga? Rode `python scripts/install.py` de novo: ele **substitui** as cópias da skill por inteiro e atualiza os hooks sem duplicar (mostra `atualizada 1.2.1 -> 1.2.2`). Seus dados ficam fora da pasta da skill, então nada se perde. Se a pasta é um clone git, `python scripts/install.py update` faz `git pull` e reinstala.

### Desinstalar

`python scripts/install.py uninstall` remove só as entradas do token-guard nos arquivos de hooks e restaura a sua status line original; `--purge` também apaga as pastas da skill.

## O que o instalador altera

| Onde | O quê |
|---|---|
| `~/.agents/skills/token-guard` | cópia da skill (Codex) |
| `~/.claude/skills/token-guard` | cópia da skill (Claude Code) |
| `~/.codex/hooks.json` | quatro hooks (SessionStart, UserPromptSubmit, PostToolUse, Stop) |
| `~/.claude/settings.json` | os mesmos hooks e a status line coletora (a sua é encadeada) |
| `~/.token-guard/config.json` | config global (vazia por padrão) |

Antes de alterar um arquivo existente ele grava `<arquivo>.tg-backup`. Se o JSON for inválido ou o Codex usar `[hooks]` no `config.toml`, não toca em nada e avisa. Gemini/Antigravity só com `--agents gemini` (nomes de evento não verificados).

## Configuração

Em camadas, a última vence: padrões < `~/.token-guard/config.json` < projeto < override temporário.

```bash
python scripts/budget_check.py set --global --warn-pct 0.30      # vale para todos os projetos
python scripts/budget_check.py set --for 10m --warn-pct 0.99     # teste: expira sozinho
python scripts/budget_check.py status                            # de onde vem cada valor
python scripts/budget_check.py reset                             # limpa o projeto
python scripts/install.py init-project                           # .gitignore + ponteiro nos AGENTS.md/CLAUDE.md
```

Padrões: aviso em 25%, handoff em 10%, parada em 4%; reservas absolutas de 30 000 e 10 000 tokens.

## Privacidade e segurança

- **Não lê credenciais** nem usa endpoints não documentados. As fontes são o que o próprio agente expõe (status line) e os logs locais de sessão do Codex.
- O resumo por modelo local só fala com `localhost` (a menos que você passe `--allow-remote`), exclui resultados de ferramentas e remove o que parece segredo.
- O gerador de handoff **recusa** conteúdo que pareça token, senha ou chave.
- Os hooks sempre saem com 0: um defeito nunca derruba o agente.
- O texto injetado no agente descreve o orçamento como fato e como "combinado com o usuário", não como ordem de sistema.

## Limites conhecidos

- Os dados refletem o último turno concluído.
- `rate_limits` do Claude Code só existe para assinantes Pro/Max, após a primeira resposta, em modo interativo.
- Gemini/Antigravity: sem leitura de cota.
- Testado em Linux (CI) e em Windows com Codex; macOS, Claude Code e Antigravity ainda sem teste de uso real.

## Desenvolvimento

```bash
python -m unittest discover -s tests -v
```

Estrutura: `SKILL.md` (instruções para o agente), `scripts/`, `references/`, `assets/`, `tests/`. A raiz do repositório **é** a pasta da skill, então um `git clone` direto em `~/.agents/skills/token-guard` também funciona.

## Licença

MIT.
