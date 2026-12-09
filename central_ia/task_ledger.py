"""Livro de tarefas: janelas de trabalho com tokens do coordenador e chamadas do executor."""

import re
import sqlite3
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from central_ia.claude_usage import CoordinatorTurn
from central_ia.codex_usage import CodexTurn, validate_rollout
from central_ia.omniroute_logs import GatewayCall
from central_ia.usage import KINDS

MODES = ("delegada", "direta")
SENSITIVITIES = ("publica", "interna")
STATUSES = ("aberta", "concluida", "abandonada")
SOURCES = ("claude", "codex")

_MIGRATIONS = (
    (
        "tasks",
        "coordinator_source",
        "ALTER TABLE tasks ADD COLUMN coordinator_source TEXT NOT NULL DEFAULT 'claude'",
    ),
    ("tasks", "coordinator_session_id", "ALTER TABLE tasks ADD COLUMN coordinator_session_id TEXT"),
    ("tasks", "coordinator_rollout", "ALTER TABLE tasks ADD COLUMN coordinator_rollout TEXT"),
    ("tasks", "coordinator_cwd", "ALTER TABLE tasks ADD COLUMN coordinator_cwd TEXT"),
    (
        "coordinator_turns",
        "usage_fingerprint",
        "ALTER TABLE coordinator_turns ADD COLUMN usage_fingerprint TEXT",
    ),
)

