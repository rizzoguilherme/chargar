"""Ciclo CLI Codex com fontes fictícias, sem mensagens reais."""

import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from central_ia.task_ledger import TaskLedger
from tests.test_codex_usage import END, OTHER, SESSION, START, records
from tests.test_scripts_tarefa import load


class CodexScriptTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)
        self.usage = self.cwd / "usage.sqlite"
        self.rollout = self.cwd / "rollout.jsonl"
        self.omni = self.cwd / "gateway.sqlite"
        connection = sqlite3.connect(self.omni)
        connection.execute(
            "CREATE TABLE call_logs (id TEXT, timestamp TEXT, model TEXT, provider TEXT, combo_name TEXT, combo_step_id TEXT, status INTEGER, error_type TEXT, duration INTEGER, tokens_in INTEGER, tokens_out INTEGER)"
        )
        connection.execute(
            "INSERT INTO call_logs VALUES ('call-test', ?, 'gpt-ficticio', 'api-test', NULL, NULL, 200, NULL, 10, 10, 5)",
            (START.strftime("%Y-%m-%dT%H:%M:%S.000Z"),),
        )
        connection.commit()
        connection.close()
        self.rows = records(self.cwd)
        self.write()
        self.main = load("tarefa").main

    def write(self, suffix=""):
        self.rollout.write_text("\n".join(map(json.dumps, self.rows)) + suffix, encoding="utf-8")

    def run_cli(self, args, now=END):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.main(
                args,
                usage_path=self.usage,
                omniroute_db=self.omni,
                cwd=self.cwd / "different-caller",
                now=now,
            )
        return code, out.getvalue(), err.getvalue()

    def start(self):
        return self.run_cli(
            [
                "inicio",
                "codex-test",
                "--tipo",
                "implementacao",
                "--modo",
                "direta",
                "--sensibilidade",
                "interna",
                "--coordenador",
                "codex",
                "--codex-session-id",
                SESSION,
                "--codex-rollout",
                str(self.rollout),
                "--codex-cwd",
                str(self.cwd),
            ],
            now=START,
        )

    def summary(self):
        ledger = TaskLedger(self.usage)
        try:
            return ledger.summary("codex-test")
        finally:
            ledger.close()

    def test_ciclo_recupera_vinculo_e_reimporta_idempotente(self):
        self.assertEqual(self.start()[0], 0)
        self.assertEqual(self.run_cli(["fim", "codex-test", "--situacao", "concluida"])[0], 0)
        for _ in range(2):
            code, out, err = self.run_cli(["importar", "codex-test"])
            self.assertEqual((code, err), (0, ""))
            self.assertIn("0 turnos, 0 chamadas", out)
        summary = self.summary()
        self.assertEqual(
            (summary.coordinator_total, summary.coordinator_turns, summary.executor_calls),
            (120, 1, 1),
        )

    def test_falhas_de_leitura_nao_fecham_nem_importam(self):
        self.assertEqual(self.start()[0], 0)
        for defect in ("partial", "identity", "missing-counter", "no-responses", "model"):
            self.rows = records(self.cwd)
            suffix = ""
            if defect == "partial":
                suffix = '\n{"private-example":'
            elif defect == "identity":
                self.rows[2]["payload"]["session_id"] = OTHER
            elif defect == "missing-counter":
                del self.rows[2]["payload"]["usage"]["input_tokens"]
            elif defect == "no-responses":
                self.rows = self.rows[:2]
            else:
                self.rows[1]["payload"]["model"] = ""
            self.write(suffix)
            code, _, err = self.run_cli(["fim", "codex-test", "--situacao", "concluida"])
            self.assertEqual(code, 1)
            self.assertNotIn("Traceback", err)
            self.assertNotIn("private-example", err)
            summary = self.summary()
            self.assertEqual(
                (summary.task.status, summary.coordinator_turns, summary.executor_calls),
                ("aberta", 0, 0),
            )

    def test_conflito_na_reimportacao_preserva_dados(self):
        self.assertEqual(self.start()[0], 0)
        self.assertEqual(self.run_cli(["fim", "codex-test", "--situacao", "concluida"])[0], 0)
        before = self.summary()
        self.rows[2]["payload"]["usage"]["reasoning_output_tokens"] = 7
        self.write()
        self.assertEqual(self.run_cli(["importar", "codex-test"])[0], 1)
        self.assertEqual(self.summary(), before)

    def test_inicio_exige_vinculo_explicito(self):
        code, _, _ = self.run_cli(
            [
                "inicio",
                "missing",
                "--tipo",
                "implementacao",
                "--modo",
                "direta",
                "--sensibilidade",
                "interna",
                "--coordenador",
                "codex",
            ],
            now=START,
        )
        self.assertEqual(code, 1)
        ledger = TaskLedger(self.usage)
        try:
            self.assertIsNone(ledger.get("missing"))
        finally:
            ledger.close()
