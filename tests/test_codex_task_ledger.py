"""Persistência Codex e transações com registros exclusivamente fictícios."""

import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from central_ia.codex_usage import read_codex_turns
from central_ia.task_ledger import TaskLedger, TaskLedgerError
from tests.test_codex_usage import END, OTHER, SESSION, START, records
from tests.test_task_ledger import call


class CodexLedgerTests(unittest.TestCase):
    def setUp(self):
        import json

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)
        self.path = self.cwd / "ledger.sqlite"
        self.rollout = self.cwd / "rollout.jsonl"
        self.rollout.write_text("\n".join(map(json.dumps, records(self.cwd))), encoding="utf-8")
        self.ledger = TaskLedger(self.path)
        self.addCleanup(self.ledger.close)
        self.turn = read_codex_turns(self.rollout, START, END, session_id=SESSION, cwd=self.cwd)[0]

    def start(self, task_id="a", **kwargs):
        values = dict(
            kind="implementacao",
            mode="direta",
            sensitivity="interna",
            now=START,
            coordinator_source="codex",
            coordinator_session_id=SESSION,
            coordinator_rollout=str(self.rollout),
            coordinator_cwd=str(self.cwd),
        )
        values.update(kwargs)
        return self.ledger.start(task_id, **values)

    def test_vinculo_persistido_e_idempotencia(self):
        task = self.start()
        with TaskLedgerConnection(self.path) as reopened:
            saved = reopened.get("a")
            self.assertEqual(saved, task)
            self.assertEqual(
                (
                    saved.coordinator_source,
                    saved.coordinator_session_id,
                    saved.coordinator_rollout,
                    saved.coordinator_cwd,
                ),
                ("codex", SESSION, str(self.rollout.resolve()), str(self.cwd.resolve())),
            )
        self.assertEqual(
            self.ledger.import_records(
                "a", calls=[], turns=[self.turn], finish_status="concluida", now=END
            ),
            (0, 1),
        )
        self.assertEqual(self.ledger.import_records("a", calls=[], turns=[self.turn]), (0, 0))
        self.assertEqual(self.ledger.summary("a").coordinator_total, 120)

    def test_sobreposicao_mesma_sessao_recusada_mas_adjacente_permitida(self):
        self.start()
        with self.assertRaises(TaskLedgerError):
            self.start("b")
        self.ledger.finish("a", status="concluida", now=END)
        self.start("b", now=END)

    def test_conflito_faz_rollback_das_chamadas_e_nao_fecha(self):
        self.start()
        self.ledger.add_coordinator_turns("a", [self.turn])
        changed = replace(self.turn, usage_fingerprint="changed")
        with self.assertRaises(TaskLedgerError):
            self.ledger.import_records(
                "a", calls=[call("new")], turns=[changed], finish_status="concluida", now=END
            )
        self.assertEqual(self.ledger.get("a").status, "aberta")
        self.assertEqual(self.ledger.summary("a").executor_calls, 0)
        self.assertEqual(self.ledger.summary("a").coordinator_total, 120)

    def test_resposta_nao_pode_ser_apropriada_por_outra_tarefa(self):
        self.start()
        self.ledger.import_records(
            "a", calls=[], turns=[self.turn], finish_status="concluida", now=END
        )
        self.start("b", now=END)
        with self.assertRaises(TaskLedgerError):
            self.ledger.add_coordinator_turns("b", [replace(self.turn, timestamp=END)])
        self.assertEqual(self.ledger.summary("b").coordinator_turns, 0)

    def test_erro_no_meio_do_lote_nao_importa_parcialmente(self):
        self.start()
        self.ledger.add_coordinator_turns("a", [self.turn])
        other = replace(self.turn, message_id=f"codex:{SESSION}:resp-new")
        with self.assertRaises(TaskLedgerError):
            self.ledger.add_coordinator_turns("a", [other, replace(self.turn, output_tokens=21)])
        self.assertEqual(self.ledger.summary("a").coordinator_turns, 1)

    def test_chamada_e_turno_claude_nao_sao_apropriados_silenciosamente(self):
        from tests.test_task_ledger import turn

        self.start(
            "a", coordinator_source="claude", coordinator_rollout=None, coordinator_session_id=None
        )
        self.start(
            "b", coordinator_source="claude", coordinator_rollout=None, coordinator_session_id=None
        )
        self.ledger.add_gateway_calls("a", [call("old-call")])
        self.ledger.add_coordinator_turns("a", [turn("old-message")])
        for operation, rows in (
            (self.ledger.add_gateway_calls, [call("new-call"), call("old-call")]),
            (self.ledger.add_coordinator_turns, [turn("new-message"), turn("old-message")]),
        ):
            with self.assertRaises(TaskLedgerError):
                operation("b", rows)
        self.assertEqual(self.ledger.summary("b").executor_calls, 0)
        self.assertEqual(self.ledger.summary("b").coordinator_turns, 0)

    def test_fechamento_rejeita_janela_invalida(self):
        self.start()
        with self.assertRaises(ValueError):
            self.ledger.import_records(
                "a", calls=[], turns=[], finish_status="concluida", now=START
            )
        self.assertEqual(self.ledger.get("a").status, "aberta")

    def test_resumo_preserva_inteiros_grandes_sem_arredondamento(self):
        self.start()
        maximum = 2**63 - 1
        large = replace(self.turn, input_tokens=maximum - 80)
        self.ledger.import_records("a", calls=[], turns=[large], finish_status="concluida", now=END)
        self.assertEqual(self.ledger.summary("a").coordinator_total, maximum)

    def test_falha_sql_reverte_importacao_e_fechamento(self):
        self.start()
        connection = sqlite3.connect(self.path)
        connection.execute(
            "CREATE TRIGGER reject_finish BEFORE UPDATE ON tasks BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END"
        )
        connection.close()
        with self.assertRaises(TaskLedgerError):
            self.ledger.import_records(
                "a", calls=[call("new")], turns=[self.turn], finish_status="concluida", now=END
            )
        summary = self.ledger.summary("a")
        self.assertEqual(
            (summary.task.status, summary.coordinator_turns, summary.executor_calls),
            ("aberta", 0, 0),
        )

    def test_identidade_invalida_nao_cria_tarefa(self):
        for kwargs in (
            dict(coordinator_session_id=OTHER),
            dict(coordinator_cwd=str(self.cwd / "wrong")),
            dict(coordinator_rollout=None),
            dict(coordinator_source="other"),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.start(**kwargs)
            self.assertIsNone(self.ledger.get("a"))

    def test_migracao_aditiva_preserva_tarefas_e_turnos_claude(self):
        old = self.cwd / "old.sqlite"
        connection = sqlite3.connect(old)
        connection.executescript("""
            CREATE TABLE tasks (task_id TEXT PRIMARY KEY, kind TEXT NOT NULL, mode TEXT NOT NULL,
                sensitivity TEXT NOT NULL, status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT);
            INSERT INTO tasks VALUES ('legacy', 'implementacao', 'direta', 'interna', 'aberta', '2026-01-01T10:00:00+00:00', NULL);
            CREATE TABLE coordinator_turns (message_id TEXT PRIMARY KEY, task_id TEXT NOT NULL,
                timestamp TEXT NOT NULL, model TEXT NOT NULL, input_tokens INTEGER NOT NULL,
                cache_write_tokens INTEGER NOT NULL, cache_read_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL);
            INSERT INTO coordinator_turns VALUES ('old-message', 'legacy', '2026-01-01T10:00:00+00:00', 'claude-ficticio', 1, 2, 3, 4);
        """)
        connection.close()
        for _ in range(2):
            with TaskLedgerConnection(old) as migrated:
                self.assertEqual(migrated.get("legacy").coordinator_source, "claude")
                self.assertIsNone(migrated.get("legacy").coordinator_session_id)
                self.assertEqual(migrated.summary("legacy").coordinator_total, 10)


class TaskLedgerConnection:
    """Fecha conexões de teste mesmo em caso de falha nas asserções."""

    def __init__(self, path):
        self.ledger = TaskLedger(path)

    def __enter__(self):
        return self.ledger

    def __exit__(self, *args):
        self.ledger.close()
