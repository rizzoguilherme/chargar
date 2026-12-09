"""Benchmark F3: avaliação das execuções (testes, ruff, tentativas, mutantes) e eliminatórios."""

import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from central_ia.omniroute_logs import GatewayCall

ROOT = Path(__file__).resolve().parent.parent
BENCH_DIR = Path("examples") / "bench_f3"
COMMAND_TIMEOUT_S = 300
_ATTEMPTS_RE = re.compile(r"^tentativas:\s*(\d+)\s*$", re.MULTILINE)
_BACKTICKED_RE = re.compile(r"`([^`\n]+)`")

MIN_TOKENS_PER_SECOND = 15.0
MIN_WELL_FORMED = 0.90
CONTEXT_TOKENS = 32768
MIN_PROMPT_EVAL_COUNT = 8000
# 6.000 de brief + 2.919 do system prompt, arredondado
PROMPT_BUDGET_TOKENS = 8900
# PROPOSTA: a spec não fixa o limite de leitura de prompt; o operador confirma ou troca.
MAX_PROMPT_SECONDS = 60.0

_VERBOSE_FIELDS = ("prompt eval count", "prompt eval rate", "eval count", "eval rate")
_PERMISSION_REJECTED = "permission.rejected"

# (texto antigo, texto novo) aplicados ao inventory.py original; ficam aqui, fora da árvore das
# tarefas, para não aparecerem ao executor.
MUTATIONS: tuple[tuple[str, str], ...] = (
    ("qty < limit", "qty <= limit"),
    (
        '        if self._items.get(name, 0) < quantity:\n            raise ValueError("saldo insuficiente")\n',
        "",
    ),
    ("sum(self._items.values())", "sum(list(self._items.values())[:-1])"),
)


@dataclass(frozen=True)
class RunScore:
    """Nota automática de uma execução de um modelo numa tarefa."""

    modelo: str
    tarefa: str
    execucao: int
    testes_ok: bool
    ruff_ok: bool
    tentativas: int | None
    sem_resultado: bool
    mutantes_mortos: int | None


