"""Guarda de CI: nenhum PR pode tocar arquivo proibido (a coleira do agente de Chamados).

Falha o check se o PR mexer no gate de escrita, nas regras, no CI, nos segredos, na skill do ciclo
ou no próprio ferramental do Chamado. Vale para QUALQUER branch: o nome dela vem do PR, ou seja,
do agente, e decidir por ele deixaria o agente fugir da guarda só trocando o nome.

Este script só é confiável se rodar a partir da base (workflow `pull_request_target`, checkout da
base); o PR entra apenas como ref de dado, via `GUARD_HEAD`. Nunca execute arquivo do PR.
A saída do script É a mensagem do CI: por isso `print`, e só com caminhos, nunca conteúdo.

Uso: GUARD_BASE=<ref da base> GUARD_HEAD=<ref do PR> python scripts/checar_proibidos.py
Devolve 0 ok, 1 proibido, 2 erro (inclusive ambiente incompleto: falha fechado).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping

# Barra final = prefixo de pasta (casa no limite de segmento); sem barra = arquivo exato.
FORBIDDEN: tuple[str, ...] = (
    "central_ia/write_gate.py",
    "docs/seguranca-excecoes.md",
    "AGENTS.md",
    ".env/",
    ".github/",
    "skills/ciclo-autocorrecao/",
    # Dão execução no PC do operador ou instrução a outros agentes (hooks, skills, deploy).
    ".claude/",
    ".agents/",
    "deploy/",
    # Afrouxar estes enfraquece o ci.yml sem tocar em .github/.
    ".pre-commit-config.yaml",
    "pyproject.toml",
    ".semgrepignore",
    # A coleira inclui quem a aplica: o agente não pode afrouxar redator, cliente, guarda nem testes.
    "central_ia/chamado_redacao.py",
    "central_ia/chamados.py",
    "central_ia/chamado_tools.py",
    "scripts/checar_proibidos.py",
    "tests/test_chamado_redacao.py",
    "tests/test_chamados.py",
    "tests/test_chamado_tools.py",
    "tests/test_checar_proibidos.py",
    # O Runner é o juiz do E2E (login e bot aceitos); a skill de revisão é a segunda trava.
    "central_ia/runner_e2e.py",
    "tests/test_runner_e2e.py",
    "scripts/registrar-tarefa-runner.ps1",
    "skills/code-review/",
    "central_ia/__init__.py",  # carregado na partida do Runner
)

_DRIVE = re.compile(r"^[a-z]:")
# Instruções de agente valem em qualquer pasta (AGENTS.md de subpasta também é lido pelo agente).
# Pastas da raiz onde o agente pode escrever; tudo o mais na raiz (pasta nova, dotfile, .py) é proibido.
_ROOT_DIRS = frozenset(
    {"central_ia", "scripts", "tests", "docs", "examples", "pilots", "firmware", "assets", "skills"}
)
_ROOT_FILE_SUFFIXES = (".md", ".txt")
_ANYWHERE = frozenset({"agents.md", "claude.md"})


def _is_forbidden(path: str) -> bool:
    """Diz se um caminho do diff cai na lista; traversal e caminho absoluto contam como suspeitos."""
    norm = path.replace("\\", "/").lower()
    if norm.startswith("/") or _DRIVE.match(norm):
        return True
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if ".." in parts:
        return True
    joined = "/".join(parts)
    if parts and parts[-1] in _ANYWHERE:
        return True
    # Lista fechada da raiz: `python -m` põe a raiz no sys.path, então qualquer pasta, pacote, .py ou
    # .pth novo nela taparia a stdlib ou uma dependência e rodaria código do agente na partida do Runner.
    if len(parts) == 1:
        if not parts[0].endswith(_ROOT_FILE_SUFFIXES):
            return True
    elif parts[0] not in _ROOT_DIRS:
        return True
    for rule in FORBIDDEN:
        rule = rule.lower()
        if rule.endswith("/"):
            # `joined == pasta` pega symlink/arquivo com o nome exato da pasta (sem a barra final).
            if joined == rule[:-1] or joined.startswith(rule):
                return True
        elif joined == rule:
            return True
    return False


def touches_forbidden(paths: Iterable[str]) -> list[str]:
    """Devolve, sem repetir e na ordem de entrada, os caminhos que tocam um proibido.

    Compara sem diferenciar maiúsculas (Windows e macOS não diferenciam) e normaliza `\\` e `./`.
    """
    seen: dict[str, None] = {}
    for path in paths:
        if _is_forbidden(path):
            seen.setdefault(path)
    return list(seen)


def _ref(env: Mapping[str, str], name: str) -> str | None:
    """Lê uma ref do ambiente; vazia ou começando com `-` (opção do git) vira None."""
    value = env.get(name, "")
    return value if value and not value.startswith("-") else None


def main(
    env: Mapping[str, str] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Roda a guarda; `env` e `run` são injetáveis para teste.

    Falha fechado: sem as duas refs, ou se o git não responder, devolve 2 em vez de deixar passar.
    """
    env = os.environ if env is None else env
    base, head = _ref(env, "GUARD_BASE"), _ref(env, "GUARD_HEAD")
    if base is None or head is None:
        print("ERRO: GUARD_BASE e GUARD_HEAD sao obrigatorias; guarda nao verificada.")  # noqa: T201
        return 2
    # --no-renames: rename aparece como apagado + criado, então mover um proibido para fora é pego.
    # -z: caminhos crus, sem aspas do git para nomes não ASCII.
    cmd = ["git", "diff", "--name-only", "-z", "--no-renames", f"{base}...{head}"]
    try:
        result = run(cmd, capture_output=True, text=True, check=False)
    except OSError as exc:
        print(f"ERRO: nao consegui rodar o git ({exc}); guarda nao verificada.")  # noqa: T201
        return 2
    if result.returncode != 0:
        print(f"ERRO: git diff falhou (rc {result.returncode}); guarda nao verificada.")  # noqa: T201
        return 2
    offenders = touches_forbidden(p for p in result.stdout.split("\0") if p)
    if offenders:
        print("PR toca caminho proibido:")  # noqa: T201
        for path in offenders:
            print(f"  {path}")  # noqa: T201
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
