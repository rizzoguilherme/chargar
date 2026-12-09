"""Verifica o brief de uma tarefa para o executor local.

Uso: brief.py verificar CAMINHO [--max-tokens N]
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from central_ia.brief import MAX_TOKENS, check_brief, estimate_tokens  # noqa: E402


def main(argv: list[str]) -> int:
    """Imprime `ok (N tokens)` e devolve 0, ou um problema por linha e devolve 1."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)
    check = sub.add_parser("verificar")
    check.add_argument("caminho", type=Path)
    check.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    args = parser.parse_args(argv)

    text = args.caminho.read_text(encoding="utf-8")
    problems = check_brief(text, max_tokens=args.max_tokens)
    if problems:
        for problem in problems:
            print(problem)  # noqa: T201
        return 1
    print(f"ok ({estimate_tokens(text)} tokens)")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