_TASK_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS tasks (
        task_id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        mode TEXT NOT NULL,
        sensitivity TEXT NOT NULL,
        status TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gateway_calls (
        call_id TEXT PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES tasks(task_id),
        timestamp TEXT NOT NULL,
        model TEXT NOT NULL,
        provider TEXT NOT NULL,
        combo_name TEXT,
        combo_step INTEGER,
        status INTEGER NOT NULL,
        error_type TEXT,
        duration_ms INTEGER NOT NULL,
        tokens_in INTEGER NOT NULL,
        tokens_out INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS coordinator_turns (
        message_id TEXT PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES tasks(task_id),
        timestamp TEXT NOT NULL,
        model TEXT NOT NULL,
        input_tokens INTEGER NOT NULL,
        cache_write_tokens INTEGER NOT NULL,
        cache_read_tokens INTEGER NOT NULL,
        output_tokens INTEGER NOT NULL
    )
    """,
)


class TaskLedgerError(Exception):
    """Erro do livro de tarefas."""


class TaskExistsError(TaskLedgerError):
    """Já existe tarefa com esse id."""


class TaskNotFoundError(TaskLedgerError):
    """Tarefa não encontrada."""


class TaskClosedError(TaskLedgerError):
    """Tarefa já fechada."""


@dataclass(frozen=True)
class TaskRecord:
    """Uma tarefa registrada."""

    task_id: str
    kind: str
    mode: str
    sensitivity: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    coordinator_source: str = "claude"
    coordinator_session_id: str | None = None
    coordinator_rollout: str | None = None
    coordinator_cwd: str | None = None


@dataclass(frozen=True)
class TaskSummary:
    """Tokens do coordenador e chamadas do executor de uma tarefa."""

    task: TaskRecord
    coordinator_turns: int
    input_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    output_tokens: int
    coordinator_total: int
    executor_calls: int
    executor_failures: int
    executor_fallbacks: int
    executor_tokens_in: int
    executor_tokens_out: int
    executor_models: tuple[str, ...]


@dataclass(frozen=True)
class KindComparison:
    """Média de tokens do coordenador por tipo e modo, só de tarefas concluídas."""

    kind: str
    mode: str
    tasks: int
    avg_coordinator_total: float


def _check_choice(value: str, choices: tuple[str, ...], name: str) -> None:
    if value not in choices:
        raise ValueError(f"{name} inválido")


def _timestamp(now: datetime | None) -> str:
    if now is None:
        now = datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Data sem fuso horário")
    return now.astimezone(UTC).isoformat()


def _record(row: tuple) -> TaskRecord:
    task_id, kind, mode, sensitivity, status, started_at, finished_at, *binding = row
    return TaskRecord(
        task_id=task_id,
        kind=kind,
        mode=mode,
        sensitivity=sensitivity,
        status=status,
        started_at=datetime.fromisoformat(started_at),
        finished_at=datetime.fromisoformat(finished_at) if finished_at else None,
        coordinator_source=binding[0],
        coordinator_session_id=binding[1],
        coordinator_rollout=binding[2],
        coordinator_cwd=binding[3],
    )


class TaskLedger:
    """Tarefas, turnos do coordenador e chamadas do executor no banco de uso."""

    def __init__(self, path: Path):
        self._lock = threading.Lock()
        try:
            self._connection = sqlite3.connect(path, check_same_thread=False)
        except sqlite3.Error as exc:
            raise TaskLedgerError("Não foi possível abrir o livro de tarefas") from exc
        try:
            for statement in _SCHEMA:
                self._connection.execute(statement)
            columns = {
                "tasks": {row[1] for row in self._connection.execute("PRAGMA table_info(tasks)")},
                "coordinator_turns": {
                    row[1]
                    for row in self._connection.execute("PRAGMA table_info(coordinator_turns)")
                },
            }
            for table, column, statement in _MIGRATIONS:
                if column not in columns[table]:
                    self._connection.execute(statement)
            self._connection.commit()
        except sqlite3.Error as exc:
            self._connection.close()
            raise TaskLedgerError("Não foi possível preparar o livro de tarefas") from exc

    def _get(self, task_id: str) -> TaskRecord | None:
        row = self._connection.execute(
            "SELECT task_id, kind, mode, sensitivity, status, started_at, finished_at, "
            "coordinator_source, coordinator_session_id, coordinator_rollout, coordinator_cwd "
            "FROM tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        return _record(row) if row else None

    def _require(self, task_id: str) -> TaskRecord:
        record = self._get(task_id)
        if record is None:
            raise TaskNotFoundError("Tarefa não encontrada")
        return record

    def start(
        self,
        task_id: str,
        *,
        kind: str,
        mode: str,
        sensitivity: str,
        now: datetime | None = None,
        coordinator_source: str = "claude",
        coordinator_session_id: str | None = None,
        coordinator_rollout: str | None = None,
        coordinator_cwd: str | None = None,
    ) -> TaskRecord:
        """Abre uma tarefa nova."""
        if not _TASK_ID.fullmatch(task_id):
            raise ValueError("Id de tarefa inválido")
        _check_choice(kind, KINDS, "Tipo")
        _check_choice(mode, MODES, "Modo")
        _check_choice(sensitivity, SENSITIVITIES, "Sensibilidade")
        _check_choice(coordinator_source, SOURCES, "Fonte do coordenador")
        if coordinator_source == "codex":
            if not all((coordinator_session_id, coordinator_rollout, coordinator_cwd)):
                raise ValueError("Codex exige UUID, rollout e cwd explícitos")
            validate_rollout(
                Path(coordinator_rollout),
                session_id=coordinator_session_id,
                cwd=Path(coordinator_cwd),
            )
            coordinator_rollout = str(Path(coordinator_rollout).resolve())
        elif coordinator_session_id is not None or coordinator_rollout is not None:
            raise ValueError("UUID e rollout Codex exigem fonte codex")
        if coordinator_cwd is not None:
            coordinator_cwd = str(Path(coordinator_cwd).resolve())
        started_at = _timestamp(now)
        with self._lock:
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                if coordinator_source == "codex":
                    overlap = self._connection.execute(
                        "SELECT 1 FROM tasks WHERE coordinator_source = 'codex' "
                        "AND coordinator_session_id = ? AND (finished_at IS NULL OR finished_at > ?)",
                        (coordinator_session_id, started_at),
                    ).fetchone()
                    if overlap:
                        raise TaskLedgerError("Janela Codex sobreposta para a mesma sessão")
                self._connection.execute(
                    "INSERT INTO tasks (task_id, kind, mode, sensitivity, status, started_at, "
                    "coordinator_source, coordinator_session_id, coordinator_rollout, coordinator_cwd) "
                    "VALUES (?, ?, ?, ?, 'aberta', ?, ?, ?, ?, ?)",
                    (
                        task_id,
                        kind,
                        mode,
                        sensitivity,
                        started_at,
                        coordinator_source,
                        coordinator_session_id,
                        coordinator_rollout,
                        coordinator_cwd,
                    ),
                )
                self._connection.commit()
            except sqlite3.IntegrityError as exc:
                self._connection.rollback()
                raise TaskExistsError("Tarefa já existe") from exc
            except sqlite3.Error as exc:
                self._connection.rollback()
                raise TaskLedgerError("Falha ao gravar a tarefa") from exc
            except TaskLedgerError:
                self._connection.rollback()
                raise
            return self._require(task_id)

    def finish(self, task_id: str, *, status: str, now: datetime | None = None) -> TaskRecord:
        """Fecha uma tarefa aberta como `concluida` ou `abandonada`."""
        _check_choice(status, STATUSES[1:], "Situação")
        finished_at = _timestamp(now)
        with self._lock:
            try:
                task = self._require(task_id)
                if task.status != "aberta":
                    raise TaskClosedError("Tarefa já fechada")
                if datetime.fromisoformat(finished_at) <= task.started_at:
                    raise ValueError("Fim deve ser posterior ao início")
                self._connection.execute(
                    "UPDATE tasks SET status = ?, finished_at = ? WHERE task_id = ?",
                    (status, finished_at, task_id),
                )
                self._connection.commit()
                return self._require(task_id)
            except sqlite3.Error as exc:
                raise TaskLedgerError("Falha ao fechar a tarefa") from exc

    def get(self, task_id: str) -> TaskRecord | None:
        """Devolve a tarefa ou None."""
        with self._lock:
            try:
                return self._get(task_id)
            except sqlite3.Error as exc:
                raise TaskLedgerError("Falha ao ler a tarefa") from exc

    def _insert_many(self, select: str, insert: str, rows: list[tuple]) -> int:
        added = 0
        for row in rows:
            previous = self._connection.execute(select, (row[0],)).fetchone()
            if previous is not None:
                if previous != row:
                    raise TaskLedgerError(
                        "Registro já associado a outra tarefa ou com valores conflitantes"
                    )
            else:
                self._connection.execute(insert, row)
                added += 1
        return added

    def import_records(
        self,
        task_id: str,
        *,
        calls: Iterable[GatewayCall],
        turns: Iterable[CoordinatorTurn],
        finish_status: str | None = None,
        now: datetime | None = None,
    ) -> tuple[int, int]:
        """Importa ambos os lotes e opcionalmente fecha a tarefa em uma só transação."""
        if finish_status is not None:
            _check_choice(finish_status, STATUSES[1:], "Situação")
        call_rows = self._call_rows(task_id, calls)
        turn_list = list(turns)
        turn_rows = self._turn_rows(task_id, turn_list)
        with self._lock:
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                task = self._require(task_id)
                until = task.finished_at
                if finish_status is not None:
                    if task.status != "aberta":
                        raise TaskClosedError("Tarefa já fechada")
                    until = datetime.fromisoformat(_timestamp(now))
                    if until <= task.started_at:
                        raise ValueError("Fim deve ser posterior ao início")
                for turn in turn_list:
                    is_codex = isinstance(turn, CodexTurn)
                    if task.coordinator_source == "codex":
                        prefix = f"codex:{task.coordinator_session_id}:"
                        if not is_codex or not turn.message_id.startswith(prefix):
                            raise TaskLedgerError("Resposta não pertence à sessão Codex vinculada")
                        if turn.timestamp < task.started_at or (until and turn.timestamp >= until):
                            raise TaskLedgerError("Resposta Codex fora da janela vinculada")
                    elif is_codex or turn.message_id.startswith("codex:"):
                        raise TaskLedgerError("Resposta Codex exige tarefa vinculada Codex")
                new_calls = self._insert_many(
                    "SELECT * FROM gateway_calls WHERE call_id = ?",
                    "INSERT INTO gateway_calls VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    call_rows,
                )
                new_turns = self._insert_many(
                    "SELECT message_id, task_id, timestamp, model, input_tokens, cache_write_tokens, "
                    "cache_read_tokens, output_tokens, usage_fingerprint "
                    "FROM coordinator_turns WHERE message_id = ?",
                    "INSERT INTO coordinator_turns (message_id, task_id, timestamp, model, "
                    "input_tokens, cache_write_tokens, cache_read_tokens, output_tokens, usage_fingerprint) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    turn_rows,
                )
                if finish_status is not None:
                    self._connection.execute(
                        "UPDATE tasks SET status = ?, finished_at = ? WHERE task_id = ?",
                        (finish_status, until.isoformat(), task_id),
                    )
                self._connection.commit()
                return new_calls, new_turns
            except sqlite3.Error as exc:
                self._connection.rollback()
                raise TaskLedgerError("Falha ao importar registros") from exc
            except (TaskLedgerError, ValueError):
                self._connection.rollback()
                raise

    def _call_rows(self, task_id: str, calls: Iterable[GatewayCall]) -> list[tuple]:
        return [
            (
                call.call_id,
                task_id,
                call.timestamp.astimezone(UTC).isoformat(),
                call.model,
                call.provider,
                call.combo_name,
                call.combo_step,
                call.status,
                call.error_type,
                call.duration_ms,
                call.tokens_in,
                call.tokens_out,
            )
            for call in calls
        ]

    def _turn_rows(self, task_id: str, turns: Iterable[CoordinatorTurn]) -> list[tuple]:
        return [
            (
                turn.message_id,
                task_id,
                turn.timestamp.astimezone(UTC).isoformat(),
                turn.model,
                turn.input_tokens,
                turn.cache_write_tokens,
                turn.cache_read_tokens,
                turn.output_tokens,
                turn.usage_fingerprint if isinstance(turn, CodexTurn) else None,
            )
            for turn in turns
        ]

    def add_gateway_calls(self, task_id: str, calls: Iterable[GatewayCall]) -> int:
        """Associa chamadas sem apropriar registros de outras tarefas; devolve novas."""
        return self.import_records(task_id, calls=calls, turns=[])[0]

    def add_coordinator_turns(self, task_id: str, turns: Iterable[CoordinatorTurn]) -> int:
        """Associa turnos; duplicatas idênticas são idempotentes, conflitos falham."""
        return self.import_records(task_id, calls=[], turns=turns)[1]

    def summary(self, task_id: str) -> TaskSummary:
        """Resumo de uma tarefa."""
        with self._lock:
            try:
                task = self._require(task_id)
                turns = self._connection.execute(
                    "SELECT input_tokens, cache_write_tokens, cache_read_tokens, output_tokens "
                    "FROM coordinator_turns WHERE task_id = ?",
                    (task_id,),
                ).fetchall()
                calls = self._connection.execute(
                    "SELECT COUNT(*), TOTAL(status >= 400), TOTAL(combo_step > 1), "
                    "TOTAL(tokens_in), TOTAL(tokens_out) FROM gateway_calls WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
                models = self._connection.execute(
                    "SELECT DISTINCT model FROM gateway_calls WHERE task_id = ? ORDER BY model",
                    (task_id,),
                ).fetchall()
            except sqlite3.Error as exc:
                raise TaskLedgerError("Falha ao ler o resumo") from exc
        turn_count = len(turns)
        counters = [sum(row[index] for row in turns) for index in range(4)]
        return TaskSummary(
            task,
            turn_count,
            *counters,
            sum(counters),
            *(int(value) for value in calls),
            tuple(model for (model,) in models),
        )

    def compare_by_kind(self) -> list[KindComparison]:
        """Média de tokens do coordenador por tipo e modo, só de tarefas concluídas."""
        with self._lock:
            try:
                rows = self._connection.execute(
                    "SELECT t.kind, t.mode, COUNT(*), AVG(COALESCE(c.total, 0)) FROM tasks t "
                    "LEFT JOIN (SELECT task_id, SUM(input_tokens + cache_write_tokens "
                    "+ cache_read_tokens + output_tokens) AS total "
                    "FROM coordinator_turns GROUP BY task_id) c ON c.task_id = t.task_id "
                    "WHERE t.status = 'concluida' GROUP BY t.kind, t.mode ORDER BY t.kind, t.mode"
                ).fetchall()
            except sqlite3.Error as exc:
                raise TaskLedgerError("Falha ao comparar tarefas") from exc
        return [KindComparison(kind, mode, count, float(avg)) for kind, mode, count, avg in rows]

    def close(self) -> None:
        """Fecha a conexão com o banco."""
        self._connection.close()
