"""Envia especificação e testes ao executor local, guarda a resposta fora do git e registra o uso.

Uso: chamar_executor.py ESPECIFICACAO TESTES [SAIDA] --tipo TIPO. Sem SAIDA, grava em
`.central-ia/executor-out/<nome da especificação>.resposta.txt`. Exige a chave no ambiente.
"""

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from central_ia.adapters import Agent  # noqa: E402
from central_ia.local_agent import LocalAgent  # noqa: E402
from central_ia.usage import KINDS, UsageLog  # noqa: E402

DEFAULT_DB = ROOT / ".central-ia" / "usage.sqlite3"


def main(argv: list[str], *, agent: Agent | None = None, usage_path: Path | None = None) -> int:
    """Chama o executor, imprime status, modelo e registro; devolve 0 só se respondeu."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("tests", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--tipo", required=True, choices=KINDS)
    args = parser.parse_args(argv)

    spec = args.spec.read_text(encoding="utf-8")
    tests = args.tests.read_text(encoding="utf-8")
    default = ROOT / ".central-ia" / "executor-out" / f"{args.spec.stem}.resposta.txt"
    out = args.output or default
    prompt = f"{spec}\n\nTestes que devem passar:\n\n```python\n{tests}\n```\n"

    executor = agent or LocalAgent()
    started = time.monotonic()
    reply = executor.invoke(prompt, timeout=280)
    duration = time.monotonic() - started

    print("status =", reply.status, "| error_code =", reply.error_code)  # noqa: T201
    print("modelo que respondeu =", reply.model or "não informado")  # noqa: T201
    if reply.content:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(reply.content, encoding="utf-8")
        print("resposta salva em", out)  # noqa: T201

    log = UsageLog(usage_path or DEFAULT_DB)
    try:
        call_id = log.record_call(
            agent=executor.name,
            model=reply.model,
            kind=args.tipo,
            duration_s=duration,
            status=reply.status,
            error_code=reply.error_code,
            prompt_bytes=len(prompt.encode("utf-8")),
            response_bytes=len((reply.content or "").encode("utf-8")),
        )
    finally:
        log.close()
    print(f"registro #{call_id}" if call_id else "registro não gravado")  # noqa: T201
    return 0 if reply.status == "available" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
