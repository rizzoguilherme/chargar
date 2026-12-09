"""Benchmark F3 dos modelos locais.

Uso: bench_f3.py avaliar MODELO TAREFA EXECUCAO CAMINHO_WORKTREE --janela INICIO FIM
     bench_f3.py prompt [--saida ARQ]
     bench_f3.py eliminatorios MODELO --verbose ARQ --export ARQ [--janela INICIO FIM]
     bench_f3.py resumo [--arquivo CAMINHO]
"""

import argparse
import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from central_ia.bench import (  # noqa: E402
    MAX_PROMPT_SECONDS,
    MIN_PROMPT_EVAL_COUNT,
    MIN_TOKENS_PER_SECOND,
    MIN_WELL_FORMED,
    best_by_task,
    build_prompt_text,
    gateway_tokens_per_second,
    load_scores,
    load_tool_parts,
    parse_ollama_verbose,
    prompt_truncated,
    rank_models,
    score_run,
    top_for_review,
    well_formed_ratio,
)
from central_ia.omniroute_logs import GatewayLogError, read_gateway_calls  # noqa: E402

TASKS = ("t1_modulo", "t2_refatoracao", "t3_testes")
DEFAULT_DB = Path.home() / ".omniroute" / "storage.sqlite"
DEFAULT_OUT = ROOT / ".central-ia" / "bench-f3" / "resultados.jsonl"
DEFAULT_PROMPT = ROOT / ".central-ia" / "bench-f3" / "prompt-9k.txt"


def _utc(text: str) -> datetime:
    """Hora ISO; sem fuso vale UTC."""
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"hora ISO inválida: {text}") from exc
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def read_text(path: Path) -> str:
    """Lê arquivo de texto aceitando BOM UTF-8 (redirecionamento do PowerShell 5.1)."""
    return path.read_text(encoding="utf-8-sig")


def _prompt(args: argparse.Namespace) -> int:
    """Grava o prompt fictício de ~8.900 tokens."""
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    args.saida.write_text(build_prompt_text(), encoding="utf-8")
    print(f"gravado: {args.saida}")  # noqa: T201
    return 0


def _eliminatorios(args: argparse.Namespace) -> int:
    """Imprime a tabela dos quatro eliminatórios; 1 se algum reprovou ou a entrada é inválida."""
    try:
        stats = parse_ollama_verbose(read_text(args.verbose))
        ratio = well_formed_ratio(load_tool_parts(read_text(args.export)))
        cross = None
        if args.janela:
            cross = gateway_tokens_per_second(read_gateway_calls(args.db, *args.janela))
    except KeyError as exc:
        print(f"erro: campo ausente no --verbose: {exc.args[0]}", file=sys.stderr)  # noqa: T201
        return 1
    except (OSError, ValueError, GatewayLogError) as exc:
        print(f"erro: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    count, read_rate = stats["prompt eval count"], stats["prompt eval rate"]
    read_seconds = count / read_rate if read_rate > 0 else float("inf")
    rate = stats["eval rate"]
    rows = [
        ("contexto 32k", f"{count:.0f} tokens lidos", f">= {MIN_PROMPT_EVAL_COUNT}", not prompt_truncated(count)),
        ("geração", f"{rate:.2f} tokens/s", f">= {MIN_TOKENS_PER_SECOND}", rate >= MIN_TOKENS_PER_SECOND),
        ("leitura do prompt", f"{read_seconds:.1f} s", f"<= {MAX_PROMPT_SECONDS}", read_seconds <= MAX_PROMPT_SECONDS),
        ("chamadas bem formadas", f"{ratio:.0%}", f">= {MIN_WELL_FORMED:.0%}", ratio >= MIN_WELL_FORMED),
    ]  # fmt: skip
    print("criterio | medido | limite | passou")  # noqa: T201
    for name, measured, limit, ok in rows:
        print(f"{name} | {measured} | {limit} | {'sim' if ok else 'não'}")  # noqa: T201
    if cross is not None:
        print(f"conferência (gateway, limite inferior): {cross:.2f} tokens/s")  # noqa: T201
    return 0 if all(row[3] for row in rows) else 1


def _avaliar(args: argparse.Namespace) -> int:
    """Confere a janela do gateway e grava a nota; 1 se a janela não tem só o modelo pedido."""
    start, end = args.janela
    try:
        calls = read_gateway_calls(args.db, start, end)
    except GatewayLogError as exc:
        print(f"erro: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    # falhas (500 de carga, 499 de cancelamento) são gravadas com o nome do combo no lugar do modelo
    served = [call for call in calls if call.status == 200]
    others = sorted({call.model for call in served if call.model != args.modelo})
    if others:
        print(  # noqa: T201
            f"recusado: a janela tem chamadas de outro modelo ({', '.join(others)})",
            file=sys.stderr,
        )
        return 1
    if not served:
        print(  # noqa: T201
            f"recusado: a janela não tem chamada do modelo {args.modelo}",
            file=sys.stderr,
        )
        return 1
    try:
        score = score_run(args.worktree, args.modelo, args.tarefa, args.execucao)
    except OSError as exc:
        print(f"erro: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    with args.saida.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(score), ensure_ascii=False) + "\n")
    print("ok")  # noqa: T201
    return 0


def _resumo(args: argparse.Namespace) -> int:
    """Tabela modelo × tarefa, melhor por tarefa e os modelos para revisar o diff."""
    try:
        scores = load_scores(args.arquivo)
    except (OSError, ValueError, TypeError) as exc:
        print(f"erro: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    ranks = rank_models(scores)
    print("modelo | " + " | ".join(TASKS) + " | total")  # noqa: T201
    for rank in ranks:
        cells = [
            f"{rank.por_tarefa[task]:.2f}" if task in rank.por_tarefa else "-" for task in TASKS
        ]
        print(f"{rank.modelo} | " + " | ".join(cells) + f" | {rank.total:.2f}")  # noqa: T201
    print("melhor por tarefa:")  # noqa: T201
    for task, model in best_by_task(ranks).items():
        print(f"  {task}: {model}")  # noqa: T201
    print("revisar diff: " + ", ".join(top_for_review(ranks)))  # noqa: T201
    return 0


def main(argv: list[str]) -> int:
    """Executa o subcomando pedido."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)
    avaliar = sub.add_parser("avaliar")
    avaliar.add_argument("modelo")
    avaliar.add_argument("tarefa", choices=TASKS)
    avaliar.add_argument("execucao", type=int)
    avaliar.add_argument("worktree", type=Path)
    avaliar.add_argument("--janela", nargs=2, type=_utc, metavar=("INICIO", "FIM"), required=True)
    avaliar.add_argument("--db", type=Path, default=DEFAULT_DB)
    avaliar.add_argument("--saida", type=Path, default=DEFAULT_OUT)
    prompt = sub.add_parser("prompt")
    prompt.add_argument("--saida", type=Path, default=DEFAULT_PROMPT)
    elim = sub.add_parser("eliminatorios")
    elim.add_argument("modelo")
    elim.add_argument("--verbose", type=Path, required=True)
    elim.add_argument("--export", type=Path, required=True)
    elim.add_argument("--janela", nargs=2, type=_utc, metavar=("INICIO", "FIM"))
    elim.add_argument("--db", type=Path, default=DEFAULT_DB)
    resumo = sub.add_parser("resumo")
    resumo.add_argument("--arquivo", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    handlers = {
        "avaliar": _avaliar,
        "prompt": _prompt,
        "eliminatorios": _eliminatorios,
        "resumo": _resumo,
    }
    return handlers[args.comando](args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
