"""Worktree isolada por tarefa: sai de um commit, leva só as skills do executor."""

import re
import shutil
import subprocess
from pathlib import Path

EXECUTOR_SKILLS = ("executor-local", "secure-coding")
FORBIDDEN = ("var", "bench-local", ".central-ia", ".env")
_TASK_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_MAX_ID = 48


class WorktreeError(Exception):
    """Falha ao criar a worktree; nada existente é apagado nem sobrescrito."""


def validate_task_id(task_id: str) -> str:
    """Devolve o id se for minúsculas, dígitos e hífens (até 48); senão ValueError."""
    if len(task_id) > _MAX_ID or not _TASK_ID.fullmatch(task_id):
        raise ValueError("Id de tarefa inválido: use minúsculas, dígitos e hífens (até 48)")
    return task_id


def worktree_path(repo: Path, task_id: str, *, root: Path | None = None) -> Path:
    """Pasta da worktree: `<repo>-wt/<id>` ao lado do repositório, salvo `root`."""
    validate_task_id(task_id)
    return (root or repo.parent / f"{repo.name}-wt") / task_id


def cleanup_commands(repo: Path, task_id: str, *, root: Path | None = None) -> list[str]:
    """Comandos para remover a worktree e a branch da tarefa."""
    path = worktree_path(repo, task_id, root=root)
    return [f'git worktree remove "{path}"', f"git branch -D tarefa/{task_id}"]


_PROTOCOL = (
    "Leia .tarefa/brief.md. Siga este protocolo, sem pular passos. "
    "1) Antes de editar, grave .tarefa/resultado.md com situacao: em_andamento e tentativas: 0. "
    "2) Altere só os arquivos da seção '## Arquivos' e rode os comandos da seção "
    "'## Pronto quando' do brief. "
    "3) Se falharem, corrija e rode de novo, no máximo 3 tentativas. "
    "4) Termine regravando .tarefa/resultado.md com situacao: concluida ou situacao: falhou, "
    "tentativas, testes e arquivos. Nunca encerre sem rodar os testes e gravar esse arquivo. "
    "Formato e limites: skill executor-local."
)


def opencode_command(path: Path, task_id: str) -> str:
    """Linha de PowerShell 5.1 que roda o OpenCode na worktree com o protocolo no prompt."""
    return (
        f"cd \"{path}\"; $env:OPENCODE_DISABLE_CLAUDE_CODE='1'; "
        f'opencode run --standalone --title {task_id} "{_PROTOCOL}"'
    )


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
    )


def create_worktree(
    repo: Path, task_id: str, *, root: Path | None = None, base: str = "HEAD"
) -> Path:
    """Cria a worktree da tarefa a partir de `base`; recusa pasta, branch ou proibidos existentes."""
    path = worktree_path(repo, task_id, root=root)
    branch = f"tarefa/{task_id}"
    if path.exists():
        raise WorktreeError("A pasta da worktree já existe")
    if _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0:
        raise WorktreeError(f"A branch {branch} já existe")
    for skill in EXECUTOR_SKILLS:
        if not (repo / "skills" / skill).is_dir():
            raise WorktreeError(f"Skill do executor ausente: {skill}")
    added = _git(repo, "worktree", "add", "-b", branch, str(path), base)
    if added.returncode != 0:
        raise WorktreeError(f"git worktree add falhou: {added.stderr.strip()}")
    for skill in EXECUTOR_SKILLS:
        shutil.copytree(repo / "skills" / skill, path / ".opencode" / "skills" / skill)
    (path / ".tarefa").mkdir()
    present = [name for name in FORBIDDEN if (path / name).exists()]
    if present:
        cleanup = "; ".join(cleanup_commands(repo, task_id, root=root))
        raise WorktreeError(f"Proibido na worktree: {', '.join(present)}. Limpe com: {cleanup}")
    return path
