"""Mostra o uso do executor local por modelo e tipo, e grava o resultado de uma chamada.

Uso: relatorio_uso.py                      -> imprime o relatório
     relatorio_uso.py --resultado ID --acerto-de-primeira S|N --correcoes N
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from central_ia.usage import ReportRow, UsageLog  # noqa: E402

DEFAULT_DB = ROOT / ".central-ia" / "usage.sqlite3"
HEADER = "modelo | tipo | chamadas | avaliadas | acerto 1a | correções (média) | duração (s) | erro"


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def _num(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def _line(row: ReportRow) -> str:
    return (
        f"{row.model} | {row.kind} | {row.calls} | {row.evaluated} | "
        f"{_pct(row.first_try_rate)} | {_num(row.avg_corrections)} | "
        f"{row.avg_duration_s:.1f} | {_pct(row.error_rate)}"
    )


def main(argv: list[str], *, usage_path: Path | None = None) -> int:
    """Imprime o relatório ou grava o resultado de uma chamada; 1 se o id não existe."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resultado", type=int, metavar="ID")
    parser.add_argument("--acerto-de-primeira", choices=("S", "N"))
    parser.add_argument("--correcoes", type=int)
    args = parser.parse_args(argv)
    recording = args.resultado is not None
    if recording and (args.acerto_de_primeira is None or args.correcoes is None):
        parser.error("--resultado exige --acerto-de-primeira e --correcoes")

    log = UsageLog(usage_path or DEFAULT_DB)
    try:
        if recording:
            saved = log.record_outcome(
                args.resultado,
                first_try_ok=args.acerto_de_primeira == "S",
                corrections=args.correcoes,
            )
            print("resultado registrado" if saved else "chamada não encontrada")  # noqa: T201
            return 0 if saved else 1
        rows = log.report()
    finally:
        log.close()
    if not rows:
        print("sem dados")  # noqa: T201
        return 0
    print(HEADER)  # noqa: T201
    for row in rows:
        print(_line(row))  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
