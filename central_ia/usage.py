"""Registro de uso do executor local de IA."""

import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

KINDS = ("implementacao", "correcao", "refatoracao", "teste", "documentacao", "outro")


@dataclass(frozen=True)
class ReportRow:
    """Linha de relatório de uso."""

    model: str
    kind: str
    calls: int
    evaluated: int
    first_try_rate: float | None
    avg_corrections: float | None
    avg_duration_s: float
    error_rate: float


class UsageLog:
    """Registro de chamadas e resultados do executor local."""

    def __init__(self, path: Path):
        self._path = path
        self._lock = threading.Lock()
        self._connection = None

        try:
            self._connection = sqlite3.connect(path, check_same_thread=False)
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT,
                    agent TEXT,
                    model TEXT,
                    kind TEXT,
                    duration_s REAL,
                    status TEXT,
                    error_code TEXT,
                    prompt_bytes INTEGER,
                    response_bytes INTEGER
                )
                """
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS outcomes (
                    call_id INTEGER PRIMARY KEY,
                    first_try_ok INTEGER,
                    corrections INTEGER,
                    FOREIGN KEY (call_id) REFERENCES calls(id)
                )
                """
            )
            self._connection.commit()
        except Exception:
            # Erro na inicialização: fecha o que abriu e deixa a instância inativa
            if self._connection is not None:
                self._connection.close()
            self._connection = None

    def record_call(
        self,
        *,
        agent: str,
        model: str | None,
        kind: str,
        duration_s: float,
        status: str,
        error_code: str | None,
        prompt_bytes: int,
        response_bytes: int,
    ) -> int | None:
        """Registra uma chamada e devolve seu ID, ou None se falhar."""
        if kind not in KINDS:
            raise ValueError("Tipo inválido")

        if self._connection is None:
            return None

        # Validação de agent e error_code
        valid_agent = re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", agent)
        clean_agent = agent if valid_agent else "invalido"

        clean_error_code = None
        if error_code is not None:
            valid_error_code = re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", error_code)
            clean_error_code = error_code if valid_error_code else "invalido"

        model = model or "não informado"

        with self._lock:
            try:
                cursor = self._connection.cursor()
                now = datetime.now(UTC).isoformat()
                cursor.execute(
                    """
                    INSERT INTO calls (
                        created_at, agent, model, kind, duration_s, status,
                        error_code, prompt_bytes, response_bytes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now,
                        clean_agent,
                        model,
                        kind,
                        duration_s,
                        status,
                        clean_error_code,
                        prompt_bytes,
                        response_bytes,
                    ),
                )
                self._connection.commit()
                return cursor.lastrowid
            except Exception:
                return None

    def record_outcome(self, call_id: int, *, first_try_ok: bool, corrections: int) -> bool:
        """Registra o resultado de uma chamada. Devolve True se registrado."""
        if corrections < 0:
            raise ValueError("Correções não podem ser negativas")

        if self._connection is None:
            return False

        with self._lock:
            try:
                # Verifica se a chamada existe
                cursor = self._connection.cursor()
                cursor.execute("SELECT id FROM calls WHERE id = ?", (call_id,))
                if not cursor.fetchone():
                    return False

                # Insere ou atualiza o resultado
                cursor.execute(
                    """
                    INSERT OR REPLACE INTO outcomes (
                        call_id, first_try_ok, corrections
                    ) VALUES (?, ?, ?)
                    """,
                    (call_id, 1 if first_try_ok else 0, corrections),
                )
                self._connection.commit()
                return True
            except Exception:
                return False

    def report(self) -> list[ReportRow]:
        """Gera relatório agrupado por modelo e tipo."""
        if self._connection is None:
            return []

        with self._lock:
            try:
                cursor = self._connection.cursor()
                # Cria um relatório agrupado
                sql = """
                    SELECT
                        c.model,
                        c.kind,
                        COUNT(*) as calls,
                        COUNT(o.call_id) as evaluated,
                        AVG(o.first_try_ok * 1.0) as first_try_rate,
                        AVG(CASE WHEN o.call_id IS NOT NULL THEN CAST(o.corrections AS REAL) ELSE NULL END) as avg_corrections,
                        AVG(c.duration_s) as avg_duration_s,
                        COUNT(CASE WHEN c.status != 'available' THEN 1 END) * 1.0 / COUNT(*) as error_rate
                    FROM calls c
                    LEFT JOIN outcomes o ON c.id = o.call_id
                    GROUP BY c.model, c.kind
                    ORDER BY c.model, c.kind
                """
                rows = cursor.execute(sql).fetchall()
                return [
                    ReportRow(
                        model=row[0],
                        kind=row[1],
                        calls=row[2],
                        evaluated=row[3],
                        first_try_rate=row[4] if row[3] > 0 else None,
                        avg_corrections=row[5] if row[3] > 0 else None,
                        avg_duration_s=row[6],
                        error_rate=row[7],
                    )
                    for row in rows
                ]
            except Exception:
                return []

    def close(self) -> None:
        """Fecha a conexão com o banco de dados."""
        if self._connection is not None:
            self._connection.close()
            self._connection = None
