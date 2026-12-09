"""scripts/tarefa.py: abre, fecha, importa e relata tarefas com fontes fictícias."""

import contextlib
import importlib.util
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from central_ia.task_ledger import TaskLedger

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
START = datetime(2026, 10, 20, 10, 0, tzinfo=UTC)
END = datetime(2026, 10, 20, 11, 0, tzinfo=UTC)
CWD = Path("C:/dev/exemplo")


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TarefaScriptTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.usage = self.dir / "usage.sqlite3"
        self.omniroute = self.dir / "storage.sqlite"
        self.projects = self.dir / "projects"
        self.main = load("tarefa").main
        self.make_omniroute()
        self.make_transcript()

    def make_omniroute(self):
        rows = [
            ("a", "2026-10-20T10:10:00.000Z", "gpt-oss:20b", 500, None),
            ("b", "2026-10-20T10:11:00.000Z", "qwen3-coder:30b", 200, "x-model-2-y"),
            ("c", "2026-10-20T10:20:00.000Z", "gpt-oss:20b", 200, "x-model-1-y"),
            ("fora", "2026-10-20T12:00:00.000Z", "gpt-oss:20b", 200, None),
        ]
        connection = sqlite3.connect(self.omniroute)
        try:
            connection.execute(
                "CREATE TABLE call_logs (id TEXT, timestamp TEXT, model TEXT, provider TEXT, "
                "combo_name TEXT, combo_step_id TEXT, status INTEGER, error_type TEXT, "
                "duration INTEGER, tokens_in INTEGER, tokens_out INTEGER)"
            )
            for call_id, timestamp, model, status, step in rows:
                connection.execute(
                    "INSERT INTO call_logs VALUES (?, ?, ?, 'ollama-local', 'local-coding', ?, ?,"
                    " NULL, 1000, 10, 20)",
                    (call_id, timestamp, model, step, status),
                )
            connection.commit()
        finally:
            connection.close()

    def make_transcript(self):
        folder = self.projects / "C--dev-exemplo"
        folder.mkdir(parents=True)
        lines = []
        for message_id, timestamp, total in (
            ("m1", "2026-10-20T10:05:00.000Z", 100),
            ("m2", "2026-10-20T10:30:00.000Z", 50),
            ("fora", "2026-10-20T09:00:00.000Z", 9999),
        ):
            usage = {
                "input_tokens": total,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
                "output_tokens": 0,
            }
            message = {"id": message_id, "model": "claude-ficticio", "usage": usage}
            lines.append(
                json.dumps({"type": "assistant", "timestamp": timestamp, "message": message})
            )
        (folder / "sessao.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_main(self, argv, now=END, omniroute=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = self.main(
                    argv,
                    usage_path=self.usage,
                    omniroute_db=omniroute or self.omniroute,
                    claude_projects=self.projects,
                    cwd=CWD,
                    now=now,
                )
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def start(self, task_id="t1", mode="delegada", now=START):
        code, _, _ = self.run_main(
            [
                "inicio",
                task_id,
                "--tipo",
                "implementacao",
                "--modo",
                mode,
                "--sensibilidade",
                "interna",
            ],
            now=now,
        )
        self.assertEqual(code, 0)

    def status(self, task_id="t1"):
        ledger = TaskLedger(self.usage)
        try:
            return ledger.get(task_id).status
        finally:
            ledger.close()

    def test_ciclo_completo(self):
        self.start()
        code, out, _ = self.run_main(["fim", "t1", "--situacao", "concluida"])
        self.assertEqual(code, 0)
        code, out, _ = self.run_main(["relatorio", "t1"])
        self.assertEqual(code, 0)
        self.assertIn("coordenador", out)
        self.assertIn("150", out)
        self.assertIn("executor", out)
        self.assertIn("3 chamadas", out)
        self.assertIn("1 falhas", out)
        self.assertIn("1 fallbacks", out)
        self.assertIn("gpt-oss:20b, qwen3-coder:30b", out)
        self.assertNotIn("9999", out)

    def test_importar_de_novo_nao_duplica(self):
        self.start()
        self.run_main(["fim", "t1", "--situacao", "concluida"])
        _, before, _ = self.run_main(["relatorio", "t1"])
        for _ in range(2):
            code, _, _ = self.run_main(["importar", "t1"])
            self.assertEqual(code, 0)
        _, after, _ = self.run_main(["relatorio", "t1"])
        self.assertEqual(before, after)

    def test_omniroute_ausente(self):
        self.start()
        code, _, err = self.run_main(
            ["fim", "t1", "--situacao", "concluida"], omniroute=self.dir / "nada.sqlite"
        )
        self.assertEqual(code, 1)
        self.assertIn("OmniRoute", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.status(), "aberta")

    def test_comparacao(self):
        self.start("d1")
        self.run_main(["fim", "d1", "--situacao", "concluida"])
        self.start("r1", mode="direta", now=END)
        code, _, _ = self.run_main(
            ["fim", "r1", "--situacao", "concluida"], now=END.replace(minute=30)
        )
        self.assertEqual(code, 0)
        code, out, _ = self.run_main(["relatorio"])
        self.assertEqual(code, 0)
        lines = out.strip().splitlines()
        self.assertEqual(lines[0], "tipo | modo | tarefas | média")
        self.assertEqual(lines[1], "implementacao | delegada | 1 | 150")
        self.assertEqual(lines[2], "implementacao | direta | 1 | 0")

    def test_tarefa_aberta_nao_importa(self):
        self.start()
        code, _, err = self.run_main(["importar", "t1"])
        self.assertEqual(code, 1)
        self.assertTrue(err.strip())

    def test_erros_conhecidos_sem_traceback(self):
        self.start()
        for argv in (
            [
                "inicio",
                "t1",
                "--tipo",
                "implementacao",
                "--modo",
                "direta",
                "--sensibilidade",
                "publica",
            ],
            ["fim", "nada", "--situacao", "concluida"],
            ["relatorio", "nada"],
        ):
            with self.subTest(argv=argv):
                code, _, err = self.run_main(argv)
                self.assertEqual(code, 1)
                self.assertNotIn("Traceback", err)

    def test_uso_invalido(self):
        code, _, _ = self.run_main(["fim", "t1", "--situacao", "aberta"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
