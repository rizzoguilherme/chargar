# Scripts de operação

**"e5" é o nome do papel** (servidor do Chargar, nos scripts, units e `IP-E5`), não do provedor: desde 21/11/2026 é a VM `vm-servidor` no GCP; a e5 da Oracle está parada.

Tarefas do PC (`iniciar-*.ps1`, incluindo `iniciar-chargar-pc.ps1`, `registrar-*.ps1`, `subir-ponte-pc.ps1`), instaladores da e5 (`instalar-*-e5.sh`), bench e lab (`bench_*.py`, `bench_candidatos_chargar.py`, `lab_*.py`), cofre e sync (`sincronizar-*.ps1`, incluindo `sincronizar-memorias.ps1`), `gitleaks-wsl.ps1`, `registrar-tarefa-runner.ps1` (tarefa do Runner de E2E, `central_ia/runner_e2e.py`), `checar_proibidos.py` (guarda de CI do agente de chamados; está na lista de proibidos dele), `avaliar_chargar.py` (banco de avaliação do roteamento e dos detectores do Chargar; corpus em `tests/dados/avaliacao/`) `avaliar_visao_concorrencia.py` (prints reais por MCP e concorrência no roteador local; usa GPU) e `avaliar_chargar_modelo.py` (fase 2: o corpus `modelo.jsonl` contra um modelo real com ferramentas simuladas; usa GPU, rodar fora da sessão do agente), `ingerir_tesouraria.py` e `avaliar_tesouraria_piloto.py` (ingestão offline com checkpoint por página e avaliação de 16 perguntas da base RAG da Tesouraria/SEF). Nomes são contrato (tarefas agendadas os chamam). `lab_pc/`: grade do laboratório. `ptt/`: push-to-talk `F9` do microfone do tablet (AutoHotkey, atalho `Chargar-PTT.lnk` no Inicializar). Lista completa: `README.md`.

---
Mudou, criou ou moveu arquivo aqui? Atualize este `context.md` no mesmo commit.
