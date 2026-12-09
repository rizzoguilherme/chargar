"""Livro de tarefas: estados, importação idempotente, resumo e comparação por tipo."""

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from central_ia.claude_usage import CoordinatorTurn
from central_ia.omniroute_logs import GatewayCall
from central_ia.task_ledger import (
    KindComparison,
    TaskClosedError,
    TaskExistsError,
    TaskLedger,
    TaskLedgerError,
    TaskNotFoundError,
)
from central_ia.usage import UsageLog

NOW = datetime(2026, 10, 20, 10, 0, tzinfo=UTC)
LATER = datetime(2026, 10, 20, 11, 0, tzinfo=UTC)


def call(call_id: str, *, status: int = 200, step: int | None = None, model: str = "gpt-oss:20b"):
    return GatewayCall(
        call_id=call_id,
        timestamp=NOW,
        model=model,
        provider="ollama-local",
        combo_name="local-coding",
        combo_step=step,
        status=status,
        error_type="server_error" if status >= 400 else None,
        duration_ms=1000,
        tokens_in=10,
        tokens_out=20,
    )


def turn(message_id: str, counters: tuple[int, int, int, int] = (1, 2, 3, 4)):
    return CoordinatorTurn(message_id, NOW, "claude-ficticio", *counters)


class TaskLedgerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "usage.sqlite3"
        self.ledger = TaskLedger(self.path)
        self.addCleanup(self.ledger.close)

    def start(self, task_id="t1", **override):
        values = {"kind": "implementacao", "mode": "delegada", "sensitivity": "interna"}
        values.update(override)
        return self.ledger.start(task_id, now=NOW, **values)

    def test_inicia_e_fecha(self):
        record = self.start()
        self.assertEqual((record.status, record.finished_at), ("aberta", None))
        self.assertEqual(record.started_at, NOW)
        closed = self.ledger.finish("t1", status="concluida", now=LATER)
        self.assertEqual((closed.status, closed.finished_at), ("concluida", LATER))
        self.assertEqual(self.ledger.get("t1"), closed)
        self.assertIsNone(self.ledger.get("nada"))

    def test_valores_invalidos(self):
        for override in ({"kind": "x"}, {"mode": "x"}, {"sensitivity": "x"}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.start(**override)
        for task_id in ("", "com espaço", "a" * 65, "x/y"):
            with self.subTest(task_id=task_id), self.assertRaises(ValueError):
                self.start(task_id)
        self.start()
        with self.assertRaises(ValueError):
            self.ledger.finish("t1", status="aberta", now=LATER)
        self.assertEqual(self.ledger.get("t1").status, "aberta")

    def test_duplicada(self):
        self.start()
        with self.assertRaises(TaskExistsError):
            self.start()

    def test_fechar_inexistente_e_fechada(self):
        with self.assertRaises(TaskNotFoundError):
            self.ledger.finish("nada", status="concluida", now=LATER)
        self.start()
        self.ledger.finish("t1", status="abandonada", now=LATER)
        with self.assertRaises(TaskClosedError):
            self.ledger.finish("t1", status="concluida", now=LATER)
        self.assertTrue(issubclass(TaskClosedError, TaskLedgerError))

    def test_importacao_idempotente(self):
        self.start()
        a, b, c = call("a"), call("b"), call("c")
        self.assertEqual(self.ledger.add_gateway_calls("t1", [a, b]), 2)
        self.assertEqual(self.ledger.add_gateway_calls("t1", [a, b, c]), 1)
        self.assertEqual(self.ledger.add_coordinator_turns("t1", [turn("m1"), turn("m2")]), 2)
        self.assertEqual(
            self.ledger.add_coordinator_turns("t1", [turn("m1"), turn("m2"), turn("m3")]), 1
        )
        summary = self.ledger.summary("t1")
        self.assertEqual((summary.executor_calls, summary.coordinator_turns), (3, 3))

    def test_importar_em_tarefa_inexistente(self):
        with self.assertRaises(TaskNotFoundError):
            self.ledger.add_gateway_calls("nada", [call("a")])
        with self.assertRaises(TaskNotFoundError):
            self.ledger.add_coordinator_turns("nada", [turn("m1")])
        with self.assertRaises(TaskNotFoundError):
            self.ledger.summary("nada")

    def test_resumo(self):
        self.start()
        self.ledger.add_coordinator_turns(
            "t1", [turn("m1", (10, 20, 30, 40)), turn("m2", (5, 10, 15, 20))]
        )
        self.ledger.add_gateway_calls(
            "t1",
            [
                call("a", status=500),
                call("b", step=2, model="qwen3-coder:30b"),
                call("c", step=1),
            ],
        )
        summary = self.ledger.summary("t1")
        self.assertEqual(summary.task, self.ledger.get("t1"))
        self.assertEqual(summary.coordinator_turns, 2)
        self.assertEqual(
            (
                summary.input_tokens,
                summary.cache_write_tokens,
                summary.cache_read_tokens,
                summary.output_tokens,
            ),
            (15, 30, 45, 60),
        )
        self.assertEqual(summary.coordinator_total, 150)
        self.assertEqual(
            (summary.executor_calls, summary.executor_failures, summary.executor_fallbacks),
            (3, 1, 1),
        )
        self.assertEqual((summary.executor_tokens_in, summary.executor_tokens_out), (30, 60))
        self.assertEqual(summary.executor_models, ("gpt-oss:20b", "qwen3-coder:30b"))

    def test_resumo_vazio(self):
        self.start()
        summary = self.ledger.summary("t1")
        self.assertEqual((summary.coordinator_total, summary.executor_calls), (0, 0))
        self.assertEqual(summary.executor_models, ())

    def test_compara_delegada_e_direta(self):
        cases = [
            ("d1", "delegada", "concluida", 100),
            ("d2", "delegada", "concluida", 300),
            ("r1", "direta", "concluida", 500),
            ("x1", "delegada", "abandonada", 9999),
            ("x2", "direta", None, 7777),
        ]
        for task_id, mode, status, total in cases:
            self.start(task_id, mode=mode)
            self.ledger.add_coordinator_turns(task_id, [turn(f"{task_id}-m", (total, 0, 0, 0))])
            if status:
                self.ledger.finish(task_id, status=status, now=LATER)
        self.assertEqual(
            self.ledger.compare_by_kind(),
            [
                KindComparison("implementacao", "delegada", 2, 200.0),
                KindComparison("implementacao", "direta", 1, 500.0),
            ],
        )

    def test_compara_conta_tarefa_concluida_sem_turnos(self):
        self.start("vazia", mode="direta")
        self.ledger.finish("vazia", status="concluida", now=LATER)
        self.assertEqual(
            self.ledger.compare_by_kind(), [KindComparison("implementacao", "direta", 1, 0.0)]
        )

    def test_datetime_ingenuo_recusado(self):
        with self.assertRaises(ValueError):
            self.ledger.start(
                "t1",
                kind="implementacao",
                mode="delegada",
                sensitivity="interna",
                now=datetime(2026, 10, 20),
            )
        self.start()
        with self.assertRaises(ValueError):
            self.ledger.finish("t1", status="concluida", now=datetime(2026, 10, 20))

    def test_persiste_entre_aberturas(self):
        self.start()
        self.ledger.close()
        reopened = TaskLedger(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get("t1").started_at, NOW)

    def test_usage_log_intacto(self):
        log = UsageLog(self.path)
        self.addCleanup(log.close)
        call_id = log.record_call(
            agent="local-coding",
            model="gpt-oss:20b",
            kind="implementacao",
            duration_s=1.0,
            status="available",
            error_code=None,
            prompt_bytes=1,
            response_bytes=1,
        )
        self.assertIsNotNone(call_id)
        self.start()
        self.assertEqual(len(log.report()), 1)

    def test_banco_invalido(self):
        bad = self.path.parent / "pasta"
        bad.mkdir()
        with self.assertRaises(TaskLedgerError):
            TaskLedger(bad)


if __name__ == "__main__":
    unittest.main()
