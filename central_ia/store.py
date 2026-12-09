"""Estado durável, tentativas e intenções de aplicação em SQLite."""

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from central_ia.protocol import STATES, Envelope, Task

_NEXT = {
    "pending": {"planning"},
    "planning": {"executing"},
    "executing": {"verifying"},
    "verifying": {"reviewing", "executing"},
    "reviewing": {"completed", "executing"},
    "retryable": {"planning", "executing", "verifying", "reviewing"},
    "waiting_for_agent": {"planning", "executing", "verifying", "reviewing"},
}


class StateConflict(ValueError):
    """Estado mudou ou operação viola o registro durável."""


class Store:
    """Mantém os contratos em transações curtas e SQL parametrizado."""

    def __init__(self, path: Path) -> None:
        """Abre o banco de execução local."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, timeout=5)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY, definition TEXT NOT NULL,
                state TEXT NOT NULL, context TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE IF NOT EXISTS messages (
                seq INTEGER PRIMARY KEY, message_id TEXT UNIQUE NOT NULL,
                task_id TEXT NOT NULL REFERENCES tasks(task_id), body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS attempts (
                attempt_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(task_id),
                agent TEXT NOT NULL, stage TEXT NOT NULL, outcome TEXT);
            CREATE TABLE IF NOT EXISTS applications (
                task_id TEXT PRIMARY KEY REFERENCES tasks(task_id), body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS application_history (
                seq INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(task_id),
                body TEXT NOT NULL);
        """)

    def create(self, task: Task) -> None:
        """Cria uma tarefa sem sobrescrever execução existente."""
        from dataclasses import asdict

        try:
            with self.connection:
                self.connection.execute(
                    "INSERT INTO tasks(task_id,definition,state) VALUES(?,?,?)",
                    (task.task_id, json.dumps(asdict(task)), "pending"),
                )
        except sqlite3.IntegrityError:
            raise StateConflict("Tarefa já registrada") from None

    def load(self, task_id: str) -> Task:
        """Recupera e revalida a definição do operador."""
        row = self.connection.execute(
            "SELECT definition FROM tasks WHERE task_id=?", (task_id,)
        ).fetchone()
        if row is None:
            raise StateConflict("Tarefa não encontrada")
        data = json.loads(row[0])
        return Task(data["task_id"], data["objective"], tuple(data["allowed_files"]))

    def transition(self, task_id: str, expected: str, target: str) -> None:
        """Troca de estado somente se a versão esperada ainda for atual."""
        alternatives = {"retryable", "waiting_for_agent", "needs_attention", "failed"}
        if (
            target not in STATES
            or expected in {"completed", "failed", "needs_attention"}
            or target not in _NEXT.get(expected, set()) | alternatives
        ):
            raise StateConflict("Transição inválida")
        with self.connection:
            cursor = self.connection.execute(
                "UPDATE tasks SET state=? WHERE task_id=? AND state=?", (target, task_id, expected)
            )
            if cursor.rowcount != 1:
                raise StateConflict("Estado divergente")

    def append(self, message: Envelope) -> None:
        """Persiste uma mensagem uma única vez."""
        try:
            with self.connection:
                self.connection.execute(
                    "INSERT INTO messages(message_id,task_id,body) VALUES(?,?,?)",
                    (message.message_id, message.task_id, message.to_json()),
                )
        except sqlite3.IntegrityError:
            raise StateConflict("Mensagem duplicada ou tarefa ausente") from None

    def checkpoint(self, task_id: str) -> dict[str, object]:
        """Retorna estado, contexto e os últimos vinte eventos validados."""
        row = self.connection.execute(
            "SELECT state,context FROM tasks WHERE task_id=?", (task_id,)
        ).fetchone()
        if row is None:
            raise StateConflict("Tarefa não encontrada")
        messages = self.connection.execute(
            "SELECT body FROM messages WHERE task_id=? ORDER BY seq DESC LIMIT 20", (task_id,)
        ).fetchall()
        calls = self.connection.execute(
            "SELECT count(*) FROM attempts WHERE task_id=?", (task_id,)
        ).fetchone()[0]
        return {
            "state": row[0],
            "context": json.loads(row[1]),
            "calls": calls,
            "messages": [json.loads(msg[0]) for msg in reversed(messages)],
        }

    def save_context(self, task_id: str, context: dict[str, object]) -> None:
        """Persiste decisões de coordenação antes da próxima ação."""
        with self.connection:
            self.connection.execute(
                "UPDATE tasks SET context=? WHERE task_id=?", (json.dumps(context), task_id)
            )

    def start_attempt(self, task_id: str, agent: str, stage: str) -> str:
        """Registra tentativa antes de lançar um agente."""
        attempt_id = str(uuid4())
        with self.connection:
            self.connection.execute(
                "INSERT INTO attempts VALUES(?,?,?,?,NULL)", (attempt_id, task_id, agent, stage)
            )
        return attempt_id

    def finish_attempt(self, attempt_id: str, outcome: str) -> None:
        """Confirma término do agente sem salvar saída bruta."""
        with self.connection:
            self.connection.execute(
                "UPDATE attempts SET outcome=? WHERE attempt_id=?", (outcome, attempt_id)
            )

    def unfinished(self, task_id: str) -> list[dict[str, object]]:
        """Lista chamadas cujo término não está confirmado."""
        return [
            dict(row)
            for row in self.connection.execute(
                "SELECT * FROM attempts WHERE task_id=? AND outcome IS NULL", (task_id,)
            )
        ]

    def begin_application(self, task_id: str, body: dict[str, object]) -> None:
        """Persiste hashes, conteúdo proposto e snapshot anterior antes da escrita."""
        try:
            with self.connection:
                self.connection.execute(
                    "INSERT INTO applications VALUES(?,?)", (task_id, json.dumps(body))
                )
        except sqlite3.IntegrityError:
            raise StateConflict("Aplicação pendente") from None

    def pending_application(self, task_id: str) -> dict[str, object] | None:
        """Lê intenção ainda não reconciliada."""
        row = self.connection.execute(
            "SELECT body FROM applications WHERE task_id=?", (task_id,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def finish_application(self, task_id: str) -> None:
        """Arquiva o snapshot e confirma aplicação depois dos hashes finais."""
        with self.connection:
            self.connection.execute(
                "INSERT INTO application_history(task_id,body) "
                "SELECT task_id,body FROM applications WHERE task_id=?",
                (task_id,),
            )
            self.connection.execute("DELETE FROM applications WHERE task_id=?", (task_id,))

    def application_history(self, task_id: str) -> list[dict[str, object]]:
        """Recupera versões anteriores por rodada, preservadas após confirmação."""
        return [
            json.loads(row[0])
            for row in self.connection.execute(
                "SELECT body FROM application_history WHERE task_id=? ORDER BY seq", (task_id,)
            )
        ]

    def close(self) -> None:
        """Fecha a conexão local."""
        self.connection.close()
