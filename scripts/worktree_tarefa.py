"""Worktree de tarefa para o executor local.

Uso: worktree_tarefa.py criar ID [--base REF]   -> cria e imprime caminho e comando do OpenCode
     worktree_tarefa.py limpeza ID              -> imprime os comandos de limpeza
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from central_ia.worktree import (  # noqa: E402
    WorktreeError,
    cleanup_commands,
    create_worktree,
    opencode_command,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("criar")
    create.add_argument("task_id")
    create.add_argument("--base", default="HEAD")
    cleanup = commands.add_parser("limpeza")
    cleanup.add_argument("task_id")
    return parser


def main(argv: list[str], *, repo: Path | None = None, root: Path | None = None) -> int:
    """Executa um subcomando; 0 sucesso, 1 erro conhecido, 2 uso inválido."""
    args = _parser().parse_args(argv)
    repo = repo or ROOT
    try:
        if args.command == "criar":
            path = create_worktree(repo, args.task_id, root=root, base=args.base)
            print(path)  # noqa: T201
            print(opencode_command(path, args.task_id))  # noqa: T201
        else:
            for line in cleanup_commands(repo, args.task_id, root=root):
                print(line)  # noqa: T201
    except (WorktreeError, ValueError, OSError) as exc:
        print(f"erro: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