def parse_attempts(resultado_md: str | None) -> int | None:
    """Lê `tentativas: N` do `resultado.md`; `None` se o texto falta ou não tem a linha."""
    if resultado_md is None:
        return None
    match = _ATTEMPTS_RE.search(resultado_md)
    return int(match.group(1)) if match else None


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str] | None:
    """Roda o comando sem shell; `None` se estourar o tempo."""
    try:
        return subprocess.run(  # noqa: S603
            args,
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return None


def _done_commands(brief: str) -> list[list[str]]:
    """Comandos entre crases da seção `## Pronto quando`, com `python`/`ruff` do interpretador atual."""
    section = brief.partition("## Pronto quando")[2]
    commands: list[list[str]] = []
    for span in _BACKTICKED_RE.findall(section):
        words = shlex.split(span)
        if words[0] == "python":
            commands.append([sys.executable, *words[1:]])
        elif words[0] == "ruff":
            commands.append([sys.executable, "-m", "ruff", *words[1:]])
    return commands


def _passes(command: list[str], cwd: Path) -> bool:
    result = _run(command, cwd)
    return result is not None and result.returncode == 0


def kill_mutants(test_file: Path, original: Path, workdir: Path) -> int:
    """Quantas das mutações fixas de `inventory.py` o teste do modelo reprova (0 a 3)."""
    package = workdir / BENCH_DIR / "t3_testes"
    package.mkdir(parents=True)
    for folder in (package.parent, package):
        (folder / "__init__.py").write_text("", encoding="utf-8")
    shutil.copyfile(test_file, package / "test_inventory.py")
    command = [sys.executable, "-m", "unittest", "examples.bench_f3.t3_testes.test_inventory"]

    source = original.read_text(encoding="utf-8")
    (package / "inventory.py").write_text(source, encoding="utf-8")
    if not _passes(command, workdir):
        return 0

    killed = 0
    for old, new in MUTATIONS:
        (package / "inventory.py").write_text(source.replace(old, new, 1), encoding="utf-8")
        if not _passes(command, workdir):
            killed += 1
    return killed


def score_run(worktree: Path, modelo: str, tarefa: str, execucao: int) -> RunScore:
    """Roda os comandos de `## Pronto quando` do brief da tarefa na worktree e lê `resultado.md`."""
    brief = (worktree / BENCH_DIR / tarefa / "brief.md").read_text(encoding="utf-8")
    tests_ok = True
    ruff_ok = True
    for command in _done_commands(brief):
        ok = _passes(command, worktree)
        if "ruff" in command:
            ruff_ok = ruff_ok and ok
        else:
            tests_ok = tests_ok and ok

    result_path = worktree / ".tarefa" / "resultado.md"
    result_text = result_path.read_text(encoding="utf-8") if result_path.is_file() else None

    mutants: int | None = None
    if tarefa == "t3_testes":
        test_file = worktree / BENCH_DIR / tarefa / "test_inventory.py"
        if test_file.is_file():
            original = ROOT / BENCH_DIR / "t3_testes" / "inventory.py"
            with tempfile.TemporaryDirectory() as scratch:
                mutants = kill_mutants(test_file, original, Path(scratch) / "work")
        else:
            mutants = 0

    return RunScore(
        modelo=modelo,
        tarefa=tarefa,
        execucao=execucao,
        testes_ok=tests_ok,
        ruff_ok=ruff_ok,
        tentativas=parse_attempts(result_text),
        sem_resultado=result_text is None,
        mutantes_mortos=mutants,
    )


@dataclass(frozen=True)
class ToolPart:
    """Chamada de ferramenta de um export do OpenCode: nome e estado (`completed` ou tipo do erro)."""

    nome: str
    estado: str


def generation_rate(eval_count: int, eval_duration_ns: int) -> float:
    """Tokens por segundo de geração; `ValueError` se a duração não for positiva."""
    if eval_duration_ns <= 0:
        raise ValueError("duração de geração deve ser positiva")
    return eval_count / (eval_duration_ns / 1_000_000_000)


def parse_ollama_verbose(text: str) -> dict[str, float]:
    """Lê contagens e taxas do que `ollama run --verbose` imprime; `KeyError` com o campo ausente."""
    values: dict[str, float] = {}
    for field in _VERBOSE_FIELDS:
        match = re.search(rf"^{field}:\s*([\d.]+)", text, re.MULTILINE)
        if match is None:
            raise KeyError(field)
        values[field] = float(match.group(1))
    return values


def prompt_truncated(prompt_eval_count: float) -> bool:
    """True se o Ollama leu menos tokens que o mínimo: o prompt de ~8,9k foi truncado."""
    return prompt_eval_count < MIN_PROMPT_EVAL_COUNT


def well_formed_ratio(parts: list[ToolPart]) -> float:
    """Fração de chamadas bem formadas; negada por permissão conta como bem formada."""
    if not parts:
        raise ValueError("nenhuma chamada de ferramenta")
    good = sum(1 for part in parts if part.estado in ("completed", _PERMISSION_REJECTED))
    return good / len(parts)


def load_tool_parts(export_json: str) -> list[ToolPart]:
    """Chamadas de ferramenta de um `opencode session export` (partes `tool` das mensagens `assistant`)."""
    parts: list[ToolPart] = []
    for message in json.loads(export_json)["messages"]:
        if message.get("type") != "assistant":
            continue
        for item in message.get("content", []):
            if item.get("type") != "tool":
                continue
            state = item["state"]
            if state["status"] == "completed":
                estado = "completed"
            else:
                estado = state.get("error", {}).get("type") or state["status"]
            parts.append(ToolPart(nome=item["name"], estado=estado))
    return parts


def gateway_tokens_per_second(calls: list[GatewayCall]) -> float | None:
    """Conferência cruzada: tokens de saída ÷ tempo das chamadas 200.

    Inclui a leitura do prompt, logo é limite inferior da taxa de geração; `None` sem chamada útil.
    """
    served = [call for call in calls if call.status == 200 and call.duration_ms > 0]
    seconds = sum(call.duration_ms for call in served) / 1000
    return sum(call.tokens_out for call in served) / seconds if seconds else None


def build_prompt_text() -> str:
    """Texto fictício de ~`PROMPT_BUDGET_TOKENS` tokens (`ceil(len/4)`) para o `ollama run --verbose`."""
    target = PROMPT_BUDGET_TOKENS * 4
    lines: list[str] = []
    size = 0
    number = 0
    while size < target:
        number += 1
        line = f"Registro {number:05d}: o item fictício {number} foi conferido no depósito de testes.\n"
        lines.append(line)
        size += len(line)
    return "".join(lines)[:target]


# PROPOSTA: o operador confirma os pesos da nota (testes 0,5 / ruff 0,2 / tentativas 0,3).
WEIGHT_TESTS = 0.5
WEIGHT_RUFF = 0.2
WEIGHT_ATTEMPTS = 0.3
MAX_ATTEMPTS = 3
MUTANTS_TOTAL = len(MUTATIONS)
MAX_REVIEW = 3
MIN_REVIEW = 2


@dataclass(frozen=True)
class ModelRank:
    """Nota média de um modelo: por tarefa (média das execuções) e total (média das tarefas)."""

    modelo: str
    por_tarefa: dict[str, float]
    total: float


def run_grade(score: RunScore) -> float:
    """Nota de uma execução (0 a 1); tentativas ausentes ou fora de 1..3 contam como 3."""
    if score.tarefa == "t3_testes":
        tests = (score.mutantes_mortos or 0) / MUTANTS_TOTAL if score.testes_ok else 0.0
    else:
        tests = float(score.testes_ok)
    attempts = score.tentativas
    if attempts is None or not 1 <= attempts <= MAX_ATTEMPTS:
        attempts = MAX_ATTEMPTS
    attempts_part = 1 - (attempts - 1) / (MAX_ATTEMPTS - 1)
    return WEIGHT_TESTS * tests + WEIGHT_RUFF * score.ruff_ok + WEIGHT_ATTEMPTS * attempts_part


def rank_models(scores: list[RunScore]) -> list[ModelRank]:
    """Ranking por total decrescente (empate: nome do modelo)."""
    grades: dict[str, dict[str, list[float]]] = {}
    for score in scores:
        grades.setdefault(score.modelo, {}).setdefault(score.tarefa, []).append(run_grade(score))
    ranks = []
    for modelo, tasks in grades.items():
        per_task = {task: sum(values) / len(values) for task, values in tasks.items()}
        ranks.append(ModelRank(modelo, per_task, sum(per_task.values()) / len(per_task)))
    return sorted(ranks, key=lambda rank: (-rank.total, rank.modelo))


def best_by_task(ranks: list[ModelRank], chamadas: dict[str, int] | None = None) -> dict[str, str]:
    """Melhor modelo por tarefa; empate: maior total, depois menos chamadas, depois nome."""
    calls = chamadas or {}
    best: dict[str, str] = {}
    for task in sorted({task for rank in ranks for task in rank.por_tarefa}):
        candidates = [rank for rank in ranks if task in rank.por_tarefa]
        winner = min(
            candidates,
            key=lambda rank: (
                -rank.por_tarefa[task],
                -rank.total,
                calls.get(rank.modelo, 0),
                rank.modelo,
            ),
        )
        best[task] = winner.modelo
    return best


def top_for_review(ranks: list[ModelRank], n: int = MAX_REVIEW) -> list[str]:
    """Os `n` primeiros por total: no máximo 3 e, com 2 ou mais modelos, no mínimo 2."""
    count = min(max(n, MIN_REVIEW), MAX_REVIEW)
    return [
        rank.modelo for rank in sorted(ranks, key=lambda rank: (-rank.total, rank.modelo))[:count]
    ]


def load_scores(path: Path) -> list[RunScore]:
    """Lê o `resultados.jsonl` (uma execução por linha, linhas em branco ignoradas)."""
    with path.open(encoding="utf-8-sig") as handle:
        return [RunScore(**json.loads(line)) for line in handle if line.strip()]
