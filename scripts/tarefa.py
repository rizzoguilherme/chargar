"""Mede uma tarefa: tokens do coordenador (Claude/Codex) e chamadas do executor (OmniRoute).

Uso: tarefa.py inicio ID --tipo T --modo delegada|direta --sensibilidade publica|interna
     tarefa.py fim ID --situacao concluida|abandonada   -> fecha e importa a janela
     tarefa.py importar ID                              -> reimporta a janela (sem duplicar)
     tarefa.py relatorio [ID]                           -> resumo da tarefa ou comparação por tipo

Codex: inicio exige --coordenador codex --codex-session-id UUID --codex-rollout ARQUIVO
       --codex-cwd PASTA. fim/importar recuperam o vínculo persistido.
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from central_ia.claude_usage import CoordinatorTurn, project_dir, read_coordinator_turns  # noqa: E402
from central_ia.codex_usage import read_codex_turns  # noqa: E402
from central_ia.omniroute_logs import GatewayCall, GatewayLogError, read_gateway_calls  # noqa: E402
from central_ia.task_ledger import (  # noqa: E402
    MODES,
    SENSITIVITIES,
    SOURCES,
    STATUSES,
    TaskLedger,
    TaskLedgerError,
    TaskRecord,
    TaskSummary,
)
from central_ia.usage import KINDS  # noqa: E402

DEFAULT_DB = ROOT / ".central-ia" / "usage.sqlite3"
DEFAULT_OMNIROUTE = Path.home() / ".omniroute" / "storage.sqlite"
DEFAULT_PROJECTS = Path.home() / ".claude" / "projects"
HEADER = "tipo | modo | tarefas | média"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("inicio")
    start.add_argument("task_id")
    start.add_argument("--tipo", required=True, choices=KINDS)
    start.add_argument("--modo", required=True, choices=MODES)
    start.add_argument("--sensibilidade", required=True, choices=SENSITIVITIES)
    start.add_argument("--coordenador", default="claude", choices=SOURCES)
    start.add_argument("--codex-session-id")
    start.add_argument("--codex-rollout")
    start.add_argument("--codex-cwd")
    finish = commands.add_parser("fim")
    finish.add_argument("task_id")
    finish.add_argument("--situacao", required=True, choices=STATUSES[1:])
    reimport = commands.add_parser("importar")
    reimport.add_argument("task_id")
    report = commands.add_parser("relatorio")
    report.add_argument("task_id", nargs="?")
    return parser


def _summary_lines(summary: TaskSummary) -> list[str]:
    task = summary.task
    models = ", ".join(summary.executor_models) or "-"
    return [
        f"tarefa {task.task_id} | {task.kind} | {task.mode} | {task.sensitivity} | {task.status}",
        f"janela {task.started_at.isoformat()} -> "
        f"{task.finished_at.isoformat() if task.finished_at else 'aberta'}",
        f"coordenador: {summary.coordinator_total} tokens em {summary.coordinator_turns} turnos "
        f"(entrada {summary.input_tokens}, escrita de cache {summary.cache_write_tokens}, "
        f"leitura de cache {summary.cache_read_tokens}, saída {summary.output_tokens})",
        f"executor: {summary.executor_calls} chamadas, {summary.executor_failures} falhas, "
        f"{summary.executor_fallbacks} fallbacks, tokens {summary.executor_tokens_in} entrada / "
        f"{summary.executor_tokens_out} saída | modelos: {models}",
    ]


def main(
    argv: list[str],
    *,
    usage_path: Path | None = None,
    omniroute_db: Path | None = None,
    claude_projects: Path | None = None,
    cwd: Path | None = None,
    now: datetime | None = None,
) -> int:
    """Executa um subcomando; 0 sucesso, 1 erro conhecido, 2 uso inválido."""
    args = _parser().parse_args(argv)
    now = now or datetime.now(UTC)

    def collect(
        task: TaskRecord, until: datetime
    ) -> tuple[list[GatewayCall], list[CoordinatorTurn]]:
        calls = read_gateway_calls(omniroute_db or DEFAULT_OMNIROUTE, task.started_at, until)
        if task.coordinator_source == "codex":
            if not all(
                (task.coordinator_rollout, task.coordinator_session_id, task.coordinator_cwd)
            ):
                raise ValueError("Vínculo Codex persistido incompleto")
            turns = read_codex_turns(
                Path(task.coordinator_rollout),
                task.started_at,
                until,
                session_id=task.coordinator_session_id,
                cwd=Path(task.coordinator_cwd),
            )
        else:
            project = project_dir(
                claude_projects or DEFAULT_PROJECTS,
                Path(task.coordinator_cwd) if task.coordinator_cwd else cwd or ROOT,
            )
            turns = read_coordinator_turns(project, task.started_at, until)
        return calls, turns

    try:
        ledger = TaskLedger(usage_path or DEFAULT_DB)
    except TaskLedgerError as exc:
        print(f"erro: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    try:
        if args.command == "inicio":
            ledger.start(
                args.task_id,
                kind=args.tipo,
                mode=args.modo,
                sensitivity=args.sensibilidade,
                now=now,
                coordinator_source=args.coordenador,
                coordinator_session_id=args.codex_session_id,
                coordinator_rollout=args.codex_rollout,
                coordinator_cwd=args.codex_cwd if args.coordenador == "codex" else str(cwd or ROOT),
            )
            print(f"tarefa {args.task_id} aberta")  # noqa: T201
        elif args.command in ("fim", "importar"):
            task = ledger.get(args.task_id)
            if task is None:
                raise TaskLedgerError("Tarefa não encontrada")
            if args.command == "fim":
                if task.status != "aberta":
                    raise TaskLedgerError("Tarefa já fechada")
                calls, turns = collect(task, now)
            else:
                if task.finished_at is None:
                    raise TaskLedgerError("Tarefa aberta: use fim")
                calls, turns = collect(task, task.finished_at)
            new_calls, new_turns = ledger.import_records(
                args.task_id,
                calls=calls,
                turns=turns,
                finish_status=args.situacao if args.command == "fim" else None,
                now=now,
            )
            print(f"importados: {new_turns} turnos, {new_calls} chamadas")  # noqa: T201
        elif args.task_id:
            for line in _summary_lines(ledger.summary(args.task_id)):
                print(line)  # noqa: T201
        else:
            rows = ledger.compare_by_kind()
            if not rows:
                print("sem tarefas concluídas")  # noqa: T201
                return 0
            print(HEADER)  # noqa: T201
            for row in rows:
                print(  # noqa: T201
                    f"{row.kind} | {row.mode} | {row.tasks} | {row.avg_coordinator_total:.0f}"
                )
    except GatewayLogError as exc:
        print(f"erro no OmniRoute: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    except (TaskLedgerError, ValueError, OSError) as exc:
        print(f"erro: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    finally:
        ledger.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
